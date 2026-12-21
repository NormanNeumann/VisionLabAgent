"""Project-neutral research protocol. Training is supplied by the experiment host."""

from __future__ import annotations

import sys
import math
import time
import uuid
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .policy import Strict
from .design import Design
from .acceptance import (
    Evidence,
    Manifest,
    Measurement,
    MetricGuardrail,
    validate_result,
    violations,
)

Label = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")]
Key = Annotated[str, Field(pattern="^[a-zA-Z0-9_-]{1,64}$")]


class Contract(Strict):
    design: Design | None = None
    project: Key
    revision: int = Field(ge=1)
    metric: Label
    direction: Literal["max", "min"]
    tolerance: float = Field(ge=0)
    reference: float | None = None
    reference_source: str = Field(default="", max_length=500)
    cost: Label | None = None
    min_saving: float = Field(default=0.1, gt=0, le=1)
    max_trials: int = Field(default=2, ge=1, le=8)
    guardrails: dict[Label, float] = Field(default_factory=dict, max_length=12)
    checks: list[MetricGuardrail] = Field(default_factory=list, max_length=80)
    manifest: Manifest | None = None
    environment_sha256: str = Field(default="", pattern="^([a-f0-9]{64})?$")
    human_override: bool = False
    adapter_sha256: str = Field(default="", pattern="^([a-f0-9]{64})?$")
    simulated: bool = False
    plan_hash: str = Field(default="", pattern="^([a-f0-9]{64})?$")

    @model_validator(mode="after")
    def check(self):
        if self.design:
            plan = self.design
            if (
                self.metric != plan.space.metric
                or self.direction != plan.space.direction
                or self.adapter_sha256 != plan.adapter_sha256
                or not self.manifest
                or self.simulated
                or self.max_trials > plan.trials
                or self.cost
            ):
                raise ValueError("任务书设计与适配器的指标、分区、代码或预算不一致")
        if self.reference is not None and not self.reference_source.strip():
            raise ValueError("外部基线需要注明来源与评测口径")
        bounds = {}
        for g in self.checks:
            idx = (g.metric, g.kind, g.each)
            lo, hi = bounds.get(
                idx,
                (
                    -math.inf,
                    (
                        self.guardrails.get(g.metric, math.inf)
                        if g.kind == "absolute" and not g.each
                        else math.inf
                    ),
                ),
            )
            lo = max(lo, g.lower) if g.lower is not None else lo
            hi = min(hi, g.upper) if g.upper is not None else hi
            if lo > hi:
                raise ValueError("联合约束互相冲突")
            bounds[idx] = (lo, hi)
        if self.cost == self.metric:
            raise ValueError("资源指标不能与主指标相同")
        return self


class Variant(Strict):
    key: Key
    change: str = Field(min_length=1, max_length=500)
    hypothesis: str = Field(min_length=1, max_length=500)
    reject_if: str = Field(default="", max_length=500)
    priority: int = Field(default=0, ge=0, le=100)
    addresses: list[Label] = Field(default_factory=list, max_length=32)
    bounds: dict[Label, list[float]] = Field(default_factory=dict, max_length=12)
    config: dict[Label, float | str | bool] = Field(default_factory=dict, max_length=24)

    @model_validator(mode="after")
    def check(self):
        for key, limit in self.bounds.items():
            if (
                len(limit) != 2
                or type(self.config.get(key)) not in (float, int)
                or not limit[0] <= self.config[key] <= limit[1]
            ):
                raise ValueError("候选数值超出授权范围")
        if any(isinstance(v, str) and len(v) > 500 for v in self.config.values()):
            raise ValueError("配置过长")
        return self


