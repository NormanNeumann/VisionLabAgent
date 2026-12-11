"""Frontend integration contracts and read-only adapters for the local workbench."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlencode

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select

from .store import act_events, tasks


# Names identify provider operations. Inputs and outputs are field names for integration.
PORTS = {
    "assets.attach": (
        "资产接入",
        "project, repository, dataset, revisions, scope",
        "assets, validation",
    ),
    "brief.confirm": (
        "确认通用任务书",
        "project, brief, revision",
        "task, version, workflow",
    ),
    "runtime.submit": (
        "提交研究委托",
        "task, version, environment, budget",
        "run, checkpoint",
    ),
    "runtime.control": (
        "暂停、恢复及取消作业",
        "run, checkpoint, intent",
        "state, checkpoint",
    ),
    "agent.delegate": (
        "子 Agent 委派与汇合",
        "run, hypothesis, scope, budget",
        "delegation, evidence",
    ),
    "agent.message": (
        "研究任务对话",
        "task, version, message",
        "intent, reply, report_snapshot",
    ),
    "models.connect": (
        "模型连接与能力检查",
        "provider, credential_ref, protocol",
        "connection, capabilities",
    ),
    "models.route": (
        "应用阶段模型映射",
        "connections, stage_models, revision",
        "routing_version",
    ),
    "tools.requests": ("查询待授权请求", "task, version", "requests"),
    "tools.search": (
        "开源检索授权",
        "task, version, request_id, consent",
        "candidates, sources",
    ),
    "tools.register": (
        "候选工具注册授权",
        "task, version, request_id, consent",
        "tool, compatibility",
    ),
    "skills.install": (
        "Add-on Skills 和领域适配器",
        "manifest, version, permissions",
        "skill, views",
    ),
    "experiments.sandbox": (
        "原创实验与隔离试跑",
        "run, code_ref, resource_limits",
        "job, artifacts",
    ),
    "experiments.verify": (
        "新样本独立复验",
        "run, frozen_config, held_out_data",
        "verification, evidence",
    ),
    "evidence.inspect": (
        "样本、分层与跨运行对照",
        "runs, filters, artifact_refs",
        "comparison, views",
    ),
    "costs.ledger": ("费用和算力账本", "run, reservations, usage", "ledger, remaining"),
    "policy.evaluate": (
        "研究决策训练与评估",
        "authorized_projects, policy_version, holdout",
        "quality, cost, candidate",
    ),
    "report.package": (
        "完整研究交付包",
        "run, version, checkpoint",
        "report, artifacts, reproduction",
    ),
}


def monitor_file():
    path = Path(os.environ.get("VL_DB", Path(__file__).with_name("metrics.sqlite3")))
    return path.resolve().as_uri() + "?mode=ro" if path.is_file() else None


def has_table(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()


def router(engine, guard):
    api = APIRouter()

    @api.get("/api/workbench/interfaces")
    def interfaces():
        return {
            key: dict(
                label=v[0],
                inputs=v[1],
                outputs=v[2],
                available=False,
                method="POST",
                url="/api/workbench/operations/" + key,
            )
            for key, v in PORTS.items()
        }

    @api.post("/api/workbench/operations/{operation}")
    def reserved(operation: str, payload: dict, x_visionlab: str = Header(default="")):
        guard(x_visionlab)
        if operation not in PORTS:
            raise HTTPException(404, "未知接口")
        raise HTTPException(501, PORTS[operation][0] + "尚未接入")

    def check_task(task, version):
        with engine.connect() as db:
            stored = db.scalar(select(tasks.c.version).where(tasks.c.id == task))
        if stored is None:
            raise HTTPException(404, "未知任务")
        if stored != version:
            raise HTTPException(409, "任务版本已更新，请重新打开")

    @api.get("/api/tasks/{task}/decisions")
    def decisions(task: str, version: int, after: int = Query(0, ge=0)):
        check_task(task, version)
        with engine.connect() as db:
            # EvidenceJSON also supports earlier SQLite and MySQL task databases.
            query = (
                select(act_events.c.id, act_events.c.payload)
                .where(
                    act_events.c.id > after,
                    act_events.c.payload["task"].as_string() == task,
                    act_events.c.payload["version"].as_integer() == version,
                )
                .order_by(act_events.c.id)
                .limit(100)
            )
            return [dict(id=i, **event) for i, event in db.execute(query)]

    @api.get("/api/tasks/{task}/visuals")
    def visuals(task: str, version: int):
        check_task(task, version)
        uri = monitor_file()
        views = []
        if uri:
            run = f"{task}.v{version}"
            with closing(sqlite3.connect(uri, uri=True)) as db:
                if has_table(db, "observations"):
                    rows = db.execute(
                        "SELECT step,loss,val_loss FROM observations WHERE run=? ORDER BY step DESC LIMIT 500",
                        (run,),
                    ).fetchall()
                    if rows:
                        views.append(
                            dict(
                                key="loss",
                                title="收敛曲线",
                                kind="series",
                                rows=rows[::-1],
                            )
                        )
                if has_table(db, "visual_frames"):
                    for name, step in db.execute(
                        "SELECT name,step FROM visual_frames WHERE run=? ORDER BY name",
                        (run,),
                    ):
                        query = urlencode(dict(version=version, name=name, step=step))
                        views.append(
                            dict(
                                key="frame:" + name,
                                title=name,
                                kind="image",
                                step=step,
                                url=f"/api/tasks/{task}/frame?{query}",
                            )
                        )
        return views

    @api.get("/api/tasks/{task}/frame")
    def frame(task: str, version: int, name: str, step: int):
        check_task(task, version)
        uri = monitor_file()
        if uri:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                if has_table(db, "visual_frames"):
                    row = db.execute(
                        "SELECT image,mime FROM visual_frames WHERE run=? AND name=? AND step=?",
                        (f"{task}.v{version}", name, step),
                    ).fetchone()
                    if row and row[1] in ("image/png", "image/jpeg"):
                        return Response(
                            row[0],
                            media_type=row[1],
                            headers={"X-Content-Type-Options": "nosniff"},
                        )
        raise HTTPException(404, "该帧不可用")

    return api
