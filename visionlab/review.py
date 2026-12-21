"""One decision record for clarification, charter review and local execution."""

import ast
import re
from typing import Literal

from pydantic import Field

from .policy import Strict


class Requirements(Strict):
    metric: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{0,47}$")
    direction: Literal["min", "max"]
    unit: str = Field(min_length=1, max_length=64, pattern=r"\S")
    gain: float = Field(gt=0)
    device: Literal["cpu", "gpu"] = "cpu"
    trials: int = Field(ge=1, le=8)
    minutes: int = Field(ge=1, le=60)
    partition: Literal["ids", "sources", "batches"] = "ids"
    isolation: Literal["trusted", "sandbox"] = "trusted"


def evidence_questions(row, context):
    """Extract decisions from literal calls in the selected snippets, without imports."""
    if row.get("design"):
        return []
    needs_data = not row.get("data", "").strip()
    needs_environment = (
        not row.get("environment", "").strip()
        and row.get("governance_mode") != "copilot"
    )
    found = {}
    for s in context["excerpts"]:
        if not s["name"].endswith(".py"):
            continue
        lines = s["text"].splitlines()
        for i, line in enumerate(lines):
            match = re.match(
                r"^\s*(?:[\w.]+\s*=\s*)?(?:[\w.]+\.)?(TimeSeriesSplit|GroupKFold|GroupShuffleSplit|StratifiedGroupKFold|InformationRetrievalEvaluator|cuda)\s*\(",
                line,
            )
            if not match:
                continue
            # Fragments need not form complete Python files.
            for end in range(i + 1, len(lines) + 1):
                try:
                    call = ast.parse("\n".join(lines[i:end]).strip()).body[0].value
                except (
                    SyntaxError,
                    AttributeError,
                    IndexError,
                    ValueError,
                    RecursionError,
                ):
                    continue
                if not isinstance(call, ast.Call):
                    continue
                kind = match[1]
                if kind == "cuda" and needs_environment:
                    field = "environment"
                    question = "片段出现 CUDA 调用。当前路径是否必须使用 GPU，能否提供 CPU 对照？"
                    impact = "确认本机执行器能否运行。"
                elif not needs_data:
                    break
                elif kind == "TimeSeriesSplit":
                    field = "data"
                    gap = next(
                        (
                            k.value.value
                            for k in call.keywords
                            if k.arg == "gap"
                            and isinstance(k.value, ast.Constant)
                            and type(k.value.value) == int
                        ),
                        None,
                    )
                    prefix = f"代码设定 gap={gap}。" if gap is not None else ""
                    question = (
                        prefix + "训练与验证的时间间隔能覆盖预测跨度及标签可见时点吗？"
                    )
                    impact = "决定时间切分和应排除的相邻样本。"
                elif kind == "InformationRetrievalEvaluator":
                    field = "data"
                    question = "如何按查询或近重复组切分，哪版相关性标注作为真值？"
                    impact = "决定独立查询集和检索指标的分母。"
                elif "Group" in kind:
                    field = "data"
                    question = (
                        "用什么实体或批次定义同组样本，能否登记跨分区唯一的来源标识？"
                    )
                    impact = "决定按来源还是批次查重。"
                else:
                    break
                found.setdefault(
                    kind,
                    dict(field=field, source=s["id"], question=question, impact=impact),
                )
                break
    return list(found.values())