class Event(Strict):
    seq: int = Field(ge=1)
    run: str = Field(pattern="^[a-f0-9]{32}$")
    phase: Literal[
        "baseline", "trial", "verify_base", "verify_trial", "finish", "error"
    ]
    kind: Literal["start", "point", "result", "end"]
    at: float = Field(ge=0)
    variant: Variant | None = None
    step: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    metrics: dict[Label, float] = Field(default_factory=dict, max_length=32)
    split: str = Field(default="", max_length=128)
    note: str = Field(default="", max_length=1000)
    timed_out: bool = False
    contract: Contract | None = None
    evidence: Evidence | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.timed_out and self.phase != "error":
            raise ValueError("仅中断事件可标记超时")
        if self.kind != "result" and self.evidence is not None:
            raise ValueError("仅结果事件可携带样本或种子明细")
        if self.kind != "point" and (self.step or self.total):
            raise ValueError("步序仅用于采样")
        if self.kind != "start" and (self.variant or self.split):
            raise ValueError("配置只在开始时登记")
        if self.kind in ("start", "end") and self.metrics:
            raise ValueError("开始和终止事件不能代替结果")
        if (self.kind == "end") != (self.phase in ("finish", "error")):
            raise ValueError("事件类型不匹配")
        return self


def value(row, c):
    if (
        c.metric not in row
        or any(k not in row for k in c.guardrails)
        or any(g.metric not in row for g in c.checks)
    ):
        raise ValueError("回执缺少主指标或约束指标")
    if c.cost and (c.cost not in row or row[c.cost] < 0):
        raise ValueError("缺少有效的成本指标")
    return row[c.metric]


def compare(base, candidate, c, before=None, after=None):
    delta = (value(candidate, c) - value(base, c)) * (1 if c.direction == "max" else -1)
    saving = None
    if c.cost and base[c.cost] > 0:
        saving = 1 - candidate[c.cost] / base[c.cost]
    failed = violations(c, base, candidate, before, after)
    failed.extend(
        dict(
            metric=k,
            seed="mean",
            actual=candidate[k],
            kind="absolute",
            lower=None,
            upper=cap,
        )
        for k, cap in c.guardrails.items()
        if candidate[k] > cap
    )
    safe = not failed
    comparable = safe and (
        delta >= -c.tolerance or math.isclose(delta, -c.tolerance, abs_tol=1e-12)
    )
    if not math.isfinite(delta) or (saving is not None and not math.isfinite(saving)):
        raise ValueError("比较结果超出范围")
    return dict(
        delta=delta,
        saving=saving,
        safe=safe,
        violations=failed,
        comparable=comparable,
        better=comparable and delta > 0,
        cheaper=comparable
        and saving is not None
        and (
            saving >= c.min_saving or math.isclose(saving, c.min_saving, abs_tol=1e-12)
        ),
    )


def winner(c, results):
    base = results[0].metrics
    eligible = []
    for row in results:
        if row.phase != "trial":
            continue
        diff = compare(base, row.metrics, c, results[0].evidence, row.evidence)
        qualifies = c.design.passes(diff, row.variant.key) if c.design else diff["comparable"]
        if qualifies:
            eligible.append((diff["cheaper"], diff["delta"], row))
    return max(eligible, key=lambda t: t[:2])[2].variant if eligible else None


def verdict(c, results):
    # Never compare development scores to an upstream test-set result.
    paired = results[-1].phase == "verify_trial"
    a = results[-2 if paired else -1].metrics
    diff = (
        compare(a, results[-1].metrics, c, results[-2].evidence, results[-1].evidence)
        if paired
        else {}
    )
    ref_ok = None
    if c.reference is not None:
        signed = (value(a, c) - c.reference) * (1 if c.direction == "max" else -1)
        ref_ok = (
            signed >= -c.tolerance or math.isclose(signed, -c.tolerance, abs_tol=1e-12)
        ) and all(a[k] <= v for k, v in c.guardrails.items())
    if ref_ok is False:
        state = "复现存在差距，先核对原项目评测协议"
    elif not paired:
        state = "开发阶段没有合格候选，仅完成原始基线复核"
    elif not diff["safe"]:
        state = "约束超限，保留基线"
    elif not diff["comparable"]:
        state = "候选退步超过容差，保留基线"
    elif diff["cheaper"]:
        state = "指标满足容差，资源消耗下降"
    elif diff["better"]:
        state = "候选指标提升"
    else:
        state = "候选指标在容差内，未确认额外收益"
    accepted = (
        paired
        and ref_ok is not False
        and diff["comparable"]
        and (diff["better"] or diff["cheaper"])
    )
    if c.design and paired and ref_ok is not False:
        accepted = c.design.passes(diff, results[-1].variant.key)
        if not accepted and diff["safe"]:
            state = "封存增益未达到事前预测，保留基线"
    if c.human_override:
        state = "人工覆写，结论仅供参考 · " + state
    return dict(
        stop_reason=(
            "human_override"
            if c.human_override
            else (
                "baseline_gap"
                if ref_ok is False
                else (
                    "confirmed"
                    if accepted
                    else "falsified"
                    if paired and c.design
                    else "not_confirmed"
                    if paired
                    else "no_eligible_candidate"
                )
            )
        ),
        **diff,
        reference_met=ref_ok,
        summary=state,
        reproduction=(
            "未提供外部基准"
            if ref_ok is None
            else ("复现达到约定门槛" if ref_ok else "复现未达标")
        ),
    )


