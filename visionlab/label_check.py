"""Recompute sealed classification metrics without loading the adapter or trusting its labels."""

import csv
import hashlib
import io
import json
import re
from collections import Counter

from .store import digest


def check_id(trace_id):
    return digest(["label_check", trace_id])


def matches(proof, record):
    return (
        proof
        and proof["trace_id"] == record["id"]
        and proof["trace_sha256"] == hashlib.sha256(record["text"].encode()).hexdigest()
    )


def label_table(text):
    if len(text.encode()) > 4_000_000:
        raise ValueError("标签表超过 4 MB")
    rows = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    if next(rows, None) != ["id", "label"]:
        raise ValueError("标签表需要 id,label 两列表头")
    labels = {}
    for n, row in enumerate(rows, 2):
        if len(row) != 2 or not re.fullmatch(r"-?[0-9]{1,20}", row[1]):
            raise ValueError(f"第 {n} 行需要样本 ID 和整数标签")
        key = row[0]
        if not key.strip() or key != key.strip() or len(key) > 80 or key in labels:
            raise ValueError(f"第 {n} 行 ID 无效或重复")
        labels[key] = int(row[1])
        if len(labels) > 20000:
            raise ValueError("标签表超过 20000 个样本")
    return labels


def recompute(record, trace, text):
    """The caller has already validated the event stream with pipeline.parse."""
    contract = trace["contract"]
    manifest = contract.get("manifest")
    if contract["simulated"] or not trace["outcome"] or not manifest:
        raise ValueError("需提交已完成且登记分区清单的分类日志，模拟示例不能复算")
    labels = label_table(text)
    ids = manifest["held"]["ids"]
    if set(ids) != labels.keys():
        raise ValueError("标签表必须与封存清单逐项对应，不能缺失或多出样本")
    truth = [labels[k] for k in ids]
    support = Counter(truth)
    scores = []
    for line in record["text"].splitlines():
        event = json.loads(line)
        if event["kind"] != "result" or not event["phase"].startswith("verify"):
            continue
        ev = event.get("evidence") or {}
        pred = ev.get("predictions")
        if not pred or len(pred) != len(ids) or ev["ids"] != ids:
            raise ValueError("封存回执缺少逐样本分类预测")
        hits = Counter(y for y, p in zip(truth, pred, strict=True) if y == p)
        accuracy = sum(hits.values()) / len(ids)
        if truth != ev["labels"]:
            raise ValueError("外部标签与封存回执不一致，请核对数据版本与类别编码")
        scores.append(
            dict(
                phase=event["phase"],
                accuracy=accuracy,
                correct=sum(hits.values()),
                macro_recall=sum(hits[y] / n for y, n in support.items())
                / len(support),
                predictions_sha256=digest(list(zip(ids, pred, strict=True))),
            )
        )
    if not scores:
        raise ValueError("没有可复算的封存结果")
    return dict(
        trace_id=record["id"],
        trace_sha256=hashlib.sha256(record["text"].encode()).hexdigest(),
        manifest_sha256=digest(manifest),
        labels_sha256=digest(labels),
        samples=len(ids),
        classes=len(support),
        scores=scores,
        scope="用户提供的外部标签表，来源未经第三方认证",
    )
