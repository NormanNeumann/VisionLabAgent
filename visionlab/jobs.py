"""Only the two reviewed industrial runners are exposed. Never execute a model response."""

from argparse import Namespace
from pathlib import Path
import threading
from typing import Literal
import uuid
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import Field
from sqlalchemy import select
from . import gce, tracker, governance
from .store import digest
from .monitor import current, links
from .policy import Strict
from .research import get_execution_policy, require_gcp_enabled, training_requests


class Job(Strict):
    revision: int = Field(ge=1)
    mode: Literal["zxing", "screw"]
    vm: str = ""
    zone: str = gce.ZONES[0]
    data: str = ""
    weights: str = ""
    minutes: int = Field(default=30, ge=1, le=180)
    authorize_upload: bool = False
    project: str = ""
    optimize: bool = False


def router(engine, operations=None, active_jobs=None):
    active_jobs = set() if active_jobs is None else active_jobs
    api = APIRouter()
    lock = threading.Lock()
    running = set()

    def execute(args, token, item, revision, request):
        status = "failed"
        try:
            require_gcp_enabled(engine)
            with engine.connect() as db:
                governance.require_execution(db, item, revision)
            gce.command(args)
            status = "completed"
        except Exception:
            # The runner records a sanitized failure in the project monitor.
            pass
        finally:
            with lock:
                running.discard(token)
                active_jobs.discard((item, args.run_id))
            if request:
                with engine.begin() as db:
                    governance.record(
                        db,
                        item,
                        revision,
                        "training",
                        request["id"],
                        status,
                        actor="worker",
                        run=args.run_id,
                        fingerprint=request["fingerprint"],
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
            return pending(db, digest([item, revision])) or dict(state="idle")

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
            payload = spec.model_dump()
            if previous := pending(db, key):
                if previous["spec"] != payload:
                    raise HTTPException(409, "请先处理已有的训练申请")
                return previous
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
        run = "GCE-" + uuid.uuid4().hex
        request = None
        with lock:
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
                target = (spec.zone, spec.vm)
                if target in running:
                    raise HTTPException(409, "该云主机已有作业，请等待结束")
                tracker.event(
                    run,
                    "已登记运行",
                    detail=spec.zone + (" · T4" if training else " · 云端 CPU"),
                )
                db.execute(links.delete().where(links.c.id == key))
                db.execute(
                    links.insert().values(id=key, payload=dict(run=run, source="local"))
                )
            running.add(target)
            active_jobs.add((item, run))
        args = Namespace(
            prepare=False,
            zxing=not training,
            run_id=run,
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
        background.add_task(execute, args, target, item, revision, request)
        return dict(run=run)

    if operations is not None:
        operations["runtime.submit"] = submit
    return api
