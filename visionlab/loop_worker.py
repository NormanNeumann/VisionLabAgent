"""Remote-only, fixed Data Matrix tools. No credential, user text or model code crosses here."""

from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile
from .loop_policy import BASE, RECIPES
from .optimization import decode, records, images


def fingerprint(path):
    import hashlib

    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require_cloud():
    dmi = Path("/sys/class/dmi/id/product_name")
    if (
        sys.platform != "linux"
        or not dmi.is_file()
        or dmi.read_text().strip() != "Google Compute Engine"
    ):
        raise RuntimeError("仅在 GCE 上执行")


def prepare(part):
    path = Path(part) / "zxing_dev.zip"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        subprocess.run(
            [sys.executable, str(Path(f"{part}.py").resolve())],
            cwd=path.parent,
            check=True,
            timeout=150,
            stdout=subprocess.DEVNULL,
        )
    return path


def dataset(path):
    with zipfile.ZipFile(path) as z:
        if any("operator_" in n or "final_" in n for n in z.namelist()):
            raise ValueError("禁用封存数据")
        rows = records(z, "diagnostic_manifest.csv")
        ids = {r["expected"] for r in rows}
        if (
            len(rows) != 528
            or len(ids) != 48
            or len({r["image"] for r in rows}) != 528
            or ids & {r["expected"] for r in records(z, "calibration_manifest.csv")}
        ):
            raise ValueError("数据分区或记录数异常")
        return rows, list(images(z, rows))


def read_image(image, key):
    from PIL import Image, ImageFilter, ImageOps

    direct = decode(image)
    if direct:
        return direct
    if key == "fallback":
        second = decode(
            image.resize((image.width * 2, image.height * 2), Image.Resampling.BICUBIC)
        )
        if second:
            return second
        key = "smooth"
    if key in ("smooth", "smooth3"):
        image = image.filter(ImageFilter.GaussianBlur(0.65))
    elif key == "sharpen":
        image = image.filter(
            ImageFilter.UnsharpMask(radius=2, percent=180, threshold=2)
        )
    elif key == "stretch":
        image = ImageOps.autocontrast(image, cutoff=1)
    elif key == "median":
        image = image.filter(ImageFilter.MedianFilter(3))
    factor = 3 if key in ("zoom3", "smooth3") else 2
    return decode(
        image.resize(
            (image.width * factor, image.height * factor), Image.Resampling.BICUBIC
        )
    )


def evaluate(data, key):
    rows, samples = data
    answers = []
    elapsed = []
    for image, _ in samples[:8]:
        read_image(image, key)
    for image, truth in samples:
        tic = time.perf_counter_ns()
        answers.append(read_image(image, key))
        elapsed.append((time.perf_counter_ns() - tic) / 1e6)
    return answers, round(sorted(elapsed)[math.ceil(0.95 * len(elapsed)) - 1], 5)


def summarize(rows, pred, ref, p95):
    if not len(rows) == len(pred) == len(ref):
        raise ValueError("结果未逐张配对")
    failures = {}
    won, lost = [], []
    reject = correct = 0
    for r, x, b in zip(rows, pred, ref):
        good = x == r["expected"]
        correct += good
        reject += not x
        if not good:
            group = r["case"]
            failures[group] = failures.get(group, 0) + 1
        if good != (b == r["expected"]):
            (won if good else lost).append(r["sample"])
    return dict(
        n=len(rows),
        correct=correct,
        reject=reject,
        wrong=len(rows) - correct - reject,
        failures=failures,
        won=len(won),
        lost=len(lost),
        p95_ms=p95,
        recovered=won,
        regressed=lost,
        prediction_hash=sha256(json.dumps(pred).encode()).hexdigest(),
    )


def verify(path, key):
    p = subprocess.run(
        [
            sys.executable,
            "-I",
            str(Path(__file__).with_name("loop_recheck.py")),
            str(path),
            key,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return json.loads(p.stdout)


def measure(part, key):
    path = prepare(part)
    data = dataset(path)
    rows = data[0]
    base, latency = evaluate(data, BASE)
    pred, p95 = evaluate(data, key) if key != BASE else (base, latency)
    return (
        dict(
            score=summarize(rows, pred, base, p95),
            reference=summarize(rows, base, base, latency),
            archive=fingerprint(path),
        ),
        rows,
        {BASE: base, key: pred},
    )


def run(action, key):
    require_cloud()
    if key not in RECIPES or action not in (
        "inspect",
        "experiment",
        "ablate",
        "verify",
    ):
        raise ValueError("unsupported action")
    result, rows, answers = measure("development", key)
    if action == "verify":
        if key == BASE:
            raise ValueError("missing candidate")
        freeze = Path("frozen.json")
        if not freeze.exists():
            with freeze.open("x") as f:
                json.dump(dict(key=key, archive=result["archive"]), f)
        if json.loads(freeze.read_text()) != dict(key=key, archive=result["archive"]):
            raise ValueError("candidate already frozen")
        fresh, other, paired = measure("confirmation", key)
        if {r["expected"] for r in rows} & {r["expected"] for r in other}:
            raise ValueError("复验编码重叠")
        independent = verify(prepare("development"), key)
        second = verify(prepare("confirmation"), key)
        result = dict(
            archive=result["archive"],
            fresh_archive=fresh["archive"],
            development=result["score"],
            reference=result["reference"],
            fresh_base=fresh["reference"],
            score=fresh["score"],
            consistent=independent == answers and second == paired,
        )
    return result


def main():
    require_cloud()
    request = json.loads(Path(sys.argv[1]).read_text())
    result = run(request["action"], request["recipe"])
    result.update(request=request, worker="zxing-0.3")
    temp = Path(sys.argv[2] + ".tmp")
    temp.write_text(json.dumps(result, allow_nan=False))
    os.replace(temp, sys.argv[2])


if __name__ == "__main__":
    main()
