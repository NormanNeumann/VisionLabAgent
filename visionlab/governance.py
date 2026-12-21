"""Version-bound proposals and execution gates for the single-user workbench."""

import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError
from sqlalchemy import select

from . import probes, design, review as charter_review
from .policy import Strict
from .store import digest
from .research import (
    Study,
    get_execution_policy,
    amendments,
    audit,
    find,
    items,
    local_runs,
    cloud_runs,
    loops,
    revisions,
    study_artifacts,
    training_requests,
)


class Proposal(Strict):
    revision: int = Field(ge=1)
    evidence_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1, max_length=1000)
    changes: dict = Field(min_length=1, max_length=16)


class ReviewRequest(Strict):
    revision: int = Field(ge=1)
    requirements: charter_review.Requirements | None


class HypothesisSubmission(Strict):
    revision: int = Field(ge=1)
    evidence_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


class Decision(Strict):
    revision: int = Field(ge=1)
    action: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=500)


class BoundDecision(Decision):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


def budget_review(proposal):
    """Derive the gate even for amendments pending before this version."""
    diff = proposal["diff"]
    limit = diff.get("token_budget_k")
    if (
        not diff.get("design", {}).get("after")
        and "budget" not in diff
        and "requirements" not in diff
        and not (
            limit
            and limit["before"] is not None
            and (limit["after"] is None or limit["after"] > limit["before"])
        )
    ):
        return None
    fingerprint = digest(
        [proposal["id"], proposal["snapshot"], proposal["evidence_hash"], diff]
    )
    saved = proposal.get("budget_review", {})
    if saved.get("fingerprint") == fingerprint:
        return saved
    return dict(state="pending", fingerprint=fingerprint)


def lock_record(db, item, revision):
    if db.dialect.name == "sqlite":
        db.execute(
            items.update().where(items.c.id == item).values(revision=items.c.revision)
        )
    row = db.scalar(select(items.c.payload).where(items.c.id == item).with_for_update())
    if not row or row.get("lifecycle"):
        raise HTTPException(404, "记录不可用")
    if row["revision"] != revision:
        raise HTTPException(409, "任务书版本已变化，请重新打开")
    return row


def pending(db, item, revision):
    return db.scalar(
        select(amendments.c.id).where(
            amendments.c.item == item,
            amendments.c.revision == revision,
            amendments.c.state == "pending",
        )
    )


def check_idle(db, item):
    if db.scalar(select(cloud_runs.c.id).where(cloud_runs.c.active == item)):
        raise HTTPException(409, "请先核对或等待云作业结束。")
    if db.scalar(select(local_runs.c.id).where(local_runs.c.active == item)):
        raise HTTPException(409, "已有本地实验，结束后再修订任务书。")


def require_execution(db, item, revision, *, local=False):
    row = find(db, item)
    if row["revision"] != revision or row["kind"] != "study":
        raise HTTPException(409, "请打开当前研究版本")
    if row.get("governance_mode") == "copilot":
        raise HTTPException(403, "辅助模式仅提供建议，不提交实验。")
    isolated = bool((row.get("design") or {}).get("wasm_runtime"))
    if isolated and not local:
        raise HTTPException(409, "已签发的 WebAssembly 设计仅允许本机沙箱执行。")
    if (row.get("requirements") or {}).get("isolation") == "sandbox" and not isolated:
        raise HTTPException(409, "当前执行器未提供所需强隔离，不能启动作业。")
    if row.get("requirements") and not local:
        raise HTTPException(409, "当前执行条件只适用于已签发的本机设计，其他执行器无法核验。")
    if pending(db, item, revision):
        raise HTTPException(409, "任务书待审批，已暂停新动作。")
    return row


def record(
    db, item, revision, action, target, result, *, actor="local_user", **details
):
    key = uuid.uuid4().hex
    db.execute(
        audit.insert().values(
            id=key,
            item=item,
            payload=dict(
                id=key,
                revision=revision,
                actor=actor,
                action=action,
                target=target,
                result=result,
                at=time.time_ns() // 1_000_000,
                **details,
            ),
        )
    )


def expire_training(db, item, revision):
    """Called under the charter lock when an outstanding upload consent goes stale."""
    key = digest([item, revision])
    request = db.scalar(
        select(training_requests.c.payload).where(training_requests.c.id == key)
    )
    if request:
        db.execute(training_requests.delete().where(training_requests.c.id == key))
        record(
            db,
            item,
            revision,
            "training",
            request["id"],
            "expired",
            actor="worker",
            fingerprint=request["fingerprint"],
            reason="任务书已更新",
        )


