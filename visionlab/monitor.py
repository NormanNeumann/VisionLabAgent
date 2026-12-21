"""Project telemetry, usage and explicit reconciliation of uncertain model calls."""

from contextlib import closing
import os, sqlite3
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response, FileResponse
import re
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .store import ROOT, digest, act_events
from .policy import Strict
from .research import find, links, ledger
from .quota import totals, pending_review, fingerprint, reconcile, Reconciliation


def sources():
    local = (
        Path(os.getenv("VL_DB", Path(__file__).with_name("metrics.sqlite3")))
        .expanduser()
        .resolve()
    )
    old = (
        Path(
            os.getenv(
                "VL_LEGACY_DB",
                ROOT.parent
                / "normanneumann.github.io/projects/visionlab/monitor/metrics.sqlite3",
            )
        )
        .expanduser()
        .resolve()
    )
    result = {"local": local}
    if old != local and old.is_file():
        result["legacy"] = old
    return result


def read(source):
    path = sources().get(source)
    if not path or not path.is_file():
        raise HTTPException(404, "监控库不可用")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def tables(db):
    return {
        r[0] for r in db.execute("select name from sqlite_master where type='table'")
    }


def available():
    for name, path in sources().items():
        if not path.is_file():
            continue
        with closing(read(name)) as db:
            existing = tables(db)
            runs = set()
            for table in ("observations", "visual_frames", "run_events"):
                if table in existing:
                    runs.update(
                        r[0] for r in db.execute("SELECT DISTINCT run FROM " + table)
                    )
            for run in sorted(runs):
                yield dict(source=name, run=run)


def current(db, item, revision):
    if find(db, item)["revision"] != revision:
        raise HTTPException(409, "项目已更新，请重新打开")
    return db.scalar(
        select(links.c.payload).where(links.c.id == digest([item, revision]))
    ) or dict(source="local", run=f"{item}.v{revision}")


def sample(binding):
    src, run = binding["source"], binding["run"]
    result = dict(**binding, rows=[], frames=[], events=[])
    if not sources().get(src, Path()).is_file():
        return result
    with closing(read(src)) as db:
        existing = tables(db)
        if "observations" in existing:
            result["rows"] = [
                list(r)
                for r in db.execute(
                    "SELECT step,loss,val_loss,val_miou,total,unit,ts FROM observations WHERE run=? ORDER BY step DESC LIMIT 500",
                    (run,),
                )
            ][::-1]
            best = db.execute(
                "SELECT step,val_loss FROM observations WHERE run=? AND val_loss IS NOT NULL ORDER BY val_loss,step LIMIT 1",
                (run,),
            ).fetchone()
            result["best"] = list(best) if best else None
        if "visual_frames" in existing:
            result["frames"] = [
                dict(r)
                for r in db.execute(
                    "SELECT name,step FROM visual_frames WHERE run=? ORDER BY name LIMIT 40",
                    (run,),
                )
            ]
        if "run_events" in existing:
            import json

            result["events"] = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT payload FROM run_events WHERE run=? ORDER BY id DESC LIMIT 80",
                    (run,),
                )
            ][::-1]
    return result


class Binding(Strict):
    revision: int
    source: str
    run: str


def router(engine, operations=None):
    api = APIRouter(prefix="/items/{item}/monitor")

    @api.get("")
    def status(item: str, revision: int):
        with engine.connect() as db:
            binding = current(db, item, revision)
            quota = totals(db, find(db, item).get('project') or item)
            calls, outstanding = [], []
            for key, old_rev, payload in db.execute(
                select(ledger.c.id, ledger.c.revision, ledger.c.payload)
                .where(ledger.c.item == item)
            ):
                if pending_review(db, key, payload):
                    outstanding.append(dict(
                        id=key, revision=old_rev, model=payload.get("model"),
                        started=payload.get("started"), role=payload.get("role"),
                        reserved=payload.get("reserved_tokens"),
                        extra=bool(payload.get("excluded_from_quota")),
                        fingerprint=fingerprint(item, old_rev, key, payload),
                    ))
                    payload = dict(payload, status="待核对")
                if revision == old_rev:
                    calls.append(dict(
                        {k:v for k,v in payload.items() if k not in ("completed_hops", "hop_result")},
                        id=key,
                    ))
            task, sep, version = binding["run"].rpartition(".v")
            actions = []
            if sep and version.isdecimal() and len(version) < 10:
                actions = list(
                    db.scalars(
                        select(act_events.c.payload)
                        .where(
                            act_events.c.payload["task"].as_string() == task,
                            act_events.c.payload["version"].as_integer()
                            == int(version),
                        )
                        .order_by(act_events.c.id.desc())
                        .limit(50)
                    )
                )
        try:
            result = sample(binding)
            result.update(
                quota=quota, outstanding=outstanding, choices=list(available()),
                actions=actions,
                calls=sorted(calls, key=lambda x: x["started"]),
            )
            return result
        except sqlite3.Error:
            raise HTTPException(
                503, "无法读取监控库，请检查采集器或数据库版本。"
            ) from None

    @api.post("/calls/{key}/reconcile")
    def reconcile_call(item: str, key: str, spec: Reconciliation):
        with engine.begin() as db:
            return reconcile(db, item, key, spec)

    @api.post("")
    def bind(item: str, spec: Binding):
        key = digest([item, spec.revision])
        value = spec.model_dump(exclude={"revision"})
        default = dict(source="local", run=f"{item}.v{spec.revision}")
        if value != default and value not in available():
            raise HTTPException(404, "未找到该监控运行")
        try:
            with engine.begin() as db:
                current(db, item, spec.revision)
                db.execute(links.delete().where(links.c.id == key))
                db.execute(links.insert().values(id=key, payload=value))
        except IntegrityError:
            raise HTTPException(409, "运行关联已变更，请刷新")
        return value

    @api.get("/artifact")
    def artifact(item: str, revision: int, artifact: str):
        if not re.fullmatch(
            r"vl[0-9a-f]{32}/(?:padim|patchcore|zxing)_(?:dev\.zip|analysis\.json)",
            artifact,
        ):
            raise HTTPException(404, "无效归档")
        with engine.connect() as db:
            src = current(db, item, revision)
        if src["source"] != "local" or not any(
            e.get("artifact") == artifact for e in sample(src)["events"]
        ):
            raise HTTPException(404, "未关联此产物")
        target = ROOT / "artifacts" / "industrial" / artifact
        if not target.is_file() or target.resolve() != target:
            raise HTTPException(404, "产物不存在")
        return FileResponse(
            target, filename=target.name, headers={"Cache-Control": "no-store"}
        )

    @api.get("/frame")
    def frame(item: str, revision: int, source: str, run: str, name: str, step: int):
        with engine.connect() as db:
            if current(db, item, revision) != dict(source=source, run=run):
                raise HTTPException(409, "监控运行已变更")
        with closing(read(source)) as db:
            if "visual_frames" in tables(db):
                row = db.execute(
                    "SELECT image,mime FROM visual_frames WHERE run=? AND name=? AND step=?",
                    (run, name, step),
                ).fetchone()
                if row and row[1] in ("image/png", "image/jpeg"):
                    return Response(
                        row[0],
                        media_type=row[1],
                        headers={
                            "Cache-Control": "no-store",
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
        raise HTTPException(404, "帧已更新")

    if operations is not None:
        operations["costs.ledger"] = status
    return api
