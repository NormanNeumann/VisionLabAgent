"""Loopback workbench. Project model calls require explicit authenticated requests."""

import csv, json, secrets, uuid
from contextlib import asynccontextmanager
from pydantic import Field
from sqlalchemy import select
from fastapi.staticfiles import StaticFiles
from .workbench import router as workbench_router
from .research import router as research_router
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import (
    HTMLResponse,
    StreamingResponse,
    PlainTextResponse,
    Response,
)
from sqlalchemy.exc import IntegrityError, NoResultFound
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .store import connect, ROOT, import_history, tasks, datasets, digest
from .agent import run, snapshot
from .policy import confirm, confirmed_payload, Spec, Strict
from .harness import StaleTask
from .routing import breakdown
from .datasets import MAX_BYTES
from .report import report


class Checkpoint(Strict):
    version: int = Field(ge=1)
    completed: int = Field(ge=0)


class LegacyStep(Strict):
    """Compatibility with the original empty advance request."""


class NewTask(Spec):
    source_csv: str | None = Field(default=None, max_length=MAX_BYTES)


def create_app(engine=None, *, model_transport=None, secret_store=None):
    db = engine if engine is not None else connect()
    import_history(db)
    token = secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            if engine is None:
                db.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    def guard(key):
        if not secrets.compare_digest(key, token):
            raise HTTPException(403, "Invalid workbench token")

    app.mount("/assets", StaticFiles(directory=ROOT / "web/assets"), name="assets")
    operations = {}
    app.include_router(research_router(db, guard, model_transport, secret_store, operations))
    app.include_router(workbench_router(db, guard, operations))

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 38 34">'
            '<path fill="#3159f6" d="M0 3h10l9 16 9-16h10L21 32h-5z"/>'
            '<path fill="#99b6ff" d="M13 3h11.6L19 13z"/>'
            '<path fill="#193cc9" d="m10 3 9 16-5 8.8L0 3z"/>'
            "</svg>"
        )
        return Response(
            svg.encode("utf-8"),
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/", response_class=HTMLResponse)
    def home():
        label = "本地 SQLite"
        if db.dialect.name == "mysql":
            label = "Cloud SQL" if db.get_execution_options().get("visionlab_cloud") else "MySQL"
        return HTMLResponse(
            (ROOT / "web/index.html").read_text().replace("__TOKEN__", token).replace("__DATABASE__", label),
            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
        )

    @app.get("/api/tasks")
    def catalog(after: str = "", limit: int = Query(50, ge=1, le=100)):
        with db.connect() as conn:
            rows = (
                conn.execute(
                    select(tasks)
                    .where(tasks.c.id > after)
                    .order_by(tasks.c.id)
                    .limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return dict(
            items=[
                dict(
                    task=r["id"],
                    request=r["payload"]["request"],
                    mode=r["payload"]["mode"],
                    version=r["version"],
                    remaining=r["remaining"],
                )
                for r in rows[:limit]
            ],
            next_after=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    @app.get("/api/paired-template.csv")
    def template():
        return Response(
            (ROOT / "data/paired-template.csv").read_bytes(), media_type="text/csv"
        )

    @app.post("/api/tasks")
    def new(
        spec: NewTask,
        x_visionlab: str = Header(default=""),
        idempotency_key: uuid.UUID | None = Header(default=None),
    ):
        guard(x_visionlab)
        task = (idempotency_key or uuid.uuid4()).hex
        request = Spec(**spec.model_dump(exclude={"source_csv"}))
        try:
            confirm(
                db,
                task,
                request,
                source_csv=spec.source_csv,
            )
        except IntegrityError:
            view = snapshot(db, task)
            if (
                not idempotency_key
                or view["skill"]["version"] != 1
                or view["skill"]["limits"]
                != confirmed_payload(request, spec.source_csv)
            ):
                raise HTTPException(409, "该创建请求已绑定其他任务版本或输入")
            return view
        except (ValueError, csv.Error) as exc:
            raise HTTPException(422, str(exc)) from exc
        return snapshot(db, task)

    @app.get("/api/tasks/{task}")
    def show(task: str):
        try:
            return dict(**snapshot(db, task), attribution=breakdown(db, task))
        except NoResultFound:
            raise HTTPException(404, "Unknown task")

    @app.post("/api/tasks/{task}/advance")
    def advance(
        task: str,
        checkpoint: Checkpoint | LegacyStep | None = None,
        x_visionlab: str = Header(default=""),
    ):
        guard(x_visionlab)
        try:
            expected = (
                (checkpoint.version, checkpoint.completed)
                if isinstance(checkpoint, Checkpoint)
                else None
            )
            return run(db, task, steps=1, checkpoint=expected)
        except StaleTask as exc:
            raise HTTPException(409, str(exc)) from exc
        except NoResultFound:
            raise HTTPException(404, "Unknown task")

    @app.get("/api/tasks/{task}/events")
    def events(task: str):
        # GET must not schedule work. Stream only already persisted observations.
        return StreamingResponse(
            ("data: " + json.dumps(r) + "\n\n" for r in show(task)["timeline"]),
            media_type="text/event-stream",
        )

    @app.get("/api/tasks/{task}/report", response_class=PlainTextResponse)
    def export_report(
        task: str, version: int | None = None, completed: int | None = None
    ):
        view = show(task)
        if (version is not None and version != view["skill"]["version"]) or (
            completed is not None and completed != len(view["timeline"])
        ):
            raise HTTPException(409, "任务已更新，请重新打开后导出")
        return report(view)

    @app.get("/api/tasks/{task}/source.csv")
    def source(task: str, version: int = Query(ge=1)):
        with db.connect() as conn:
            item = conn.execute(
                select(datasets.c.payload).where(
                    datasets.c.id == digest([task, version])
                )
            ).scalar_one_or_none()
        if item is None:
            raise HTTPException(404, "该版本没有导入的 CSV")
        return Response(item["csv"].encode("utf-8"), media_type="text/csv")

    return app
