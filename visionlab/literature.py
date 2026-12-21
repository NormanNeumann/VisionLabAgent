"""Selected, user-supplied research excerpts. Never resolve links or load uploaded instructions."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .design import Text
from .grounding import SECRET
from .policy import Strict
from .store import ROOT, digest

ID = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Quote = Annotated[str, Field(min_length=6, max_length=160, pattern=r"\S")]


class Paper(Strict):
    revision: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=320, pattern=r"\S")
    reference: str = Field(min_length=1, max_length=320, pattern=r"\S")
    locator: Text
    excerpt: str = Field(min_length=6, max_length=2400, pattern=r"\S")

    @model_validator(mode="after")
    def clean(self):
        for value in (self.title, self.reference, self.locator, self.excerpt):
            if SECRET.search(value) or "\x00" in value:
                raise ValueError("请先脱敏，再保存论文摘录")
        if len(self.excerpt.strip()) < 6:
            raise ValueError("摘录过短")
        return self


class Citation(Strict):
    candidate: int = Field(ge=1, le=5)
    source: str = Field(pattern=r"^P[1-3]$")
    quote: Quote
    limit: Text


class Finding(Strict):
    field: Literal[
        "question",
        "rules",
        "data",
        "budget",
        "environment",
        "repo",
        "scope",
        "criteria",
    ]
    kind: Literal["missing", "conflict"]
    source: str = Field(pattern=r"^[SP][1-9]\d*$")
    quote: Quote
    question: Text
    impact: Text


class Critique(Strict):
    findings: list[Finding] = Field(max_length=5)


def check_quote(quote, text):
    if len(quote.strip()) < 6 or quote not in text:
        raise ValueError("原文引用不匹配")


def critique(raw, inputs):
    result = Critique.model_validate_json(raw)
    allowed = {s["id"]: s["text"] for s in inputs["excerpts"]}
    allowed.update({k: p["excerpt"] for k, p in inputs.get("papers", {}).items()})
    seen = set()
    for finding in result.findings:
        check_quote(finding.quote, allowed.get(finding.source, ""))
        if finding.question.strip() in seen:
            raise ValueError("重复问题")
        seen.add(finding.question.strip())
    return result.model_dump()


def validate_links(proposals, links, papers):
    expected = set()
    for i, p in enumerate(proposals, 1):
        refs = set(p.evidence) & papers.keys()
        if papers and not refs:
            raise ValueError("缺少论文证据")
        expected.update((i, ref) for ref in refs)
    for link in links:
        key = link.candidate, link.source
        if key not in expected:
            raise ValueError("论文引用不匹配")
        check_quote(link.quote, papers[link.source]["excerpt"])
        expected.remove(key)
    if expected:
        raise ValueError("缺少论文原文")


def skill(spec, protocol):
    root = ROOT / "skills" / "visionlab-research"
    stages = ["review" if spec.mode == "review" else "design"]
    if spec.paper_ids:
        stages.append("papers")
    if spec.trace:
        stages.append("pivot")
    core = (root / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2].strip()
    guidance = [
        (root / "references" / (stage + ".md")).read_text(encoding="utf-8").strip()
        for stage in stages
    ]
    if spec.mode == "review":
        protocol = (
            "你是独立复核人。逐句比对 question、criteria、rules、requirements、selected_fields 的要求与 excerpts/papers 的原话。"
            "注意：local_review 从未检查 excerpts/papers 原文；即使 local_review.conflicts 为空或 local_review.questions 已涉及某字段，只要原文与要求相悖就必须报告 kind=\"conflict\"。"
            "严禁将 local_review.questions 中的通用追问抄成 findings。"
            "按冲突或缺失对象选 field：数据来源与切分隔离用 data，处理器架构/硬件/系统/网络/依赖用 environment，指标公式/分组聚合权重/单位/方向用 rules，资源成本用 budget，访问权限用 scope，代码版本用 repo，研究问题用 question，其余验收说明用 criteria。"
            "若原文已满足要求且不缺必答前提，严禁吹毛求疵追问未提及的例外，直接返回 {\"findings\":[]}。"
            "若存在事实冲突（conflict）或必答前提缺失（missing），返回最多 5 项（quote 须从对应 S 或 P 连续逐字复制 6～160 字）：\n"
            '{"findings":[{"field":"data","kind":"conflict","source":"S1","quote":"原文连续片段","question":"需用户决定的具体事项","impact":"对实验结论或可执行性的具体影响"}]}'
        )
    else:
        # Illustrate the actual array cardinality without providing an answer.
        key = "ideas" if spec.mode == "ideas" else "experiments"
        skeleton = []
        for n in (1, 2):
            candidate = dict(
                mechanism=f"原因{n}",
                evidence=["S1"] + (["D1"] if spec.trace else []),
                rationale="具体依据",
                confound="固定条件",
            )
            if key == "ideas":
                candidate.update(
                    baseline="对照",
                    intervention="单一改动",
                    prediction="定量预期",
                    reject_if="反证",
                    requires="资源",
                )
            else:
                candidate.update(
                    parameter=f"参数{n}", value=0.0, gain=float(spec.gain)
                )
            skeleton.append(candidate)
        import json

        if key == "experiments":
            protocol += (
                "从 parameter_options 选择参数名，两项尽量覆盖不同参数（若仅有一个参数则取两个不同合法值）。"
                "每项 value 必须按机制方向直接从 parameter_options[parameter] 的 decrease_candidates（需减小时）或 increase_candidates（需增大时）中选取合法浮点数，"
                "严禁填写 forbidden_values（含 baseline_value 与任何已失败反例值）！gain 填不低于 minimum_gain 的浮点数。不要添加 targets 或其他可选字段。"
            )
        protocol += (
            "\n资料可用时按以下双对象结构完整输出，不得只写一项。所有占位符（含 parameter 与 value）必须替换为真实有效内容。\n"
            + json.dumps({key: skeleton}, ensure_ascii=False)
        )
        if spec.paper_ids:
            protocol += "同时附上 paper_links 并补充每项的 P 引用。"
        protocol += "\n首先判断是否缺少题目要求的实测证据。缺失时仅返回含有 pause 字符串的对象，写明需要收集的具体变量和定性恢复条件，不要编造任意样本量数字，严禁在缺证时编造假设。"
    system = "\n".join([core, *guidance, protocol])
    return system, dict(
        name="visionlab-research",
        version="0.4.11",
        stages=stages,
        sha256=digest(system),
    )
