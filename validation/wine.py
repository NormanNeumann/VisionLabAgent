"""Offline nearest-neighbour classification with fixed partitions and no network."""

from hashlib import sha256

from sklearn.datasets import load_wine
from sklearn.model_selection import train_test_split
import numpy as np

from visionlab.acceptance import Evidence, Manifest, Measurement, Partition
from visionlab.pipeline import Contract, Variant

DESIGN = {
    "data": "scikit-learn Wine · 178 条化学分析记录，13 个特征，3 类",
    "split": "按类别分层，固定种子 42。训练 106 条，开发和封存各 36 条",
    "metric": "accuracy",
    "direction": "max",
    "unit": "比例",
    "baseline": "原始量纲下的 5 近邻等权投票",
    "config": {"neighbors": 5, "standardize": False, "weighted": False},
    "factors": [
        {"parameter": "neighbors", "value": 9, "mechanism": "扩大邻域可抑制局部噪声"},
        {
            "parameter": "weighted",
            "value": True,
            "mechanism": "较近样本更能反映类别边界",
            "responds_to": "shortfall",
        },
        {
            "parameter": "standardize",
            "value": True,
            "mechanism": "原始量纲使大数值特征主导距离",
            "responds_to": "regression",
        },
    ],
}


def setup(project, revision):
    global data, labels, partitions, ids
    data, labels = load_wine(return_X_y=True)
    ids = [sha256(row.tobytes()).hexdigest() for row in data]
    pool, held = train_test_split(
        range(len(labels)), test_size=0.2, stratify=labels, random_state=42
    )
    train, dev = train_test_split(
        pool, test_size=0.25, stratify=labels[pool], random_state=42
    )
    partitions = dict(train=train, dev=dev, held=held)
    manifest = Manifest(
        **{
            key: Partition(ids=[ids[i] for i in group])
            for key, group in partitions.items()
        }
    )
    contract = Contract(
        project=project,
        revision=revision,
        metric="accuracy",
        direction="max",
        tolerance=0,
        manifest=manifest,
        max_trials=3,
    )
    base = Variant(
        key="base",
        change=DESIGN["baseline"],
        hypothesis="复现原始配置",
        config=DESIGN["config"],
    )
    # The workbench constructs candidates from the approved declaration.
    return contract, base, [], ("dev", "held")


def evaluate(variant, split, emit):
    train = partitions["train"]
    test = partitions[split]
    a, b = data[train], data[test]
    if variant.config["standardize"]:
        mean, scale = a.mean(axis=0), a.std(axis=0)
        a, b = (a - mean) / scale, (b - mean) / scale
    distances = np.linalg.norm(b[:, None, :] - a[None, :, :], axis=2)
    neighbors = distances.argsort(axis=1, kind="stable")[
        :, : int(variant.config["neighbors"])
    ]
    predictions = []
    for row, indices in enumerate(neighbors):
        weights = (
            1 / np.maximum(distances[row, indices], 1e-12)
            if variant.config["weighted"]
            else None
        )
        votes = np.bincount(labels[train][indices], weights=weights)
        predictions.append(int(votes.argmax()))
    return Measurement(
        metrics={"accuracy": float(np.mean(labels[test] == predictions))},
        evidence=Evidence(
            ids=[ids[i] for i in test],
            predictions=predictions,
            labels=labels[test].tolist(),
        ),
    )
