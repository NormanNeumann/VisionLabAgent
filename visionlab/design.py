"""A bounded experiment space. Only a literal declaration is read before approval."""

import ast
import hashlib
import math
import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .policy import Strict
from .store import ROOT

Name = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{0,47}$")]
Text = Annotated[str, Field(min_length=1, max_length=160, pattern=r"\S")]
Value = bool | float | Annotated[str, Field(min_length=1, max_length=64)]
EXAMPLE = "validation/wine.py"


class Factor(Strict):
    parameter: Name
    value: Value
    mechanism: Text
    targets: list[Name] = Field(default_factory=list, max_length=12)
    responds_to: Literal["regression", "shortfall", "general"] = "general"


class Baseline(Strict):
    data: Text
    split: Text
    baseline: Text
    metric: Name
    direction: Literal["min", "max"]
    unit: Text
    config: dict[Name, Value] = Field(min_length=1, max_length=24)
    guards: list[Name] = Field(default_factory=list, max_length=12)
    supports_seeds: bool = False
    device: Literal["cpu", "gpu"] = "cpu"


class Space(Baseline):
    factors: list[Factor] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def controlled(self):
        seen = set()
        for f in self.factors:
            if set(f.targets) - set(self.guards):
                raise ValueError("响应目标须为声明过的约束指标")
            old = self.config.get(f.parameter)
            if type(old) != type(f.value) or old == f.value:
                raise ValueError("每个候选必须替换基线中的一个同类型参数")
            pair = (f.parameter, f.value)
            if pair in seen:
                raise ValueError("重复的候选配置")
            seen.add(pair)
        return self


class Prediction(Strict):
    evidence: list[Name] = Field(min_length=1, max_length=8)
    rationale: Text
    confound: Text
    gain: float = Field(gt=0)


class Discovery(Strict):
    packet: str = Field(pattern="^[a-f0-9]{64}$")
    trace: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    idea_id: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    model: Text
    builtin: bool
    predictions: list[Prediction] = Field(min_length=2, max_length=5)


class Design(Strict):
    discovery: Discovery | None = None
    space: Space
    adapter_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    example: bool
    gain: float = Field(gt=0)
    trials: int = Field(ge=1, le=8)
    minutes: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def limits(self):
        if self.discovery:
            predictions = self.discovery.predictions
            if len(predictions) != len(self.space.factors) or any(
                p.gain < self.gain or (self.space.metric == "accuracy" and p.gain > 1)
                for p in predictions
            ):
                raise ValueError("每项假设都须有不低于研究门槛的有效预测")
        if self.trials > len(self.space.factors):
            raise ValueError("候选数少于申请的轮次")
        if self.space.metric == "accuracy" and self.gain > 1:
            raise ValueError("accuracy 使用 0～1 比例，请核对提升量")
        if self.space.device != "cpu":
            raise ValueError("本机轻量执行仅支持 CPU，缺少已授权的 GPU")
        return self

    def variants(self):
        from .pipeline import Variant

        s = self.space
        baseline = Variant(
            key="base",
            change=s.baseline,
            hypothesis="在相同分区复现原始配置",
            config=s.config,
        )
        variants = []
        verb = "提高" if s.direction == "max" else "降低"
        for i, f in enumerate(s.factors, 1):
            gain = self.threshold(f"h{i}")
            prediction = f"{s.metric} 至少{verb} {gain:g}（{s.unit}）"
            change = f"{f.parameter} 从 {s.config[f.parameter]} 改为 {f.value}"
            variants.append(
                Variant(
                    key=f"h{i}",
                    change=change,
                    priority=100 - i,
                    hypothesis=f"只将 {change}，若{f.mechanism}，则{prediction}",
                    reject_if=f"同分区相对基线未达到“{prediction}”或任一约束未通过",
                    addresses=[s.metric, *f.targets],
                    config={**s.config, f.parameter: f.value},
                )
            )
        return baseline, variants

    def threshold(self, key):
        if self.discovery:
            return self.discovery.predictions[int(key[1:]) - 1].gain
        return self.gain

    def passes(self, comparison, key=None):
        gain = self.threshold(key)
        delta = comparison["delta"]
        return comparison["safe"] and (
            delta >= gain or math.isclose(delta, gain, rel_tol=1e-12)
        )

    def ranking(self, trials):
        """Only completed development comparisons can influence selection."""
        done = {r["variant"]["key"] for r in trials}
        last = trials[-1]["comparison"] if trials else None
        trigger = None
        if last:
            if (
                self.passes(last, trials[-1]["variant"]["key"])
                or len(done) >= self.trials
            ):
                return []
            trigger = (
                "regression" if last["delta"] < 0 or not last["safe"] else "shortfall"
            )
        available = [
            (v, f)
            for v, f in zip(self.variants()[1], self.space.factors)
            if v.key not in done
        ]
        if trigger:
            missed = {g["metric"] for g in last["violations"]}
            available.sort(
                key=lambda pair: (
                    -len(missed.intersection(pair[1].targets)),
                    pair[1].responds_to != trigger,
                )
            )
        return [v for v, _ in available]

    def choice(self, trials):
        ranked = self.ranking(trials)
        if not ranked:
            raise ValueError("开发阶段已达到停止条件")
        reason = "按事前顺序建立首个单因素对照"
        if trials:
            last = trials[-1]
            diff = last["comparison"]
            condition = "出现退步" if diff["delta"] < 0 else "增益不足"
            if not diff["safe"]:
                condition = (
                    "约束越界 "
                    + "、".join(sorted({g["metric"] for g in diff["violations"]}))[:240]
                )
            reason = (
                f"{last['variant']['key']} 的 {self.space.metric} 按优化方向变化 "
                f"{diff['delta']:+.6g}，{condition}，转向 {ranked[0].key}"
            )
        return ranked[0], reason + "。剩余顺序 " + " → ".join(v.key for v in ranked)


