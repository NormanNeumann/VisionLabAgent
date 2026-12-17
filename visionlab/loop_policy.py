"""Bounded research decisions. The planner selects a key, never an executable."""

from __future__ import annotations

VERSION = "0.3.0"
BASE = "zoom2"
# Human-readable descriptions are shared by the workbench, worker and verifier.
RECIPES = {
    BASE: ("仅放大 2 倍", "当前基线"),
    "fallback": (
        "仅拒读时降噪再试",
        "保留已有读码，仅对两次均拒读的图片追加轻度降噪和 2 倍放大",
    ),
    "smooth": ("轻度降噪后放大 2 倍", "低对比度图的噪声可能干扰边界判定"),
    "sharpen": ("锐化后放大 2 倍", "严重模糊时，增强边缘可能减少拒读"),
    "zoom3": ("仅放大 3 倍", "改变采样尺度可能缓解码元定位偏差"),
    "smooth3": ("轻度降噪后放大 3 倍", "降噪效果可能依赖采样尺度"),
    "median": ("中值滤波后放大 2 倍", "局部异常像素可能干扰低对比度读码"),
    "stretch": ("灰度拉伸后放大 2 倍", "灰度映射可能改善暗弱边界"),
}
LABEL = {
    "inspect": "检查基线",
    "experiment": "验证假设",
    "ablate": "单因素消融",
    "verify": "冻结并复验",
    "stop": "停止研究",
}


def stats_ok(base, score, settings):
    return (
        score["wrong"] <= base["wrong"]
        and score["lost"] <= settings["max_lost"]
        and (
            settings["max_p95_ms"] is None or score["p95_ms"] <= settings["max_p95_ms"]
        )
    )


def grade(base, score, settings):
    return (
        stats_ok(base, score, settings)
        and score["correct"] - base["correct"] >= settings["gain"]
    )


def outcome(base, score, settings):
    if score["wrong"] > base["wrong"]:
        return "误读增加，淘汰"
    if score["lost"] > settings["max_lost"]:
        return "新增失败超过上限，淘汰"
    if settings["max_p95_ms"] is not None and score["p95_ms"] > settings["max_p95_ms"]:
        return "P95 延迟超限，淘汰"
    gain = score["correct"] - base["correct"]
    return f"净增 {gain:+d} 张，" + (
        "达到目标" if gain >= settings["gain"] else "未达到目标"
    )


def decision(action, recipe, reason):
    hypothesis = RECIPES[recipe][1]
    predicted = "读对数增加且误读不增加"
    against = "净增不足或新增失败、延迟超出任务上限"
    if action == "inspect":
        hypothesis, predicted, against = (
            "拒读可能集中在少数退化条件",
            "按样本找出主要失败组",
            "没有失败样本，或剩余可改善量不足",
        )
    elif action == "verify":
        hypothesis = "候选改善可迁移到未参与选型的新编码"
        predicted = "独立解码逐样本一致，新编码仍满足全部门槛"
        against = "复算不一致或任何门槛未通过，保持原基线"
    elif action == "ablate":
        hypothesis, predicted, against = (
            "组合中的单一因素可能已足够",
            "简化后仍可达到目标",
            "简化后改善消失",
        )
    elif action == "stop":
        hypothesis, predicted, against = (
            "当前证据已到达研究边界",
            "保留证据并结束",
            "新数据或授权需另建委托",
        )
    return dict(
        action=action,
        recipe=recipe,
        reason=reason,
        hypothesis=hypothesis,
        prediction=predicted,
        falsification=against,
    )


