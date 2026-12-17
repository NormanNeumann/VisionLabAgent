"""Isolated verification from frozen identities and raw development inputs. No planner imports."""

import csv, hashlib, io, json, sys, zipfile
from decimal import Decimal


def verify(file, plan):
    with open(file, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != plan["input_sha256"]:
            raise ValueError("input changed")
    result = {}
    with zipfile.ZipFile(file) as z:

        def rows(name):
            return list(csv.DictReader(io.StringIO(z.read(name).decode("utf-8-sig"))))

        if plan["kind"] == "zxing":
            from PIL import Image, ImageOps
            import zxingcpp as zx

            def read(image):
                codes = zx.read_barcodes(
                    image,
                    formats=zx.BarcodeFormat.DataMatrix,
                    return_errors=False,
                    try_downscale=True,
                    try_rotate=True,
                )
                return codes[0].text if len(codes) == 1 else ""

            samples = rows("diagnostic_manifest.csv")
            for group, (size, stretch) in plan["groups"].items():
                totals = dict(n=len(samples), wrong=0, reject=0, correct=0)
                for sample in samples:
                    im = Image.open(io.BytesIO(z.read(sample["image"]))).convert("L")
                    if (
                        hashlib.sha256(im.tobytes()).hexdigest()
                        != sample["pixels_sha256"]
                    ):
                        raise ValueError("image changed")
                    text = read(im)
                    if not text and (stretch or size > 1):
                        if stretch:
                            im = ImageOps.autocontrast(im, cutoff=1)
                        if size > 1:
                            im = im.resize(
                                tuple(d * size for d in im.size),
                                Image.Resampling.BICUBIC,
                            )
                        text = read(im)
                    totals[
                        (
                            "correct"
                            if text == sample["expected"]
                            else "wrong" if text else "reject"
                        )
                    ] += 1
                result[group] = totals
        else:
            source = rows("diagnostic_predictions.csv")
            samples = []
            for k in ("1", "0"):
                group = sorted(
                    (r for r in source if r["label"] == k),
                    key=lambda r: hashlib.sha256(r["sample"].encode()).hexdigest(),
                )
                samples.extend(r for i, r in enumerate(group) if i % 2)
            positive = {r["sample"] for r in samples if int(r["label"])}
            for group, (model, cut) in plan["groups"].items():
                hits = {
                    r["sample"]
                    for r in samples
                    if Decimal(r[model + "_score"]) > Decimal(str(cut))
                }
                result[group] = dict(
                    n=len(samples),
                    positive=len(positive),
                    miss=len(positive - hits),
                    fp=len(hits - positive),
                )
    return result


if __name__ == "__main__":
    print(json.dumps(verify(sys.argv[1], json.load(sys.stdin))))