def development_stop(c, trials):
    """Return a terminal reason only for exhausted, unverified development designs."""
    if (
        not c.design
        or not trials
        or any(c.design.passes(r["comparison"], r["variant"]["key"]) for r in trials)
    ):
        return None
    if len(trials) == len(c.design.space.factors):
        return "falsified"
    if len(trials) >= c.max_trials:
        return "trial_limit"
    return None


def inspect(events):
    """Reduce an ordered prefix; a missing tail is never a completed experiment."""
    if not events or len(events) > 10000:
        raise ValueError("需要 1 到 10000 行事件")
    c = events[0].contract
    if c is None:
        raise ValueError("首条事件缺少任务约定")
    results = []
    rounds = []
    active = None
    last = total = 0
    state = "进行中"
    seen = {}
    splits = {}
    run = events[0].run
    outcome = None
    trials = []
    dev_stop = None
    for i, e in enumerate(events):
        if (
            e.run != run
            or e.seq != i + 1
            or (i and (e.contract is not None or e.at < events[i - 1].at))
            or state != "进行中"
        ):
            raise ValueError("事件顺序、运行编号或结束状态冲突")
        if e.kind == "end":
            if e.phase == "error":
                state = "执行失败"
            elif (
                active is None
                and results
                and results[-1].phase == "trial"
                and (dev_stop := development_stop(c, trials))
            ):
                state = "人工覆写" if c.human_override else "开发结束"
            elif (
                e.phase == "finish"
                and active is None
                and results
                and (
                    results[-1].phase == "verify_trial"
                    or (
                        results[-1].phase == "verify_base"
                        and winner(c, results) is None
                    )
                )
            ):
                state = (
                    "模拟完成"
                    if c.simulated
                    else ("人工覆写" if c.human_override else "已复验")
                )
                outcome = None if c.simulated else verdict(c, results)
            else:
                raise ValueError("复验未完成")
            continue
        if e.kind == "start":
            if active or not e.variant or not e.split:
                raise ValueError("轮次开始信息无效")
            prev = results[-1].phase if results else None
            valid = {
                None: ["baseline"],
                "baseline": ["trial"],
                "trial": ["trial", "verify_base"],
                "verify_base": ["verify_trial"],
                "verify_trial": [],
            }
            if e.phase not in valid[prev]:
                raise ValueError("必须先对照、再试验，最后冻结复验")
            key = e.variant.key
            if c.design:
                if e.phase == "baseline" and e.variant != c.design.variants()[0]:
                    raise ValueError("基线与签发设计不一致")
                if e.phase == "trial":
                    expected, reason = c.design.choice(trials)
                    if e.variant != expected or e.note != reason:
                        raise ValueError("候选配置或反馈路径与签发设计不一致")
                if e.phase == "verify_base" and winner(c, results) is None:
                    raise ValueError("没有达到事前预测的候选，禁止接触封存分区")
            if e.phase.startswith("verify"):
                if (
                    e.split == splits["dev"]
                    or e.split != splits.setdefault("verify", e.split)
                    or seen.get(key) != e.variant
                    or (key == results[0].variant.key) != (e.phase == "verify_base")
                ):
                    raise ValueError("复验分区或冻结参数不一致")
                if e.phase == "verify_trial" and e.variant != winner(c, results):
                    raise ValueError("复验必须使用按开发结果冻结的合格候选")
            else:
                if (
                    key in seen
                    or len(seen) > c.max_trials
                    or e.split != splits.setdefault("dev", e.split)
                ):
                    raise ValueError("重复配置、分区漂移或超预算")
                seen[key] = e.variant
            active = e
            last = total = 0
            rounds.append(
                dict(
                    phase=e.phase,
                    variant=e.variant.model_dump(),
                    split=e.split,
                    note=e.note,
                    points=[],
                    metrics={},
                    started=e.at,
                )
            )
        elif (
            active is None
            or e.phase != active.phase
            or e.variant is not None
            or e.split
        ):
            raise ValueError("回执没有对应的轮次")
        elif e.kind == "point":
            if (
                not last < e.step <= e.total
                or (total and e.total != total)
                or not e.metrics
            ):
                raise ValueError("进度或指标异常")
            last, total = e.step, e.total
            rounds[-1]["points"].append(
                dict(step=last, total=total, metrics=e.metrics, at=e.at)
            )
        else:
            value(e.metrics, c)
            ref = (
                results[-1]
                if e.phase == "verify_trial"
                else results[0]
                if e.phase == "trial"
                else None
            )
            if e.phase == "verify_base":
                development = results[0].evidence or Evidence()
                held = e.evidence or Evidence()
                if bool(development.ids) != bool(held.ids) or set(
                    development.ids
                ).intersection(held.ids):
                    raise ValueError("开发与封存样本 ID 缺失或重叠")
                if development.seeds.keys() != held.seeds.keys():
                    raise ValueError("封存复验必须使用开发阶段登记的种子")
            proof = validate_result(
                c, e.model_copy(update={"variant": active.variant}), ref
            )
            rounds[-1].update(
                evidence=proof,
                metrics=e.metrics,
                elapsed=round(e.at - active.at, 4),
                comparison=(
                    compare(ref.metrics, e.metrics, c, ref.evidence, e.evidence)
                    if ref
                    else None
                ),
            )
            if c.design and e.phase in ("trial", "verify_trial"):
                rounds[-1]["prediction_met"] = c.design.passes(rounds[-1]["comparison"], active.variant.key)
                if e.phase == "trial":
                    trials.append(rounds[-1])
            results.append(e.model_copy(update={"variant": active.variant}))
            active = None
    stop = dev_stop
    if state == "执行失败":
        stop = "time_limit" if events[-1].timed_out else "insufficient_evidence"
    elif outcome:
        stop = outcome["stop_reason"]
        if (
            stop == "no_eligible_candidate"
            and sum(r.phase == "trial" for r in results) >= c.max_trials
        ):
            stop = "trial_limit"
            outcome["stop_reason"] = stop
    if state == "人工覆写":
        stop = "human_override"
    conclusion = ""
    if c.design:
        conclusion = {
            "falsified": (
                "封存反例否决了冻结候选。保留基线，不再用封存结果选型。"
                if outcome
                else "全部预登记候选均未在开发集达到预测。保留基线，封存集未开启。"
            ),
            "trial_limit": "轮次预算已用完，仍有未检验的假设。封存集未开启，需审批后才能增加预算。",
            "confirmed": "独立分区达到事前预测和全部约束，停止选型。",
            "baseline_gap": "原始基线未复现，先核对评测协议。",
            "human_override": "存在人工覆写，结果仅供参考。",
            "time_limit": "已达到作业时限，未完成的测量不能用于证伪。",
            "insufficient_evidence": "运行中断，现有证据不能判定假设。",
        }.get(stop, "")
    return dict(
        run=run,
        conclusion=conclusion,
        stop_reason=stop,
        status=state,
        contract=c.model_dump(),
        rounds=rounds,
        outcome=outcome,
        updated=events[-1].at,
        seq=len(events),
        error=events[-1].note if state == "执行失败" else "",
    )


