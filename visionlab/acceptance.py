"""Deterministic comparisons. All thresholds use the adapter's native units."""

import math
from statistics import fmean
from typing import Annotated, Literal
from pydantic import Field, model_validator

from .policy import Strict
from .probes import IDENTIFIERS, overlap
from .store import digest

Label = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")]
Metrics = Annotated[dict[Label, float], Field(min_length=1, max_length=32)]
Ids = Annotated[list[Label], Field(max_length=20000)]


class MetricGuardrail(Strict):
    metric: Label
    kind: Literal["absolute", "delta", "relative"] = "absolute"
    lower: float | None = None
    upper: float | None = None
    each: bool = False

    @model_validator(mode="after")
    def bounds(self):
        if self.lower is None and self.upper is None:
            raise ValueError("指标至少需要一个阈值")
        if (
            self.lower is not None
            and self.upper is not None
            and self.lower > self.upper
        ):
            raise ValueError("指标上下限冲突")
        return self


def compile_rules(rules, contract):
    checks = list(contract.checks)
    for r in rules:
        mode, name = r["direction"], r["name"]
        if mode == "observe":
            continue
        if name == contract.metric and (mode, contract.direction) in (
            ("high", "min"),
            ("low", "max"),
        ):
            raise ValueError("任务书与适配器的主指标方向冲突")
        lo, hi = r["min"], r["max"]
        if mode == "high" and lo is None:
            mode, lo = "gain", 0.0
        elif mode == "low" and hi is None:
            mode, hi = "cap", 0.0
        checks.append(
            MetricGuardrail(
                metric=name,
                kind="delta" if mode in ("gain", "cap") else "absolute",
                lower=lo,
                upper=hi,
                each=r["each"],
            )
        )
    return list(dict.fromkeys(checks))


class Partition(Strict):
    ids: Ids
    sources: Ids = Field(default_factory=list)
    batches: Ids = Field(default_factory=list)

    @model_validator(mode="after")
    def shape(self):
        if not self.ids or len(set(self.ids)) != len(self.ids):
            raise ValueError("样本 ID 为空或重复")
        for entries in (self.ids, self.sources, self.batches):
            if entries and (
                len(entries) != len(self.ids)
                or any(not v.strip() or v.strip() != v for v in entries)
            ):
                raise ValueError("来源与批次必须逐样本对应且不可留空")
        return self


class Manifest(Strict):
    train: Partition
    dev: Partition
    held: Partition

    @model_validator(mode="after")
    def disjoint(self):
        for field, title in IDENTIFIERS.items():
            parts = [getattr(s, field) for s in (self.train, self.dev, self.held)]
            if any(parts) and not all(parts):
                raise ValueError(title + "信息不完整")
            labels = ("训练集", "开发集", "封存集")
            for i, values in enumerate(parts):
                for j in range(i):
                    if matches := set(parts[j]).intersection(values):
                        raise overlap(
                            field, matches, labels[j], labels[i], self.model_dump()
                        )
        return self


class Evidence(Strict):
    seeds: dict[Label, Metrics] = Field(default_factory=dict, max_length=64)
    ids: Ids = Field(default_factory=list)
    estimates: list[float] = Field(default_factory=list, max_length=20000)
    targets: list[float] = Field(default_factory=list, max_length=20000)
    predictions: list[int] = Field(default_factory=list, max_length=20000)
    labels: list[int] = Field(default_factory=list, max_length=20000)
    weights_sha256: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")


class Measurement(Strict):
    metrics: Metrics
    evidence: Evidence


def close(x, y):
    return math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)


