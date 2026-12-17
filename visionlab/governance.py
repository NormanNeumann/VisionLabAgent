"""Version-bound proposals and execution gates for the single-user workbench."""

import time
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError
from sqlalchemy import select

from .policy import Strict
from .store import digest
from .research import (
    Study,
    amendments,
    audit,
    find,
    items,
    local_runs,
    loops,
    revisions,
    study_artifacts,
)


class Proposal(Strict):
    revision: int = Field(ge=1)
    evidence_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1, max_length=1000)
    changes: dict = Field(min_length=1, max_length=16)


class Decision(Strict):
    revision: int = Field(ge=1)
    action: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=500)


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
    if db.scalar(select(local_runs.c.id).where(local_runs.c.active == item)):
        raise HTTPException(409, "已有本地实验，结束后再修订任务书。")


def require_execution(db, item, revision):
    row = find(db, item)
    if row["revision"] != revision or row["kind"] != "study":
        raise HTTPException(409, "请打开当前研究版本")
    if row.get("governance_mode") == "copilot":
        raise HTTPException(403, "辅助模式仅提供建议，不提交实验。")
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


def review(row):
    questions = {}
    if not any(r["direction"] != "observe" for r in row.get("rules", [])):
        questions["rules"] = "哪项指标决定能否替换基线？请给出方向、单位和阈值。"
    if not row.get("data", "").strip():
        questions["data"] = "训练、开发和封存样本如何按来源隔离？"
    if not row.get("budget", "").strip():
        questions["budget"] = "本次最多允许几轮、多少运行时间？"
    if not row.get("environment", "").strip():
        questions["environment"] = "在哪个环境运行并比较成本？"
    return questions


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
    if not diff:
        raise HTTPException(422, "没有可提交的更改")
    return new, diff


def router(engine, active_jobs):
    api = APIRouter(prefix="/items/{item}/amendments")

    def editable(db, item, revision):
        row = lock_record(db, item, revision)
        if row["kind"] != "study":
            raise HTTPException(422, "仅研究任务书可修订")
        check_idle(db, item)
        if any(k[0] == item for k in active_jobs.copy()):
            raise HTTPException(409, "等待当前作业结束后再修订")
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
            events = list(
                db.scalars(select(audit.c.payload).where(audit.c.item == item))
            )
            return dict(
                revision=row["revision"],
                evidence_id=digest(row),
                questions=review(row),
                proposals=sorted(proposals, key=lambda p: -p["created"]),
                audit=sorted(events, key=lambda p: -p["at"]),
            )

    @api.post("", status_code=201)
    def propose(item: str, spec: Proposal):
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
                evidence_hash=digest(row if source == "charter" else proof.payload),
                questions=review(new),
            )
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
            )
            return proposal

    @api.post("/{key}/decision")
    def decide(item: str, key: str, spec: Decision):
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
            if spec.action == "approve":
                if db.scalar(select(loops.c.id).where(loops.c.active == item)):
                    raise HTTPException(409, "请先取消原版本的云端委托")
                if p["source"] != "charter":
                    proof = db.scalar(
                        select(study_artifacts.c.payload).where(
                            study_artifacts.c.id == p["evidence_id"]
                        )
                    )
                    if digest(proof) != p["evidence_hash"]:
                        raise HTTPException(409, "证据已更新，请重新审阅")
                new, _ = amended(row, {k: v["after"] for k, v in p["diff"].items()})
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