def parse(text):
    if len(text.encode()) > 4_000_000 or text.count("\n") > 10000:
        raise ValueError("日志超过 4 MB 或 10000 行")
    lines = text.splitlines()
    parsed = []
    for idx, line in enumerate(lines, 1):
        try:
            parsed.append(Event.model_validate_json(line))
        except Exception as exc:
            raise ValueError(
                f"第 {idx} 行事件字段不符合协议（需包含 seq/run/phase/kind/at，首行含 contract）"
            ) from exc
    # Recognize the two templates shipped before simulated was recorded.
    # Only match the exact built-in baseline description and placeholder split.
    if parsed and parsed[0].contract and parsed[0].variant:
        first = parsed[0]
        base = first.variant
        template = (
            first.split == "dev_split"
            and base.key == "baseline"
            and base.change == "原始基线配置"
            and (base.hypothesis, base.config)
            in (
                ("建立开发集统一基线", {"norm": False}),
                ("建立同分区基线对照", {"scale": 1.0}),
            )
            and first.contract.metric == "val_acc"
            and first.contract.cost == "latency_ms"
        )
        if template and not first.contract.simulated:
            marked = first.contract.model_copy(update={"simulated": True})
            parsed[0] = first.model_copy(update={"contract": marked})
    return inspect(parsed)


