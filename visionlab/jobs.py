"""Only the two reviewed industrial runners are exposed. Never execute a model response."""

from argparse import Namespace
from pathlib import Path
import threading
from typing import Literal
import uuid
from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import Field
from . import gce, tracker
from .store import digest
from .monitor import current, links
from .policy import Strict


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


def router(engine, operations=None):
    api = APIRouter()
    lock = threading.Lock()
    running = set()

    def execute(args, token):
        try:
            gce.command(args)
        except Exception:
            # The runner records a sanitized failure in the project monitor.
            pass
        finally:
            with lock:
                running.discard(token)

    @api.get("/runtime")
    def info():
        return dict(project=gce.PROJECT, zones=gce.ZONES, cloud_only=True)

    @api.post("/runtime/instances")
    def instances():
        try:
            return gce.instances()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None

    @api.post("/items/{item}/run", status_code=202)
    def submit(item: str, spec: Job, background: BackgroundTasks):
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
        target = (spec.zone, spec.vm)
        run = "GCE-" + uuid.uuid4().hex
        with lock:
            if target in running:
                raise HTTPException(409, "该云主机已有作业，请等待结束")
            with engine.begin() as db:
                current(db, item, spec.revision)
                key = digest([item, spec.revision])
                tracker.event(
                    run, "已登记运行", detail=spec.zone + (" · T4" if training else " · 云端 CPU")
                )
                db.execute(links.delete().where(links.c.id == key))
                db.execute(
                    links.insert().values(id=key, payload=dict(run=run, source="local"))
                )
            running.add(target)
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
        background.add_task(execute, args, target)
        return dict(run=run)

    if operations is not None:
        operations["runtime.submit"] = submit
    return api