def validate_result(c, event, reference):
    ev = event.evidence or Evidence()
    base = (reference.evidence or Evidence()) if reference else None
    if len(set(ev.ids)) != len(ev.ids) or any(
        not x.strip() or x != x.strip() for x in ev.ids
    ):
        raise ValueError("样本 ID 必须非空且唯一")
    if any(not s.strip() or s != s.strip() for s in ev.seeds):
        raise ValueError("请填写有效的种子 ID")
    if c.manifest:
        expected = (
            c.manifest.held if event.phase.startswith("verify") else c.manifest.dev
        )
        if ev.ids != expected.ids:
            raise ValueError("回执与登记的评测样本不一致")
    if base and (
        ev.ids != base.ids
        or ev.labels != base.labels
        or ev.targets != base.targets
        or ev.seeds.keys() != base.seeds.keys()
    ):
        raise ValueError("对照与候选的样本、标签或随机种子不一致")
    if ev.targets or ev.estimates:
        if (
            ev.labels
            or ev.predictions
            or not ev.ids
            or len(ev.targets) != len(ev.ids)
            or len(ev.estimates) != len(ev.ids)
            or "rmse" not in event.metrics
        ):
            raise ValueError("回归估计、目标和样本 ID 必须逐一对应")
        errors = [x - y for x, y in zip(ev.estimates, ev.targets)]
        if any(not math.isfinite(d * d) for d in errors):
            raise ValueError("回归误差超出范围")
        try:
            metrics = dict(
                rmse=math.sqrt(fmean(d * d for d in errors)),
                mae=fmean(map(abs, errors)),
                bias=fmean(errors),
            )
        except OverflowError:
            raise ValueError("回归误差超出范围") from None
        if any(
            not close(event.metrics[k], v)
            for k, v in metrics.items()
            if k in event.metrics
        ):
            raise ValueError("回归指标与估计和目标复算不一致")
    if ev.labels or ev.predictions:
        if (
            not ev.ids
            or len(ev.ids) != len(ev.labels)
            or len(ev.labels) != len(ev.predictions)
            or "accuracy" not in event.metrics
        ):
            raise ValueError("分类预测、标签和样本 ID 必须逐一对应")
        actual = sum(p == y for p, y in zip(ev.predictions, ev.labels)) / len(ev.labels)
        if not close(event.metrics["accuracy"], actual):
            raise ValueError("准确率与预测和标签复算不一致")
    if any(g.each for g in c.checks) and not ev.seeds:
        raise ValueError("逐种子判定缺少种子回执")
    if ev.seeds:
        required = {c.metric, *c.guardrails, *(g.metric for g in c.checks)}
        if c.cost:
            required.add(c.cost)
        for k in required:
            if any(k not in row for row in ev.seeds.values()) or not close(
                event.metrics[k], fmean(row[k] for row in ev.seeds.values())
            ):
                raise ValueError("分种子数据缺失或均值不匹配")
    return dict(
        samples=len(ev.ids),
        accuracy_recomputed=bool(ev.labels),
        regression_recomputed=bool(ev.targets),
        config_sha256=digest(event.variant.model_dump()) if event.variant else "",
        weights_sha256=ev.weights_sha256,
        seeds=list(ev.seeds),
        sample_hash=digest(ev.ids) if ev.ids else "",
        labels_sha256=digest(dict(zip(ev.ids, ev.labels or ev.targets)))
        if ev.labels or ev.targets
        else "",
        predictions_sha256=digest(list(zip(ev.ids, ev.predictions or ev.estimates)))
        if ev.predictions or ev.estimates
        else "",
    )


def violations(c, base, candidate, before=None, after=None):
    failures = []
    for gate in c.checks:
        name = gate.metric
        if gate.each:
            if (
                not before
                or not after
                or not before.seeds
                or before.seeds.keys() != after.seeds.keys()
            ):
                raise ValueError("逐种子约束缺少配对回执")
            pairs = [(s, b, after.seeds[s]) for s, b in before.seeds.items()]
        else:
            pairs = [("mean", base, candidate)]
        for seed, ref, obs in pairs:
            val = obs[name]
            if gate.kind != "absolute":
                val -= ref[name]
                if gate.kind == "relative":
                    if ref[name] <= 0:
                        raise ValueError("相对变化需要正基线")
                    val /= ref[name]
            if not math.isfinite(val):
                raise ValueError("指标变化超出范围")
            if (
                gate.lower is not None
                and val < gate.lower
                and not close(val, gate.lower)
            ) or (
                gate.upper is not None
                and val > gate.upper
                and not close(val, gate.upper)
            ):
                failures.append(
                    dict(
                        metric=name,
                        seed=seed,
                        actual=val,
                        kind=gate.kind,
                        lower=gate.lower,
                        upper=gate.upper,
                    )
                )
    return failures