def drive(
    contract,
    baseline,
    candidates,
    evaluate,
    send,
    *,
    splits,
    select=None,
    before_verify=None,
):
    """Experiment hosts provide trusted callables. No imports, paths or shell strings from a model."""
    if (
        not candidates
        or len({v.key for v in [baseline, *candidates]}) != len(candidates) + 1
    ):
        raise ValueError("至少需要一个候选且名称不能重复")
    if len(splits) != 2 or not all(splits) or splits[0] == splits[1]:
        raise ValueError("需提供不同的开发与复验分区标识")
    if contract.design:
        base, variants = contract.design.variants()
        if baseline != base or candidates != variants or select:
            raise ValueError("禁止替换签发的对照、候选或选择策略")
    run = uuid.uuid4().hex
    events = []
    results = []
    size = 0

    def emit(phase, kind, **data):
        nonlocal size
        e = Event(
            run=run,
            seq=len(events) + 1,
            phase=phase,
            kind=kind,
            at=time.time(),
            contract=contract if not events else None,
            **data,
        )
        line = e.model_dump_json(exclude_defaults=True)
        size += len(line.encode()) + 1
        if size > 4_000_000 or len(events) >= 10000:
            raise ValueError("事件过多，请降低采样频率")
        if kind == "result":
            inspect([*events, e])
        events.append(e)
        send(line + "\n")

    def measure(v, phase, split, reason):
        emit(phase, "start", variant=v, split=split, note=reason)
        last = expected = 0

        def point(step, total, metrics):
            nonlocal last, expected
            if (
                not last < step <= total
                or (expected and expected != total)
                or not metrics
            ):
                raise ValueError("采样步序无效")
            last, expected = step, total
            emit(phase, "point", step=step, total=total, metrics=metrics)

        raw = evaluate(v.model_copy(deep=True), split, point)
        metrics, evidence = (
            (raw.metrics, raw.evidence) if isinstance(raw, Measurement) else (raw, None)
        )
        value(metrics, contract)
        emit(phase, "result", metrics=metrics, evidence=evidence)
        results.append(events[-1].model_copy(update={"variant": v}))
        return events[-1].metrics

    try:
        dev, held = splits
        ref = measure(baseline, "baseline", dev, "在开发分区建立统一对照")
        remaining = {v.key: v for v in candidates}
        missed = set()
        trials = []
        for n in range(min(len(candidates), contract.max_trials)):
            changes = []
            if contract.design:
                chosen, reason = contract.design.choice(trials)
                key = chosen.key
            elif select:
                feedback = inspect(events)
                # Never give the selector a holdout inventory.
                feedback["contract"].pop("manifest", None)
                key, reason, *changes = select(
                    feedback, [v.model_dump() for v in remaining.values()]
                )
            else:
                chosen = max(
                    remaining.values(),
                    key=lambda v: (len(missed.intersection(v.addresses)), v.priority),
                )
                key = chosen.key
                reason = (
                    "上轮未满足 " + "、".join(sorted(missed))[:220] + "，"
                    if missed
                    else ""
                ) + "按预登记优先级验证"
                if chosen.reject_if:
                    reason += "。反证条件为 " + chosen.reject_if
            if key not in remaining:
                raise ValueError("选择了未授权或已执行的方案")
            frozen = remaining.pop(key)
            if changes:
                overrides = changes[0]
                if (
                    len(changes) != 1
                    or type(overrides) != dict
                    or overrides.keys() - frozen.bounds.keys()
                ):
                    raise ValueError("不能改动未授权的参数")
                frozen = Variant.model_validate(
                    dict(frozen.model_dump(), config={**frozen.config, **overrides})
                )
            observed = measure(frozen, "trial", dev, reason)
            diff = compare(
                ref, observed, contract, results[0].evidence, results[-1].evidence
            )
            if contract.design:
                trials.append(dict(variant=frozen.model_dump(), comparison=diff))
                if contract.design.passes(diff, frozen.key):
                    break
                continue
            missed = {x["metric"] for x in diff["violations"]}
            if diff["delta"] < -contract.tolerance:
                missed.add(contract.metric)
            if contract.cost and not diff["cheaper"]:
                missed.add(contract.cost)
            if diff["comparable"] and (
                not contract.cost or diff["cheaper"] or diff["better"]
            ):
                break
        inspect(events)
        if development_stop(contract, trials):
            emit("finish", "end")
            return inspect(events)
        approved = winner(contract, results)
        if before_verify:
            before_verify(approved)
        measure(
            baseline, "verify_base", held, "锁定开发阶段结果后，在独立分区重新测量基线"
        )
        if approved is not None:
            measure(
                approved, "verify_trial", held, "复验后停止，禁止使用留出结果继续选型"
            )
        emit("finish", "end")
    except Exception as exc:
        emit(
            "error", "end", note="运行中断 · " + type(exc).__name__ + "，未生成验收结论"
        )
        raise
    return inspect(events)


