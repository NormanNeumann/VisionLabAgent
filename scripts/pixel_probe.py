"""Run with the pinned upstream repo on PYTHONPATH; CPU only, no training."""

import argparse, hashlib, io, json, zipfile
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from experiments.evaluate_multi_image import LUT, load_encoder, predict, confusion, ious
from experiments.multi_image import RESULTS, resize_rgb
from visionlab.diagnosis import screen, SEEDS


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--segformer", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(2)
    case = screen()
    key = case["image"]
    with zipfile.ZipFile(args.archive) as z:
        image = z.read(f"ADEChallengeData2016/images/training/{key}.jpg")
        mask = z.read(f"ADEChallengeData2016/annotations/training/{key}.png")
    assert hashlib.sha256(image).hexdigest() == case["sha256"]
    rgb = Image.open(io.BytesIO(image)).convert("RGB")
    gt = LUT[np.asarray(Image.open(io.BytesIO(mask)))]
    matrices = {}
    for seed in SEEDS:
        encoder = load_encoder("multi", seed)
        scores = []
        matrices[seed] = {}
        for label, folder in [
            ("baseline", RESULTS),
            ("selected", RESULTS.parent / "k_results"),
        ]:
            with np.load(folder / f"multi_{seed}_centers.npz") as frozen:
                pred = predict(encoder, resize_rgb(np.asarray(rgb)), frozen, gt.shape)
            c = confusion(gt, pred)
            matrices[seed][label] = c.tolist()
            scores.append(ious(c)[c.sum(axis=1) > 0].mean())
        if abs(scores[1] - scores[0] - case["delta"][seed]) > 0.001:
            raise ValueError("historical score not reproduced")
    report = dict(
        image=key,
        image_sha256=case["sha256"],
        mask_sha256=hashlib.sha256(mask).hexdigest(),
        classes=["building", "sky", "window", "stairs"],
        matrices=matrices,
    )
    args.output.write_text(json.dumps(report, indent=2))
    if args.segformer:
        from transformers import (
            SegformerForSemanticSegmentation,
            SegformerImageProcessor,
        )

        name = "nvidia/segformer-b0-finetuned-ade-512-512"
        model = SegformerForSemanticSegmentation.from_pretrained(name).eval()
        revision = model.config._commit_hash
        processor = SegformerImageProcessor.from_pretrained(name, revision=revision)
        with torch.inference_mode():
            output = model(**processor(rgb, return_tensors="pt"))
        ids = processor.post_process_semantic_segmentation(
            output, target_sizes=[gt.shape]
        )[0].numpy()
        # ADE challenge IDs are one-based; reserve a fifth prediction column for other.
        labels = np.where(LUT[ids + 1] == 255, 4, LUT[ids + 1])
        valid = gt != 255
        counts = np.bincount(
            5 * gt[valid].astype(int) + labels[valid], minlength=20
        ).reshape(4, 5)
        report["segformer"] = dict(
            revision=revision, gt_by_pred_plus_other=counts.tolist()
        )
        args.output.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