def review(row):
    return design.questions(row)


def amended(row, changes):
    allowed = set(Study.model_fields) - {"id", "revision"}
    if changes.keys() - allowed:
        raise HTTPException(422, "修订只接受任务书字段")
    before = Study.model_validate(
        {k: row[k] for k in Study.model_fields if k in row}
    ).model_dump()
    try:
        after = Study.model_validate({**before, **changes})
    except ValidationError:
        raise HTTPException(422, "修订内容不符合任务书字段或指标约束") from None
    if not after.question.strip() or any(
        r.base is not None or r.value is not None for r in after.rules
    ):
        raise HTTPException(422, "研究问题不能为空，实测数据不能写入任务书")
    new = after.model_dump()
    diff = {
        k: dict(before=before[k], after=new[k]) for k in changes if before[k] != new[k]
    }
    if (
        before["design"]
        and "design" not in changes
        and diff.keys() - {"name", "token_budget_k"}
    ):
        # Material revisions invalidate the old executable design, including probe edits.
        new["design"] = None
        diff["design"] = dict(before=before["design"], after=None)
    if not diff:
        raise HTTPException(422, "没有可提交的更改")
    return new, diff


def design_changes(row, plan):
    changes = {"design": plan.model_dump()}
    for key, value in (
        ("data", plan.space.data + " · " + plan.space.split),
        ("environment", "本机 CPU"),
    ):
        if not row.get(key, "").strip():
            changes[key] = value
    return changes


def create_proposal(db, item, row, spec, source, proof, actor="local_user"):
    new, diff = amended(row, spec.changes)
    key = uuid.uuid4().hex
    proposal = dict(
        id=key,
        revision=spec.revision,
        state="pending",
        created=time.time_ns() // 1_000_000,
        diff=diff,
        reason=spec.reason,
        evidence_id=spec.evidence_id,
        source=source,
        snapshot=digest(row),
        evidence_hash=digest(proof),
        questions=review(new),
        assessment=charter_review.assess(new),
    )
    if source == "hypothesis" and proof.get("skill"):
        # Keep selected evidence readable after the original study version closes.
        citations = {}
        for i, ref in enumerate(proof.get("paper_ids", []), 1):
            paper = db.scalar(
                select(study_artifacts.c.payload).where(
                    study_artifacts.c.id == ref,
                    study_artifacts.c.item == item,
                    study_artifacts.c.kind == "paper",
                    study_artifacts.c.revision == spec.revision,
                )
            )
            if not paper:
                raise HTTPException(409, "修订引用的论文摘录已不可用")
            citations[f"P{i}"] = {
                k: paper[k] for k in ("id", "title", "reference", "locator")
            }
        proposal["review_basis"] = dict(
            skill=proof["skill"],
            packet=proof["packet"],
            papers=citations,
            links=proof.get("paper_links", []),
            findings=proof.get("findings", []),
        )
    if gate := budget_review(proposal):
        proposal["budget_review"] = gate
    if source == "probe":
        proposal["finding"] = proof["probe"]
        proposal["trace_id"] = proof["trace_id"]
        proposal["adapter_sha256"] = proof["adapter_sha256"]
    db.execute(
        amendments.insert().values(
            id=key,
            item=item,
            revision=spec.revision,
            state="pending",
            payload=proposal,
        )
    )
    record(
        db,
        item,
        spec.revision,
        "propose",
        key,
        "pending",
        evidence_id=spec.evidence_id,
        actor=actor,
    )
    return proposal


def propose_finding(db, item, row, job):
    finding = job["probe"]
    changes = probes.suggestion(row, finding)
    record(
        db,
        item,
        row["revision"],
        "probe",
        job["id"],
        "blocked",
        actor="worker",
        reason=finding["message"],
        finding=finding,
        trace_id=job["trace_id"],
        adapter_sha256=job["adapter_sha256"],
    )
    if not changes:
        return
    spec = Proposal(
        revision=row["revision"],
        evidence_id=job["id"],
        reason=finding["message"],
        changes=changes,
    )
    create_proposal(db, item, row, spec, "probe", job, actor="worker")


