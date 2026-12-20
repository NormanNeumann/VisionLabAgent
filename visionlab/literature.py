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
            "审查模式，最多 5 项，除 quote 外每段最多 160 字。"
            '只返回 {"findings":[{"field":"question|rules|data|budget|environment|repo|scope|criteria 中的一项",'
            '"kind":"missing 或 conflict","source":"S1","quote":"连续原文 6～160 字",'
            '"question":"需要用户决定的事项","impact":"决定对实验的影响"}]}。'
        )
    system = "\n".join([core, *guidance, protocol])
    return system, dict(
        name="visionlab-research",
        version="0.4.10",
        stages=stages,
        sha256=digest(system),
    )
