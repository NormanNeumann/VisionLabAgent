"""Bounded development searches. Freeze before evaluating separate diagnostic rows."""

import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
import zipfile
from . import tracker


def records(z, name):
    if z.getinfo(name).file_size > 4_000_000:
        raise ValueError("开发表超出限制")
    rows = list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))
    if not rows or len({r["sample"] for r in rows}) != len(rows):
        raise ValueError("开发样本为空或重复")
    return rows


def count(pred):
    return dict(
        n=len(pred),
        correct=pred.count("correct"),
        wrong=pred.count("wrong"),
        reject=pred.count("reject"),
    )


def images(z, rows):
    from PIL import Image

    for r in rows:
        if z.getinfo(r["image"]).file_size > 1024 * 1024:
            raise ValueError("图片过大")
        with Image.open(io.BytesIO(z.read(r["image"]))) as im:
            if max(im.size) > 2048:
                raise ValueError("图片尺寸无效")
            image = im.convert("L")
        if sha256(image.tobytes()).hexdigest() != r["pixels_sha256"]:
            raise ValueError("像素指纹不符")
        yield image, r["expected"]


def decode(image):
    import numpy as np
    import zxingcpp as zx

    hits = zx.read_barcodes(
        np.array(image),
        formats=zx.BarcodeFormat.DataMatrix,
        try_rotate=True,
        try_downscale=True,
        return_errors=False,
    )
    return hits[0].text if len(hits) == 1 else ""


def retry(image, params):
    from PIL import Image, ImageOps

    scale, stretch = params
    if stretch:
        image = ImageOps.autocontrast(image, cutoff=1)
    if scale > 1:
        image = image.resize(
            (image.width * scale, image.height * scale), Image.Resampling.BICUBIC
        )
    return decode(image)


def zxing(z):
    calibration = records(z, "calibration_manifest.csv")
    diagnostic = records(z, "diagnostic_manifest.csv")
    if {r["expected"] for r in calibration} & {r["expected"] for r in diagnostic}:
        raise ValueError("工件分区交叉")

    def measure(rows):
        return [(im, expected, decode(im)) for im, expected in images(z, rows)]

    def evaluate(samples, pair):
        statuses = []
        for image, truth, first in samples:
            value = first or (retry(image, pair) if pair != (1, False) else "")
            statuses.append(
                "reject" if not value else "correct" if value == truth else "wrong"
            )
        return count(statuses)

    train = measure(calibration)
    candidates = [(s, b) for s in (1, 2, 3, 4) for b in (False, True)]
    scores = [dict(params=k, **evaluate(train, k)) for k in candidates]
    chosen = min(scores, key=lambda x: (x["wrong"], -x["correct"]))["params"]
    # Freeze the calibration winner. All comparisons below use identical held-back codes.
    check = measure(diagnostic)
    scale, stretch = chosen
    groups = {
        "直接读": (1, False),
        "仅拉伸": (1, True),
        "仅放大": (scale, False),
        "拉伸与放大": (scale, True),
        "选定配置": chosen,
    }
    return dict(
        kind="zxing",
        selection=scores,
        params=chosen,
        groups=groups,
        results={k: evaluate(check, v) for k, v in groups.items()},
    )


def screw(z, kind):
    from math import isfinite

    cal = records(z, "calibration.csv")
    diag = records(z, "diagnostic_predictions.csv")
    if {r["sample"] for r in cal} & {r["sample"] for r in diag}:
        raise ValueError("样本分区交叉")
    choices = {
        "padim": {"B0": "B0_diag", "R": "R_PaDiM"},
        "patchcore": {"PC10": "PC10", "PC01": "PC01"},
    }[kind]
    if any(r["label"] not in ("0", "1") for r in diag):
        raise ValueError("异常标签无效")
    ordered = sorted(diag, key=lambda r: sha256(r["sample"].encode()).digest())
    train = []
    check = []
    for label in ("0", "1"):
        part = [r for r in ordered if r["label"] == label]
        if len(part) < 2:
            raise ValueError("诊断分区样本不足")
        train += part[::2]
        check += part[1::2]

    def evaluate(rows, model, threshold):
        vals = [(float(r[model + "_score"]), r["label"] == "1") for r in rows]
        if any(not isfinite(v) for v, _ in vals):
            raise ValueError("无效分数")
        return dict(
            n=len(rows),
            miss=sum(v <= threshold and y for v, y in vals),
            fp=sum(v > threshold and not y for v, y in vals),
            positive=sum(y for v, y in vals),
        )

    candidates = []
    for model, col in choices.items():
        scores = sorted(float(r[col]) for r in cal)
        if not all(map(isfinite, scores)):
            raise ValueError("校准分数无效")
        for allowed in range(len(cal) // 20 + 1):
            cut = scores[-1 - allowed]
            candidates.append(
                dict(
                    params=(model, cut), allowed=allowed, **evaluate(train, model, cut)
                )
            )
    chosen = min(candidates, key=lambda x: (x["miss"], x["fp"], x["allowed"]))
    # Same allowed false-positive count per model, not the same raw threshold scale.
    groups = {
        m
        + " · "
        + name: next(
            c["params"] for c in candidates if c["params"][0] == m and c["allowed"] == n
        )
        for m in choices
        for name, n in [("原始阈值", len(cal) // 20), ("调整阈值", chosen["allowed"])]
    }
    groups["选定配置"] = chosen["params"]
    return dict(
        kind=kind,
        params=chosen["params"],
        selection=candidates,
        groups=groups,
        results={k: evaluate(check, *p) for k, p in groups.items()},
    )


def optimize(archive, run):
    kind = archive.stem.removesuffix("_dev")
    tracker.event(run, "调参 · " + kind, detail="限定开发数据，选择后冻结配置")
    with zipfile.ZipFile(archive) as z:
        if any("final_" in name or "operator_" in name for name in z.namelist()):
            raise ValueError("拒绝评测包")
        result = zxing(z) if kind == "zxing" else screw(z, kind)
    with archive.open("rb") as f:
        import hashlib

        result["input_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    config = {k: v for k, v in result.items() if k != "results"}
    tracker.event(run, "消融完成 · 独立复算中", detail=kind)
    check = subprocess.run(
        [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("recheck.py")),
            str(archive),
        ],
        input=json.dumps(config),
        capture_output=True,
        text=True,
        timeout=180,
        check=True,
    )
    if json.loads(check.stdout) != result["results"]:
        raise ValueError("复算结果不一致，停止采纳")
    result["verified"] = True
    out = archive.with_name(kind + "_analysis.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    r = result["results"]["选定配置"]
    summary = (
        f"读对 {r['correct']}/{r['n']}，误读 {r['wrong']}，拒读 {r['reject']}"
        if kind == "zxing"
        else f"漏检 {r['miss']}/{r['positive']}，误报 {r['fp']}/{r['n']-r['positive']}"
    )
    tracker.event(
        run,
        kind + " · 开发集独立复算通过",
        detail=summary,
        comparison=result["results"],
        params=result["params"],
        artifact=out.parent.name + "/" + out.name,
    )
    return result