def candidates(spec, steps):
    """Only completed observations can affect choices. Reserve one action for verification."""
    scores = {
        s["plan"]["recipe"]: s["result"]["score"]
        for s in steps
        if s["plan"]["action"] in ("inspect", "experiment", "ablate")
    }

    def stop(why):
        return [decision("stop", BASE, why)]

    if BASE not in scores:
        return [decision("inspect", BASE, "重新解码开发图，定位剩余拒读和误读")]
    base = scores[BASE]
    left = spec["max_steps"] - len(steps)
    if steps[-1]["plan"]["action"] == "verify":
        v = steps[-1]["result"]
        if not v["consistent"]:
            return stop("独立复算不一致，暂缓替换")
        if grade(v["fresh_base"], v["score"], spec):
            return stop("新编码复验通过，可列为候选，尚未验证真实产线")
        return stop(
            "新编码未通过，保留基线。" + outcome(v["fresh_base"], v["score"], spec)
        )
    if base["n"] - base["correct"] < spec["gain"]:
        return stop("基线剩余失败量小于目标净增量，目标不可达")
    if left < 1:
        return stop("动作额度用尽，未完成复验")
    eligible = [k for k, v in scores.items() if k != BASE and grade(base, v, spec)]
    if eligible:
        best = min(
            eligible,
            key=lambda k: (
                scores[k]["wrong"],
                -scores[k]["correct"],
                scores[k]["lost"],
                k == "smooth3",
                scores[k]["p95_ms"],
            ),
        )
        missing = [k for k in ("smooth", "zoom3") if k not in scores]
        if best == "smooth3" and missing:
            if left <= len(missing):
                return stop("余量不足以完成组合消融和独立复验，未采纳")
            return [
                decision("ablate", k, "组合方案达标，分离降噪与倍率贡献")
                for k in missing
            ]
        return [
            decision(
                "verify", best, "开发指标已达标，冻结参数。复验结果不得用于再次选型"
            )
        ]
    if left == 1:
        return stop("只剩复验额度，无合格候选，保留基线")
    frontier = base["correct"]
    stagnant = 0
    for k, score in scores.items():
        if k == BASE:
            continue
        if stats_ok(base, score, spec) and score["correct"] > frontier:
            frontier, stagnant = score["correct"], 0
        else:
            stagnant += 1
    if stagnant >= spec["patience"]:
        return stop(f"连续 {stagnant} 轮没有安全改善，保留基线")
    # Re-rank according to remaining failures in the best safe trial, including new failures.
    leader = max(
        (k for k in scores if k == BASE or stats_ok(base, scores[k], spec)),
        key=lambda k: scores[k]["correct"],
    )
    failure = scores[leader]["failures"]
    group = max(sorted(failure), key=failure.get, default="mixed")
    if group.startswith("contrast"):
        order = ["smooth", "median", "stretch", "sharpen", "zoom3", "smooth3"]
    elif group.startswith("blur"):
        order = ["sharpen", "zoom3", "smooth", "smooth3", "median", "stretch"]
    else:
        order = ["zoom3", "smooth", "sharpen", "smooth3", "median", "stretch"]
    # A positive but insufficient smooth result justifies a factor interaction test.
    if leader == "smooth":
        order.remove("smooth3")
        order.insert(0, "smooth3")
    smooth = scores.get("smooth")
    retry = bool(smooth and smooth["won"] and smooth["lost"] and base["reject"])
    if retry:
        order.insert(0, "fallback")
    options = []
    for key in order:
        if key in scores:
            continue
        if key == "smooth3" and left < 2 + sum(
            k not in scores for k in ("smooth", "zoom3")
        ):
            continue
        why = f"{RECIPES[leader][0]}在 {group} 仍有 {failure.get(group,0)} 张失败"
        if len(steps) > 1:
            why += "。上轮" + outcome(base, steps[-1]["result"]["score"], spec)
        if key == "fallback":
            why = f'降噪单独使用挽回 {smooth["won"]} 张但新增 {smooth["lost"]} 张失败。保留基线输出，只重试拒读图。'
        options.append(decision("experiment", key, why))
    return options or stop("已用尽授权候选，没有满足全部门槛的配置")


def final_result(steps):
    if not steps or steps[-1]["plan"]["action"] != "verify":
        return "hold"
    v = steps[-1]["result"]
    return "candidate" if v["consistent"] and v.get("passed") else "hold"
