"""Deterministic findings from the local runner. Never expose held-out identifiers."""

import json
from .store import digest

IDENTIFIERS = {"ids": "样本", "sources": "源图", "batches": "批次"}


class Blocked(ValueError):
    def __init__(self, message, **details):
        super().__init__(message)
        self.finding = dict(message=message, **details)


def overlap(field, matches, left, right, manifest, previous=""):
    return Blocked(
        f"{IDENTIFIERS[field]}跨分区泄漏，{left}与{right}重叠 {len(matches)} 项。请重新划分数据。",
        kind="overlap",
        field=field,
        count=len(matches),
        left=left,
        right=right,
        previous_trace=previous,
        manifest_hash=digest(manifest),
    )


def check_development(trace, text, candidate):
    """Only inspect the frozen candidate, or explain a failed selection."""
    c = trace["contract"]
    metric = c["metric"]
    results = [json.loads(line) for line in text.splitlines()]
    scores = [e.get("evidence") or {} for e in results if e["kind"] == "result"]
    for row, evidence in zip(trace["rounds"][1:], scores[1:]):
        key = row["variant"]["key"]
        if candidate and key != candidate:
            continue
        comparison = row["comparison"]
        for violation in comparison["violations"]:
            if comparison["delta"] > 0 and violation["metric"] != metric:
                raise Blocked(
                    f"{key} 的主指标改善，但 {violation['metric']} 未达已登记门槛"
                    f"（{violation['seed']}，实测 {violation['actual']:.6g}）。",
                    kind="guardrail",
                    candidate=key,
                    violation=violation,
                    metric=metric,
                )
        before = scores[0].get("seeds", {})
        after = evidence.get("seeds", {})
        if len(before) >= 2:
            changes = [after[s][metric] - before[s][metric] for s in before]
            if min(changes) < -1e-12 and max(changes) > 1e-12:
                raise Blocked(
                    f"{key} 的 {metric} 在不同种子上变化方向不一致"
                    f"（最小变化 {min(changes):.6g}，最大变化 {max(changes):.6g}）。",
                    kind="seeds",
                    candidate=key,
                    metric=metric,
                    direction=c["direction"],
                    seeds=len(changes),
                    low=min(changes),
                    high=max(changes),
                )


def suggestion(row, finding):
    """Preserve author text and existing guards. Never propose relaxing a threshold."""
    if finding["kind"] in ("overlap", "missing"):
        field = "data"
        title = IDENTIFIERS[finding["field"]]
        note = f"按{title} ID 隔离训练、开发和封存分区，重新划分并核对历次清单，已用封存数据不得复用。"
    else:
        field = "criteria"
        if finding["kind"] == "guardrail":
            note = f"即使主指标改善，也须逐项核对 {finding['violation']['metric']} 的已登记门槛，未通过时保留基线。"
        else:
            metric = finding["metric"]
            rules = row.get("rules", [])
            # A new per-seed rule must not displace an existing mean requirement.
            if (
                metric.strip()
                and len(rules) < 64
                and not any(r["name"].strip() == metric.strip() for r in rules)
            ):
                gate = (
                    dict(direction="gain", min=0.0)
                    if finding["direction"] == "max"
                    else dict(direction="cap", max=0.0)
                )
                return dict(rules=[*rules, dict(name=metric, each=True, **gate)])
            note = f"逐种子核对 {metric} 的变化方向，方向不一致时先复核波动原因。"
    old = row.get(field, "")
    updated = (old + "\n" if old else "") + note
    if note not in old and len(updated) <= 4000:
        return {field: updated}
    return {}