def run_experiment(
    contract,
    baseline,
    candidates,
    evaluate,
    directory,
    *,
    splits,
    select=None,
    allow_local_mac=False,
):
    """Write a live JSONL trace. Defaults to Linux-only unless allow_local_mac is explicitly enabled."""
    if sys.platform != "linux":
        if not (allow_local_mac and sys.platform == "darwin"):
            raise RuntimeError(
                "请在独立 Linux 实验环境运行，或在运行策略中显式开启 Mac 本地轻量执行开关。"
            )
    path = Path(directory)
    path.mkdir(exist_ok=True, parents=True)
    with (path / (uuid.uuid4().hex + ".jsonl")).open("x", encoding="utf-8") as f:

        def send(line):
            f.write(line)
            f.flush()

        return drive(
            contract, baseline, candidates, evaluate, send, splits=splits, select=select
        )


def report(trace, packet=None):
    """Plain Markdown summary. Keep metrics and the data split beside each verdict."""
    import html

    def safe(value):
        return (
            html.escape(str(value).replace("\n", " ").replace("\r", " "))
            .replace("[", "\\[")
            .replace("]", "\\]")
        )

    c = trace["contract"]
    out = [
        "# VisionLab · 模拟示例" if c.get("simulated") else "# VisionLab · 实验报告",
        "",
        f"项目 {safe(c['project'])} · v{c['revision']} · {trace['run']}",
        f"主指标 {safe(c['metric'])} · {c['direction']} · 允许退步 {c['tolerance']}",
        "执行入口 SHA-256 · " + (c["adapter_sha256"] or "未记录"),
        "研究计划指纹 · " + (c["plan_hash"] or "无模型计划"),
        "运行环境指纹 · " + (c.get("environment_sha256") or "未记录"),
        "",
    ]
    if c.get("simulated"):
        return "\n".join(out + ["模拟示例，不能作为研究成果或独立复验证据。"])
    if c.get("human_override") or trace.get("human_override"):
        out.append("本版本有人工覆写，不能认定通过独立复验。")
    if c.get("manifest"):
        out.append("已检查登记的分区 ID 与评测回执。训练访问由适配器负责。")
    for r in trace["rounds"]:
        if r.get("evidence", {}).get("regression_recomputed"):
            out.append(f"{r['phase']} · 已按 {r['evidence']['samples']} 条回执估计与目标复算 RMSE，未核对外部真值。")
        if r.get("evidence", {}).get("accuracy_recomputed"):
            out.append(
                f"{r['phase']} · 已按 {r['evidence']['samples']} 条预测和标签复算准确率，数据来源仍须核实。"
            )
        for g in (r.get("comparison") or {}).get("violations", []):
            out.append(
                f"{r['phase']} · {safe(g['metric'])} ({safe(g['seed'])}) 未达标 · {g['actual']:.6g}"
            )
    if c["reference"] is not None:
        out.append(f"公开参考 {c['reference']} · {safe(c['reference_source'])}")
    if c["cost"]:
        out.append(f"成本指标 {safe(c['cost'])} · 节省目标 {c['min_saving']:.2%}")
    if c.get("design"):
        plan = Design.model_validate(c["design"])
        out.extend(
            [
                "## 事前设计",
                safe(plan.space.data),
                safe(plan.space.split),
                f"开发上限 {c['max_trials']} 轮 · 总时限 {plan.minutes} 分钟",
            ]
        )
        if plan.wasm_runtime:
            out.append("WebAssembly 预测核 · 禁止导入 · 独立实例 · 宿主评分 · 运行指纹 " + plan.wasm_runtime)
        if plan.discovery:
            origin = plan.discovery
            out.append(f"假设来源 · {safe(origin.model)} · 资料 {origin.packet} · 开发反例 {origin.trace or '无'}")
            if origin.evidence_digest:
                out.append("研究 Skill 与补充依据指纹 · " + origin.evidence_digest)
            if origin.idea_id:
                out.append("开放假设记录 · " + origin.idea_id)
            for i, p in enumerate(origin.predictions, 1):
                out.append(f"- h{i} · {', '.join(p.evidence)} · {safe(p.rationale)} · 混杂控制 {safe(p.confound)}")
        for v in plan.variants()[1]:
            out.append(
                f"- {v.key} · {safe(v.hypothesis)}。反证条件为{safe(v.reject_if)}"
            )
        if trace.get("conclusion") and not trace.get("human_override"):
            out.append("停止依据 · " + safe(trace["conclusion"]))
    if trace["outcome"]:
        out.extend(["", trace["outcome"]["reproduction"], trace["outcome"]["summary"]])
    else:
        out.append(
            trace["error"]
            or (
                "开发阶段结束，未开启封存集"
                if trace["status"] == "开发结束"
                else "尚未完成复验"
            )
        )
    if packet is not None:
        from .grounding import verify_packet

        contract = verify_packet(packet, Contract.model_validate(c))
        if contract.plan_hash != c["plan_hash"]:
            raise ValueError("运行与计划指纹不一致")
        context, plan = packet["context"], packet["plan"]
        out.extend(["## 研究计划与依据", "问题 · " + safe(context["question"])])
        if context.get("criteria"):
            out.append("验收条件 · " + safe(context["criteria"]))
        if context.get("commit"):
            out.append(
                "来源 · " + safe(context["github"]) + " @ " + safe(context["commit"])
            )
        sources = {s["id"]: s for s in context["excerpts"]}
        cited = {}
        for key, label in (
            ("reproduce", "复现"),
            ("experiment", "实验"),
            ("verify", "复验"),
        ):
            stage = plan[key]
            out.extend(
                [
                    "### " + label,
                    safe(stage["action"]),
                    "预期 · " + safe(stage["expected"]),
                    "否决条件 · " + safe(stage["reject_if"]),
                    "引用 · " + safe("、".join(stage["evidence"])),
                ]
            )
            for ref in stage["evidence"]:
                cited[ref] = sources[ref]
        out.append("### 引用位置与待核实项")
        for ref, doc in cited.items():
            out.append(
                f"{safe(ref)} · {safe(doc['name'])} L{safe(doc['start'])}–{safe(doc['end'])}"
            )
        out.extend("待核实 · " + safe(gap) for gap in plan["gaps"])
    for i, r in enumerate(trace["rounds"], 1):
        out.extend(
            [
                "",
                f"## {i} · {safe(r['variant']['change'])} · {safe(r['split'])}",
                safe(r["variant"]["hypothesis"]),
                safe(r["note"]),
                "实际配置 · " + safe(r["variant"]["config"]),
                "测量结果 · " + safe(r["metrics"]),
            ]
        )
        if "prediction_met" in r:
            out.append("达到事前预测" if r["prediction_met"] else "未达到事前预测")
        if r.get("comparison"):
            comparison = r["comparison"]
            out.append(
                f"同分区按优化方向的变化 {comparison['delta']:+.6g}，约束"
                + ("通过" if comparison["safe"] else "超限")
            )
            if comparison["saving"] is not None:
                out.append(f"同分区成本节省 {comparison['saving']:.2%}")
    out.extend(
        [
            "",
            "结果依据实验入口的回执计算。分区标识有别不能单独证明样本独立，仍需核对原项目划分。",
        ]
    )
    return "\n\n".join(out)