class Draft(Strict):
    revision: int = Field(ge=1)
    source: str | None = Field(default=None, min_length=1, max_length=200000)
    gain: float = Field(gt=0)
    trials: int = Field(ge=1, le=8)
    minutes: int = Field(ge=1, le=60)
    fingerprint: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    reason: str = Field(default="", max_length=500)


def compile_design(spec, row, policy):
    raw = (ROOT / EXAMPLE).read_bytes() if spec.source is None else spec.source.encode()
    space = declaration(raw, "DESIGN", Space)
    check_space(space, raw, spec, row, policy)
    return Design(
        space=space,
        example=spec.source is None,
        adapter_sha256=hashlib.sha256(raw).hexdigest(),
        gain=spec.gain,
        trials=spec.trials,
        minutes=spec.minutes,
    )


def declaration(raw, name, schema):
    from .grounding import SECRET

    source = raw.decode()
    if SECRET.search(source):
        raise ValueError("请先移除疑似凭据")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise ValueError(f"脚本语法错误，无法读取 {name} 声明") from None
    declarations = [
        n.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    ]
    if len(declarations) != 1:
        raise ValueError(f"请在适配器中提供一份 {name} 字面量声明")
    try:
        return schema.model_validate(ast.literal_eval(declarations[0]))
    except (ValueError, TypeError) as exc:
        if name != "DESIGN":
            raise ValueError(f"{name} 须声明基线、指标和合法参数范围") from exc
        raise ValueError(
            "DESIGN 须声明基线、数据分区、主指标和至少两个有效单因素改动"
        ) from exc


def check_space(space, raw, spec, row, policy):
    from .preflight import inspect_source

    inspection = inspect_source(raw.decode())
    errors = inspection["issues"]
    if inspection["unresolved"]:
        errors.append("缺少顶层模块 " + "、".join(inspection["unresolved"]))
    if (
        spec.trials > policy["local_mac_max_trials"]
        or spec.minutes > policy["local_mac_max_minutes"]
    ):
        errors.append("申请的轮数或时限超出本机策略")
    for rule in row.get("rules", []):
        if rule["direction"] == "observe":
            continue
        name = rule["name"].strip()
        if rule.get("each") and not space.supports_seeds:
            errors.append(f"{name} 要求逐种子回执，适配器未声明支持")
        if name not in [space.metric, *space.guards] or name != rule["name"]:
            errors.append(f"适配器未声明验收指标 {name}")
        if name != space.metric:
            continue
        if name == "accuracy" and any(
            abs(rule[k]) > 1 for k in ("min", "max") if rule.get(k) is not None
        ):
            errors.append("accuracy 阈值超过比例范围")
        if rule["unit"].strip() and rule["unit"].strip() != space.unit:
            errors.append(f"{name} 单位冲突，适配器使用 {space.unit}")
        if (space.direction == "max" and rule["direction"] in ("low", "cap")) or (
            space.direction == "min" and rule["direction"] in ("high", "gain")
        ):
            errors.append(f"{name} 优化方向冲突")
    if errors:
        raise ValueError("。".join(errors))


def questions(row):
    """Ask about a decision only when its answer changes the proposed action."""
    if row.get("design"):
        return {}
    q = {}
    question = row.get("question", "")
    diagnostic = re.search(r"原因|为何|为什么|诊断|定位|why\b|diagnos", question, re.I)
    reproduction = re.search(r"复现|重现|replicat|reproduc", question, re.I)
    cost = re.search(
        r"延迟|资源|成本|耗时|加速|内存|latency|memory|cost", question, re.I
    )
    if not row.get("data", "").strip():
        q["data"] = (
            "哪些失败样本和正常样本可用于配对排查？"
            if diagnostic
            else "哪些样本可以开发，哪些独立来源必须留到最后复验？"
        )
    if reproduction and not row.get("repo", "").strip():
        q["repo"] = "要复现哪个版本的原始实现和评测协议？"
    active = [r for r in row.get("rules", []) if r["direction"] != "observe"]
    mixed = re.search(
        r"同时|兼顾|前提下|且保持|且不|又要|without|while", question, re.I
    )
    if mixed and len(active) < 2:
        q["rules"] = "优先改善哪个指标？其余指标允许退步多少，哪些必须满足绝对上下限？"
    elif not active:
        if not row.get("criteria", "").strip() or not diagnostic:
            q["rules"] = (
                "什么观察能排除一个可能的原因？"
                if diagnostic
                else "要保持哪项质量指标，成本至少降低多少？"
                if cost
                else "用什么指标和最小变化决定是否替换基线？"
            )
    if row.get("governance_mode") != "copilot":
        if not row.get("budget", "").strip():
            q["budget"] = "最多允许几轮开发实验、几分钟运行时间？"
        if cost and not row.get("environment", "").strip():
            q["environment"] = "在哪种硬件和批量下比较开销？"
    return q