def assess(row, *, space=None, spec=None, policy=None, context=None):
    """Missing information guides the next decision. Only explicit conflicts block."""
    req = (
        Requirements.model_validate(row["requirements"]).model_dump()
        if row.get("requirements")
        else None
    )
    signed = row.get("design")
    rules = [r for r in row.get("rules", []) if r["direction"] != "observe"]
    questions = {}
    conflicts = []

    def block(field, code, detail):
        conflicts.append(dict(field=field, code=code, detail=detail))

    if not signed:
        text = row.get("question", "") + " " + row.get("criteria", "")
        diagnostic = re.search(r"原因|为何|为什么|诊断|定位|why\b|diagnos", text, re.I)
        reproduction = re.search(r"复现|重现|replicat|reproduc", text, re.I)
        cost = re.search(
            r"延迟|资源|成本|耗时|加速|内存|latency|memory|cost", text, re.I
        )
        mixed = re.search(
            r"同时|兼顾|前提下|且保持|且不|又要|without|while|subject to", text, re.I
        )
        if not row.get("data", "").strip() and space is None:
            questions["data"] = (
                "哪些失败样本和正常样本可用于配对排查？"
                if diagnostic
                else "哪些样本可以开发，哪些独立来源必须留到最后复验？"
            )
        if (
            reproduction
            and not row.get("repo", "").strip()
            and not (context or {}).get("commit")
        ):
            questions["repo"] = "要复现哪个版本的原始实现和评测协议？"
        metrics = {r["name"].strip() for r in rules}
        if req:
            metrics.add(req["metric"])
        if mixed and len(metrics) < 2:
            questions["rules"] = (
                "已指定主指标。其他指标允许退步多少，哪些必须满足绝对上下限？"
                if req
                else "优先改善哪个指标？其余指标允许退步多少，哪些必须满足绝对上下限？"
            )
        elif not metrics and (not row.get("criteria", "").strip() or not diagnostic):
            questions["rules"] = (
                "什么观察能排除一个可能的原因？"
                if diagnostic
                else "要保持哪项质量指标，成本至少降低多少？"
                if cost
                else "用什么指标和最小变化决定是否替换基线？"
            )
        if not req and row.get("governance_mode") != "copilot":
            if not row.get("budget", "").strip():
                questions["budget"] = "最多允许几轮开发实验、几分钟运行时间？"
            if cost and not row.get("environment", "").strip():
                questions["environment"] = "在哪种硬件和批量下比较开销？"

    runtime = getattr(spec, "wasm_runtime", None)
    isolated = runtime or getattr(spec, "backend", None) == "wasm"
    if runtime:
        from .wasm import runtime_id

        if runtime != runtime_id():
            block("isolation", "runtime_changed", "沙箱运行环境已变化，请重新审批。")
    if isolated and req and req["partition"] != "ids":
        block("partition", "manifest", "Digits 沙箱仅提供样本 ID。")
    if req:
        if req["isolation"] == "sandbox" and (
            req["metric"] != "rmse"
            or req["unit"].strip() != "灰度级"
            or req["direction"] != "min"
            or req["partition"] != "ids"
            or (spec is not None and not isolated)
        ):
            block(
                "isolation",
                "sandbox_unavailable",
                "当前本机执行器无法隔离此设计。仅支持 Digits WebAssembly 预测核、rmse 降低、灰度级和样本 ID。",
            )
        if req["device"] != "cpu":
            block(
                "device",
                "device_unavailable",
                "任务书要求 GPU，本机轻量设计仅支持 CPU。",
            )
        if req["metric"] == "accuracy" and req["gain"] > 1:
            block("gain", "invalid_ratio", "accuracy 的最小改善量超出比例范围。")
        if policy:
            for name, label in (("trials", "轮数"), ("minutes", "时限")):
                cap = policy["local_mac_max_" + name]
                if req[name] > cap:
                    block(
                        name, "policy_" + name, f"申请的{label}超出本机策略上限 {cap}。"
                    )
        if spec:
            if spec.gain < req["gain"]:
                block("gain", "gain_floor", "改善量不能低于任务书的最小增益。")
            if spec.trials > req["trials"] or spec.minutes > req["minutes"]:
                block("budget", "charter_budget", "申请超出任务书的轮数或时限。")
        if space and (
            space.metric != req["metric"]
            or space.direction != req["direction"]
            or space.unit.strip() != req["unit"].strip()
        ):
            block(
                "metric", "adapter_mismatch", "适配器主指标、方向或单位与任务书不符。"
            )
    if space and space.device != "cpu":
        block("device", "adapter_device", "本机轻量执行仅支持 CPU，缺少已授权的 GPU")
    if (
        spec
        and policy
        and (
            spec.trials > policy["local_mac_max_trials"]
            or spec.minutes > policy["local_mac_max_minutes"]
        )
    ):
        block("budget", "policy_budget", "申请的轮数或时限超出本机策略")

    objective = space.model_dump() if space else req
    for rule in rules:
        name = rule["name"].strip()
        if space:
            if rule.get("each") and not space.supports_seeds:
                block("rules", "seeds", f"{name} 要求逐种子回执，适配器未声明支持")
            if name not in [space.metric, *space.guards] or name != rule["name"]:
                block("rules", "unsupported", f"适配器未声明验收指标 {name}")
        if name == "accuracy" and any(
            abs(rule[k]) > 1 for k in ("min", "max") if rule.get(k) is not None
        ):
            block("rules", "ratio", "accuracy 阈值超过比例范围")
        if not objective or name != objective["metric"]:
            continue
        if (
            rule.get("unit", "").strip()
            and rule["unit"].strip() != objective["unit"].strip()
        ):
            block("rules", "unit", f"{name} 单位冲突，目标单位为 {objective['unit']}")
        if (
            objective["direction"] == "max" and rule["direction"] in ("low", "cap")
        ) or (
            objective["direction"] == "min" and rule["direction"] in ("high", "gain")
        ):
            block("rules", "direction", f"{name} 优化方向冲突")
    evidence = evidence_questions(row, context) if context else []
    for field in {e["field"] for e in evidence}:
        questions[field] = " ".join(
            f"[{e['source']}] {e['question']}" for e in evidence if e["field"] == field
        )
    return dict(
        evidence=evidence,
        questions=questions,
        conflicts=conflicts,
        status="blocked" if conflicts else "clarify" if questions else "ready",
    )


def enforce(row, **kwargs):
    result = assess(row, **kwargs)
    if result["conflicts"]:
        raise ValueError("。".join(x["detail"] for x in result["conflicts"]))
    return result


def validate_manifest(req, manifest):
    if req:
        field = req["partition"]
        if not manifest or not all(
            manifest[k].get(field) for k in ("train", "dev", "held")
        ):
            raise ValueError(f"任务书要求按 {field} 隔离，分区清单缺少对应标识")
