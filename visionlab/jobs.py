"""Only the two reviewed industrial runners are exposed. Never execute a model response."""

from argparse import Namespace
from pathlib import Path
import time
from typing import Literal
import uuid
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .leases import Lease
from . import gce, tracker, governance
from .store import digest
from .monitor import current, links
from .policy import Strict
from .research import (
    get_execution_policy,
    require_gcp_enabled,
    training_requests,
    cloud_runs,
    audit,
)


class Job(Strict):
    revision: int = Field(ge=1)
    request_id: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    mode: Literal["zxing", "screw"]
    vm: str = ""
    zone: str = gce.ZONES[0]
    data: str = ""
    weights: str = ""
    minutes: int = Field(default=30, ge=1, le=180)
    authorize_upload: bool = False
    project: str = ""
    optimize: bool = False


class CloudReview(Strict):
    revision: int = Field(ge=1)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed_stopped: bool
    reason: str = Field(min_length=1, max_length=500)


def router(engine, operations=None):
    api = APIRouter()

    def active(db, item):
        return db.scalar(
            select(cloud_runs.c.payload).where(cloud_runs.c.active == item)
        )

    def close(db, record, state):
        record.update(state=state, ended=time.time())
        db.execute(
            cloud_runs.update()
            .where(cloud_runs.c.id == record["run"])
            .values(payload=record, active=None, target=None)
        )

    def execute(args, lease, item, record):
        revision = record["revision"]

        def before_send():
            require_gcp_enabled(engine)
            with engine.connect() as db:
                governance.require_execution(db, item, revision)
                lease.guard(db)

        state = "failed"
        try:
            with lease.heartbeat(engine):
                before_send()
                args.before_send = before_send
                state = "uncertain"
                gce.command(args)
                state = "completed"
        except Exception:
            # A transport failure does not prove that the remote action stopped.
            pass
        with engine.begin() as db:
            governance.lock_record(db, item, revision)
            if not lease.release(db):
                return
            if state == "uncertain":
                db.execute(
                    cloud_runs.update()
                    .where(cloud_runs.c.id == record["run"])
                    .values(payload=dict(record, state=state))
                )
            else:
                close(db, record, state)
            governance.record(
                db,
                item,
                revision,
                "training" if record["approval"] else "cloud",
                record["approval"] or record["run"],
                state,
                actor="worker",
                run=record["run"],
                job=record["job"],
                fingerprint=record["fingerprint"],
            )

    @api.get("/runtime")
    def info():
        return dict(
            project=gce.PROJECT,
            zones=gce.ZONES,
            cloud_only=True,
            policy=get_execution_policy(engine),
        )

    @api.post("/runtime/instances")
    def instances():
        require_gcp_enabled(engine)
        try:
            return gce.instances()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None

    def validate(spec):
        training = spec.mode == "screw"
        if not spec.authorize_upload or spec.project != gce.PROJECT:
            raise HTTPException(403, "需确认目标项目、上传范围和作业时限")
        try:
            gce.validate_target(spec.vm, spec.zone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if not training and (spec.data or spec.weights):
            raise HTTPException(422, "读码只上传脚本")
        if training and (
            not Path(spec.data).is_absolute()
            or (spec.weights and not Path(spec.weights).is_absolute())
        ):
            raise HTTPException(422, "请检查实例、可用区及数据和权重的绝对路径")

    def pending(db, key):
        return db.scalar(
            select(training_requests.c.payload).where(training_requests.c.id == key)
        )

    @api.get("/items/{item}/training")
    def training_state(item: str, revision: int):
        with engine.connect() as db:
            current(db, item, revision)
            run = active(db, item)
            if run:
                if not Lease("cloud", run["run"]).live(db):
                    run["state"] = "uncertain"
                return run
            return pending(db, digest([item, revision])) or dict(state="idle")

    @api.post("/items/{item}/run/{run}/reconcile")
    def reconcile(item: str, run: str, spec: CloudReview):
        if not spec.confirmed_stopped or not spec.reason.strip():
            raise HTTPException(422, "请核对远端作业已停止并填写核对依据")
        with engine.begin() as db:
            governance.lock_record(db, item, spec.revision)
            record = active(db, item)
            if (
                not record
                or record["run"] != run
                or record["revision"] != spec.revision
                or record["fingerprint"] != spec.fingerprint
            ):
                raise HTTPException(409, "原作业已变化或已核对")
            Lease("cloud", run).discard_stale(db)
            close(db, record, "reconciled")
            governance.record(
                db,
                item,
                spec.revision,
                "cloud",
                run,
                "reconciled",
                fingerprint=spec.fingerprint,
                reason=spec.reason.strip(),
            )
        return dict(state="reconciled")

    @api.post("/items/{item}/run", status_code=202)
    def submit(item: str, spec: Job, background: BackgroundTasks):
        require_gcp_enabled(engine)
        validate(spec)
        if spec.mode != "screw":
            return dispatch(item, spec.revision, background, spec=spec)
        with engine.begin() as db:
            row = governance.lock_record(db, item, spec.revision)
            governance.require_execution(db, item, spec.revision)
            key = digest([item, spec.revision])
            if active(db, item):
                raise HTTPException(409, "已有云作业，请先等待结束或核对。")
            payload = spec.model_dump(
                exclude={"request_id"} if not spec.request_id else set()
            )
            if previous := pending(db, key):
                if previous["spec"] != payload:
                    raise HTTPException(409, "请先处理已有的训练申请")
                return previous
            if spec.request_id:
                for event in db.scalars(
                    select(audit.c.payload).where(audit.c.item == item)
                ):
                    if (
                        event["action"] == "training"
                        and event["revision"] == spec.revision
                        and event.get("spec", {}).get("request_id") == spec.request_id
                    ):
                        raise HTTPException(
                            409, "此申请已处理，未重新申请训练。请查看审批记录。"
                        )
            token = uuid.uuid4().hex
            request = dict(
                id=token,
                state="pending",
                spec=payload,
                fingerprint=digest([row, token, payload]),
            )
            db.execute(training_requests.insert().values(id=key, payload=request))
            governance.record(
                db,
                item,
                spec.revision,
                "training",
                token,
                "pending",
                fingerprint=request["fingerprint"],
                spec=payload,
            )
            return request

    @api.post("/items/{item}/training/{token}/decision")
    def decide(
        item: str,
        token: str,
        vote: governance.BoundDecision,
        background: BackgroundTasks,
    ):
        if not vote.reason.strip():
            raise HTTPException(422, "请填写训练审批理由")
        if vote.action == "approve":
            require_gcp_enabled(engine)
        return dispatch(item, vote.revision, background, token=token, vote=vote)

    def dispatch(item, revision, background, *, spec=None, token=None, vote=None):
        key = digest([item, revision])
        request_id = token or spec.request_id or uuid.uuid4().hex
        run = "GCE-" + digest([item, revision, bool(token), request_id])[:32]
        lease = Lease("cloud", run)
        request = None
        try:
            with engine.begin() as db:
                row = governance.lock_record(db, item, revision)
                if vote:
                    request = pending(db, key)
                    if (
                        not request
                        or request["id"] != token
                        or request["fingerprint"] != vote.fingerprint
                    ):
                        raise HTTPException(409, "训练申请已处理或指纹不匹配")
                    # Consume in the same transaction as the decision and run binding.
                    db.execute(
                        training_requests.delete().where(training_requests.c.id == key)
                    )
                    if vote.action == "reject":
                        governance.record(
                            db,
                            item,
                            revision,
                            "training",
                            token,
                            "rejected",
                            fingerprint=vote.fingerprint,
                            reason=vote.reason,
                        )
                        return dict(state="rejected")
                    if digest([row, token, request["spec"]]) != vote.fingerprint:
                        raise HTTPException(
                            409, "任务书或训练参数已变化，请驳回并重新申请"
                        )
                    spec = Job.model_validate(request["spec"])
                    validate(spec)
                    governance.record(
                        db,
                        item,
                        revision,
                        "training",
                        token,
                        "approved",
                        run=run,
                        fingerprint=vote.fingerprint,
                        reason=vote.reason,
                    )
                governance.require_execution(db, item, revision)
                training = spec.mode == "screw"
                if training and not request:
                    raise HTTPException(403, "请先审批训练申请")
                signature = (
                    vote.fingerprint if vote else digest([item, run, spec.model_dump()])
                )
                previous = db.scalar(
                    select(cloud_runs.c.payload).where(cloud_runs.c.id == run)
                )
                if previous:
                    if signature != previous["fingerprint"]:
                        raise HTTPException(409, "云作业编号冲突")
                    return dict(run=run)
                record = dict(
                    run=run,
                    job="vl" + uuid.uuid4().hex,
                    revision=revision,
                    state="running",
                    started=time.time(),
                    zone=spec.zone,
                    vm=spec.vm,
                    mode=spec.mode,
                    minutes=spec.minutes,
                    approval=token,
                    fingerprint=signature,
                )
                db.execute(
                    cloud_runs.insert().values(
                        id=run,
                        item=item,
                        active=item,
                        target=digest([spec.zone, spec.vm]),
                        payload=record,
                    )
                )
                lease.acquire(db)
                tracker.event(
                    run,
                    "已登记运行",
                    detail=spec.zone + (" · T4" if training else " · 云端 CPU"),
                )
                db.execute(links.delete().where(links.c.id == key))
                db.execute(
                    links.insert().values(id=key, payload=dict(run=run, source="local"))
                )
        except IntegrityError:
            raise HTTPException(
                409, "项目或云主机已有作业，请先等待结束或核对。"
            ) from None
        args = Namespace(
            prepare=False,
            zxing=not training,
            run_id=run,
            reserved_job=record["job"],
            run_on=spec.vm,
            zone=spec.zone,
            minutes=spec.minutes,
            data=Path(spec.data),
            weights=(
                Path(spec.weights)
                if spec.weights
                else Path.home() / ".cache/torch/hub/checkpoints"
            ),
            optimize=spec.optimize,
        )
        background.add_task(execute, args, lease, item, record)
        return dict(run=run)

    if operations is not None:
        operations["runtime.submit"] = submit
    return api
