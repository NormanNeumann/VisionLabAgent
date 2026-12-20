"""Offline pixel reconstruction. No candidate values or mechanisms are prescribed."""

from hashlib import sha256

import numpy as np
from sklearn.datasets import load_digits

from visionlab.acceptance import Evidence, Manifest, Measurement, Partition
from visionlab.pipeline import Contract, Variant

CAPABILITIES = {
    "data": "Digits 原始灰度图，遮挡第 4 行第 4 列，回归该像素的灰度值（0～16）",
    "split": "去重后按固定随机种子 42 切分，训练 60%、开发 20%、封存 20%",
    "metric": "rmse",
    "direction": "min",
    "unit": "灰度级",
    "guards": ["mae", "bias"],
    "baseline": "左右邻居均值，混入 10% 训练集中心灰度均值，裁剪到有效范围",
    "config": {"vertical": 0.0, "prior": 0.1, "offset": 0.0},
    "domains": {
        "vertical": {
            "lower": 0.0,
            "upper": 1.0,
            "step": 0.05,
            "meaning": "邻域估计中上下均值的权重，剩余为左右均值",
        },
        "prior": {
            "lower": 0.0,
            "upper": 1.0,
            "step": 0.05,
            "meaning": "训练集中心灰度均值的混合权重",
        },
        "offset": {
            "lower": -4.0,
            "upper": 4.0,
            "step": 0.25,
            "meaning": "裁剪前的灰度补偿",
        },
    },
}


def setup(project, revision):
    global images, partitions, prior
    images = {sha256(x.tobytes()).hexdigest(): x for x in load_digits().images}
    keys = list(images)
    np.random.default_rng(42).shuffle(keys)
    a, b = len(keys) * 3 // 5, len(keys) * 4 // 5
    partitions = dict(train=keys[:a], dev=keys[a:b], held=keys[b:])
    prior = np.mean([images[k][3, 3] for k in partitions["train"]])
    contract = Contract(
        project=project,
        revision=revision,
        metric="rmse",
        direction="min",
        tolerance=0,
        max_trials=5,
        manifest=Manifest(**{k: Partition(ids=v) for k, v in partitions.items()}),
    )
    base = Variant(
        key="base",
        change=CAPABILITIES["baseline"],
        hypothesis="复现邻域基线",
        config=CAPABILITIES["config"],
    )
    return contract, base, [], ("dev", "held")


def evaluate(variant, split, emit):
    ids = partitions[split]
    x = np.stack([images[k] for k in ids])
    truth = x[:, 3, 3].copy()
    x[:, 3, 3] = np.nan
    cfg = variant.config
    horizontal = (x[:, 3, 2] + x[:, 3, 4]) / 2
    vertical = (x[:, 2, 3] + x[:, 4, 3]) / 2
    local = horizontal * (1 - cfg["vertical"]) + vertical * cfg["vertical"]
    pred = np.clip(
        local * (1 - cfg["prior"]) + prior * cfg["prior"] + cfg["offset"], 0, 16
    )
    errors = pred - truth
    return Measurement(
        metrics=dict(
            rmse=float(np.sqrt(np.mean(errors**2))),
            mae=float(np.mean(abs(errors))),
            bias=float(np.mean(errors)),
        ),
        evidence=Evidence(ids=ids, estimates=pred.tolist(), targets=truth.tolist()),
    )