def router(engine):
    api = APIRouter(prefix="/items/{item}/amendments")

    def editable(db, item, revision):
        row = lock_record(db, item, revision)
        if row["kind"] != "study":
            raise HTTPException(422, "仅研究任务书可修订")
        check_idle(db, item)
        return row

    @api.get("")
    def history(item: str):
        with engine.connect() as db:
            row = find(db, item)
            if row["kind"] != "study":
                raise HTTPException(422, "请选择研究项目")
            proposals = list(
                db.scalars(
                    select(amendments.c.payload).where(amendments.c.item == item)
                )
            )
            for p in proposals:
                if p["state"] == "pending" and (gate := budget_review(p)):
                    p["budget_review"] = gate
            events = list(
                db.scalars(select(audit.c.payload).where(audit.c.item == item))
            )
            assessment = charter_review.assess(row, policy=get_execution_policy(engine))
            return dict(
                revision=row["revision"],
                assessment=assessment,
                evidence_id=digest(row),
                questions=review(row),
                proposals=sorted(proposals, key=lambda p: -p["created"]),
                audit=sorted(events, key=lambda p: -p["at"]),
            )

    @api.post("/review")
    def review_requirements(item: str, spec: ReviewRequest):
        with engine.connect() as db:
            row = find(db, item)
            if row["kind"] != "study" or row["revision"] != spec.revision:
                raise HTTPException(409, "请重新打开当前研究版本")
        changes = {"requirements": spec.model_dump()["requirements"]}
        new, diff = amended(row, changes)
        return dict(
            assessment=charter_review.assess(new, policy=get_execution_policy(engine)),
            diff=diff,
            evidence_id=digest(row),
        )

    @api.post("/hypotheses", status_code=201)
    def submit_hypotheses(item: str, spec: HypothesisSubmission):
        policy = get_execution_policy(engine)
        with engine.begin() as db:
            row = editable(db, item, spec.revision)
            proof = db.scalar(
                select(study_artifacts.c.payload).where(
                    study_artifacts.c.item == item,
                    study_artifacts.c.revision == spec.revision,
                    study_artifacts.c.kind == "hypothesis",
                    study_artifacts.c.id == spec.evidence_id,
                )
            )
            if (
                not proof
                or not proof.get("design")
                or proof["snapshot"] != digest(row)
                or pending(db, item, spec.revision)
            ):
                raise HTTPException(409, "需要本版本可执行的设计，且不能有待审提案")
            plan = design.Design.model_validate(proof["design"])
            if (
                plan.trials > policy["local_mac_max_trials"]
                or plan.minutes > policy["local_mac_max_minutes"]
            ):
                raise HTTPException(409, "当前本机策略已不允许此设计")
            try:
                charter_review.enforce(row, space=plan.space, spec=plan, policy=policy)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
            request = Proposal(**spec.model_dump(), changes=design_changes(row, plan))
            return create_proposal(db, item, row, request, "hypothesis", proof)

    @api.post("/design")
    def draft_design(item: str, spec: design.Draft):
        with engine.connect() as db:
            row = find(db, item)
            if row["kind"] != "study" or row["revision"] != spec.revision:
                raise HTTPException(409, "请重新打开当前研究版本")
        try:
            plan = design.compile_design(spec, row, get_execution_policy(engine))
        except ValidationError as exc:
            raise HTTPException(
                422, exc.errors(include_input=False)[0]["msg"]
            ) from None
        except (ValueError, TypeError, RecursionError, OverflowError) as exc:
            raise HTTPException(422, str(exc)[:300]) from None
        changes = design_changes(row, plan)
        _, diff = amended(row, changes)
        signature = digest([row, diff])
        if not spec.fingerprint:
            return dict(fingerprint=signature, diff=diff)
        if spec.fingerprint != signature:
            raise HTTPException(409, "设计或任务书已变化，请重新预览")
        if not spec.reason.strip():
            raise HTTPException(422, "请说明实验设计依据")
        with engine.begin() as db:
            current = editable(db, item, spec.revision)
            if pending(db, item, spec.revision) or digest(current) != digest(row):
                raise HTTPException(409, "任务书已变化或已有待审提案")
            request = Proposal(
                revision=spec.revision,
                evidence_id=digest(row),
                changes=changes,
                reason=spec.reason.strip(),
            )
            return create_proposal(db, item, row, request, "charter", row)

    @api.post("", status_code=201)
    def propose(item: str, spec: Proposal):
        if spec.changes.get("design") is not None:
            raise HTTPException(422, "请从实验设计预览提交变更")
        with engine.begin() as db:
            row = editable(db, item, spec.revision)
            if pending(db, item, spec.revision):
                raise HTTPException(409, "请先处理现有提案")
            if not spec.reason.strip():
                raise HTTPException(422, "请填写修订依据")
            source = "charter"
            if spec.evidence_id != digest(row):
                proof = db.execute(
                    select(study_artifacts.c.kind, study_artifacts.c.payload).where(
                        study_artifacts.c.id == spec.evidence_id,
                        study_artifacts.c.item == item,
                        study_artifacts.c.revision == spec.revision,
                    )
                ).first()
                if not proof or (
                    proof.kind == "trace"
                    and proof.payload.get("origin") not in ("本机运行", "用户导入")
                ):
                    raise HTTPException(409, "证据与该版本不符或来源不可用")
                source = proof.kind
            return create_proposal(
                db,
                item,
                row,
                spec,
                source,
                row if source == "charter" else proof.payload,
            )

    @api.post("/{key}/budget-decision")
    def decide_budget(item: str, key: str, spec: BoundDecision):
        return process(item, key, spec, budget=True)

    @api.post("/{key}/decision")
    def decide(item: str, key: str, spec: Decision):
        return process(item, key, spec, budget=False)

    def process(item, key, spec, *, budget):
        policy = get_execution_policy(engine)
        with engine.begin() as db:
            row = editable(db, item, spec.revision)
            if not spec.reason.strip():
                raise HTTPException(422, "请填写审批理由")
            query = (
                amendments.c.item == item,
                amendments.c.revision == spec.revision,
                amendments.c.id == key,
                amendments.c.state == "pending",
            )
            p = db.scalar(select(amendments.c.payload).where(*query).with_for_update())
            if not p or p["snapshot"] != digest(row):
                raise HTTPException(409, "提案已处理或任务书已变化")
            now = time.time_ns() // 1_000_000
            gate = budget_review(p)
            if budget:
                if (
                    not gate
                    or gate["state"] != "pending"
                    or gate["fingerprint"] != spec.fingerprint
                ):
                    raise HTTPException(409, "预算申请已失效，请重新审阅")
                result = "approved" if spec.action == "approve" else "rejected"
                p["budget_review"] = dict(
                    gate,
                    state=result,
                    decided=now,
                    reviewer="local_user",
                    reason=spec.reason,
                )
                record(
                    db,
                    item,
                    spec.revision,
                    "budget",
                    key,
                    result,
                    reason=spec.reason,
                    fingerprint=spec.fingerprint,
                    changes={
                        k: p["diff"][k]
                        for k in ("budget", "token_budget_k", "design", "requirements")
                        if k in p["diff"]
                    },
                )
                if result == "approved":
                    db.execute(amendments.update().where(*query).values(payload=p))
                    return dict(current=row, proposal=p)
            if spec.action == "approve":
                if gate and gate["state"] != "approved":
                    raise HTTPException(409, "请先单独审批预算变更，原预算仍然生效。")
                if db.scalar(select(loops.c.id).where(loops.c.active == item)):
                    raise HTTPException(409, "请先取消原版本的云端委托")
                if p["source"] != "charter":
                    table = local_runs if p["source"] == "probe" else study_artifacts
                    proof = db.scalar(
                        select(table.c.payload).where(
                            table.c.id == p["evidence_id"],
                            table.c.item == item,
                            table.c.revision == spec.revision,
                        )
                    )
                    if digest(proof) != p["evidence_hash"]:
                        raise HTTPException(409, "证据已更新，请重新审阅")
                new, _ = amended(row, {k: v["after"] for k, v in p["diff"].items()})
                if p["diff"].get("design",{}).get("after"):
                    plan = design.Design.model_validate(new["design"])
                    try:
                        charter_review.enforce(new, space=plan.space, spec=plan, policy=policy)
                    except ValueError as exc:
                        raise HTTPException(409,str(exc)) from None
                row = dict(new, kind="study", revision=spec.revision + 1, updated=now)
                db.execute(
                    revisions.insert().values(
                        id=digest([item, row["revision"]]), item=item, payload=row
                    )
                )
                state = "approved"
            else:
                row["human_override"] = True
                state = "rejected"
            expire_training(db, item, spec.revision)
            updated = db.execute(
                items.update()
                .where(items.c.id == item, items.c.revision == spec.revision)
                .values(payload=row, revision=row["revision"])
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "研究已更新")
            p.update(
                state=state,
                decided=now,
                reviewer="local_user",
                decision_reason=spec.reason,
            )
            db.execute(amendments.update().where(*query).values(state=state, payload=p))
            record(
                db,
                item,
                spec.revision,
                spec.action,
                key,
                "human_override" if state == "rejected" else "approved",
                reason=spec.reason,
                issued_revision=row["revision"],
            )
            return dict(current=row, proposal=p)

    return api
