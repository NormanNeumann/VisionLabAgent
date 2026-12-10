"""Select a counterexample before inspecting pixel evidence."""

import csv
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean

DATA = Path(__file__).resolve().parents[1] / "data/diagnosis"
SEEDS = (0, 1, 42)


def screen(folder=DATA):
    groups = defaultdict(dict)
    with (folder / "manifest.csv").open() as stream:
        ids = {
            r["id"]: r for r in csv.DictReader(stream) if r["role"] == "confirmation"
        }
    with (folder / "confirmation_images.csv").open() as stream:
        for row in csv.DictReader(stream):
            key, seed = row["id"], int(row["seed"])
            if key not in ids or seed in groups[key]:
                raise ValueError("unexpected or duplicate image")
            delta = float(row["selected"]) - float(row["baseline"])
            if not math.isclose(delta, float(row["change"]), abs_tol=1e-12):
                raise ValueError("score mismatch")
            groups[key][seed] = delta
    if set(groups) != set(ids) or any(set(g) != set(SEEDS) for g in groups.values()):
        raise ValueError("missing paired observations")
    misses = sorted(
        (mean(g.values()), key) for key, g in groups.items() if max(g.values()) < 0
    )
    result = dict(
        images=len(groups),
        negatives=len(misses),
        positives=sum(min(v.values()) > 0 for v in groups.values()),
    )
    if misses:
        _, key = misses[0]
        result.update(
            image=key,
            sha256=ids[key]["sha256"],
            scene=ids[key]["scene"],
            delta=groups[key],
        )
    return result


def explain(case, path=DATA / "pixels.json"):
    import json

    if not path.exists():
        return dict(available=False, summary="逐图混淆计数尚未生成，等待冻结权重复跑。")
    report = json.loads(path.read_text())
    names = ["building", "sky", "window", "stairs"]
    if (report["image"], report["image_sha256"], report["classes"]) != (
        case["image"],
        case["sha256"],
        names,
    ):
        raise ValueError("pixel evidence belongs to another sample or taxonomy")
    details = {}
    for s in SEEDS:
        pair = report["matrices"][str(s)]
        values = []
        for key in ("baseline", "selected"):
            c = pair[key]
            if len(c) != 4 or any(
                len(row) != 4 or any(type(x) != int or x < 0 for x in row) for row in c
            ):
                raise ValueError("invalid confusion matrix")
            support = [sum(row) for row in c]
            if key == "baseline":
                reference = support
            elif support != reference:
                raise ValueError("ground truth mismatch")
            values.append(
                [
                    (
                        c[i][i] / (support[i] + sum(row[i] for row in c) - c[i][i])
                        if support[i]
                        else None
                    )
                    for i in range(4)
                ]
            )
        deltas = {name: b - a for name, a, b in zip(names, *values) if a is not None}
        actual = case["delta"].get(s, case["delta"].get(str(s)))
        if abs(mean(deltas.values()) - actual) > 0.001:
            raise ValueError("paired scores disagree")
        before, after = pair["baseline"], pair["selected"]
        details[str(s)] = dict(
            sky_false_negative_increase=before[1][1] - after[1][1],
            sky_false_positive_change=sum(
                after[i][1] - before[i][1] for i in (0, 2, 3)
            ),
            sky_to_window_change=after[1][2] - before[1][2],
            iou_delta=deltas,
            sky_to_building_change=pair["selected"][1][0] - pair["baseline"][1][0],
        )
    stable = [
        n for n in names if all(v["iou_delta"].get(n, 0) < 0 for v in details.values())
    ]
    missed = all(
        v["sky_false_negative_increase"] > 0 and v["sky_false_positive_change"] <= 0
        for v in details.values()
    )
    return dict(
        available=True,
        summary_of_sky_errors=(
            "天空漏检在所有种子增加，误检均未增加。"
            if missed
            else "天空错误变化需分种子解释。"
        ),
        seeds=details,
        stable_declines=stable,
        sky_to_building_increased_all=all(
            v["sky_to_building_change"] > 0 for v in details.values()
        ),
        summary="跨三个种子均退步的在场类别："
        + ("、".join(stable) or "无")
        + ("。天空漏检增加且误检未增加。" if missed else "。")
        + (
            "天空误分为建筑在各个种子均增加。"
            if all(v["sky_to_building_change"] > 0 for v in details.values())
            else "天空误分为建筑增加的预测未在所有种子成立。"
        )
        + "机制归因仍需单变量对照。",
    )
