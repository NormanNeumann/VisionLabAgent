"""Local-only workbench. No external model dispatch or arbitrary commands over HTTP."""

import json, secrets, uuid
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy.exc import NoResultFound
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .store import connect, ROOT, import_history
from .agent import run, snapshot
from .policy import confirm, Spec
from .routing import breakdown


def create_app(engine=None):
    db = engine if engine is not None else connect()
    import_history(db)
    token = secrets.token_urlsafe(32)
    app = FastAPI(docs_url=None, redoc_url=None)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    def guard(key):
        if not secrets.compare_digest(key, token):
            raise HTTPException(403, "Invalid workbench token")

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse(
            (ROOT / "web/index.html").read_text().replace("__TOKEN__", token),
            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
        )

    @app.post("/api/tasks")
    def new(spec: Spec, x_visionlab: str = Header(default="")):
        guard(x_visionlab)
        task = uuid.uuid4().hex
        confirm(db, task, spec)
        return snapshot(db, task)

    @app.get("/api/tasks/{task}")
    def show(task: str):
        try:
            return dict(**snapshot(db, task), attribution=breakdown(db, task))
        except NoResultFound:
            raise HTTPException(404, "Unknown task")

    @app.post("/api/tasks/{task}/advance")
    def advance(task: str, x_visionlab: str = Header(default="")):
        guard(x_visionlab)
        try:
            return run(db, task, steps=1)
        except NoResultFound:
            raise HTTPException(404, "Unknown task")

    @app.get("/api/tasks/{task}/events")
    def events(task: str):
        # GET must not schedule work. Stream only already persisted observations.
        return StreamingResponse(
            ("data: " + json.dumps(r) + "\n\n" for r in show(task)["timeline"]),
            media_type="text/event-stream",
        )

    return app
