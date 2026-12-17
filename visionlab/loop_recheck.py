"""Isolated second decoder. Never import the planner or its transformations."""

import csv, hashlib, io, json, sys, zipfile
from pathlib import Path


def recheck(path, key):
    from PIL import Image, ImageFilter, ImageOps
    import zxingcpp as zx

    def read(im):
        codes = zx.read_barcodes(
            im,
            formats=zx.BarcodeFormat.DataMatrix,
            try_rotate=True,
            try_downscale=True,
            return_errors=False,
        )
        return codes[0].text if len(codes) == 1 else ""

    def transform(im, recipe):
        resize = 2
        if recipe == "stretch":
            im = ImageOps.autocontrast(im, cutoff=1)
        elif recipe == "median":
            im = im.filter(ImageFilter.MedianFilter(size=3))
        elif recipe == "sharpen":
            im = im.filter(ImageFilter.UnsharpMask(2, 180, 2))
        elif recipe in {"smooth", "smooth3"}:
            im = im.filter(ImageFilter.GaussianBlur(radius=0.65))
        elif recipe not in {"zoom2", "zoom3"}:
            raise ValueError("unknown variant")
        if recipe.endswith("3"):
            resize = 3
        return im.resize(
            tuple(d * resize for d in im.size), resample=Image.Resampling.BICUBIC
        )

    results = {"zoom2": [], key: []}
    with zipfile.ZipFile(path) as z:
        for row in csv.DictReader(
            io.StringIO(z.read("diagnostic_manifest.csv").decode("utf-8-sig"))
        ):
            image = Image.open(io.BytesIO(z.read(row["image"]))).convert("L")
            if hashlib.sha256(image.tobytes()).hexdigest() != row["pixels_sha256"]:
                raise ValueError("bad pixels")
            first = read(image)
            for recipe, out in results.items():
                if recipe == "fallback":
                    out.append(
                        first
                        or read(transform(image, "zoom2"))
                        or read(transform(image, "smooth"))
                    )
                else:
                    out.append(first or read(transform(image, recipe)))
    return results


if __name__ == "__main__":
    if (
        sys.platform != "linux"
        or Path("/sys/class/dmi/id/product_name").read_text().strip()
        != "Google Compute Engine"
    ):
        raise SystemExit("GCE only")
    print(json.dumps(recheck(*sys.argv[1:])))
