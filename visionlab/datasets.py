"""Read paired segmentation results and retain the exact UTF-8 source for verification."""

import csv
import hashlib
from io import StringIO
from math import isfinite
from statistics import mean

CLASSES = ("building", "sky", "window", "stairs")
MAX_BYTES = 512 * 1024


def parse_csv(source):
    raw = source.encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError("CSV 最大为 512 KiB")
    reader = csv.DictReader(
        StringIO(source.removeprefix("\ufeff"), newline=""), strict=True
    )
    required = {"seed", "config", *CLASSES}
    columns = reader.fieldnames or []
    if not required.issubset(columns) or len(set(columns)) != len(columns):
        raise ValueError("请提供不重名的列 seed,config,building,sky,window,stairs")
    rows = []
    seen = set()
    for record in reader:
        try:
            seed = int(record["seed"])
            config = record["config"].strip()
            values = {key: float(record[key]) for key in CLASSES}
            if (
                None in record
                or None in record.values()
                or not all(isfinite(v) and 0 <= v <= 1 for v in values.values())
            ):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise ValueError(
                f"CSV 第 {reader.line_num} 行有缺失或无效值，IoU 应在 0 至 1 之间"
            ) from None
        if config not in ("baseline", "candidate"):
            raise ValueError(
                f"CSV 第 {reader.line_num} 行的 config 应为 baseline 或 candidate"
            )
        if (seed, config) in seen:
            raise ValueError(f"种子 {seed} 的 {config} 行重复")
        seen.add((seed, config))
        rows.append(
            dict(seed=seed, config=config, **values, miou=mean(values.values()))
        )
    seeds = sorted({s for s, _ in seen})
    if not seeds:
        raise ValueError("CSV 缺少数据行")
    for seed in seeds:
        if (seed, "baseline") not in seen or (seed, "candidate") not in seen:
            raise ValueError(f"种子 {seed} 缺少配对的 baseline 或 candidate 行")
    return rows, seeds, hashlib.sha256(raw).hexdigest()
