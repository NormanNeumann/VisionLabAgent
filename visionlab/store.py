"""SQLAlchemy persistence. MySQL service and portable offline replay share one schema."""

import csv, hashlib, json, math, os, sqlite3
from pathlib import Path
from sqlalchemy import (
    create_engine,
    MetaData,
    Table,
    Column,
    String,
    Integer,
    JSON,
    TypeDecorator,
    select,
)

ROOT = Path(__file__).resolve().parents[1]
meta = MetaData()


class EvidenceJSON(TypeDecorator):
    """Preserve source float precision across MySQL binary JSON round trips."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "mysql":
            from sqlalchemy.dialects.mysql import LONGTEXT

            return dialect.type_descriptor(LONGTEXT(charset="utf8mb4"))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):
        if dialect.name == "mysql":
            return json.dumps(
                value, ensure_ascii=False, allow_nan=False, sort_keys=True
            )
        return value

    def process_result_value(self, value, dialect):
        return (
            json.loads(value)
            if dialect.name == "mysql" and value is not None
            else value
        )


def table(name, *cols):
    return Table(
        name,
        meta,
        Column("id", String(64), primary_key=True),
        *cols,
        Column("payload", EvidenceJSON(), nullable=False),
    )


samples = table("samples", Column("kind", String(32), index=True))
tasks = table(
    "tasks",
    Column("version", Integer, nullable=False),
    Column("remaining", Integer, nullable=False),
)
datasets = table("paired_datasets")
versions = table("spec_versions", Column("task", String(64), index=True))
runs = table(
    "runs",
    Column("task", String(64), index=True),
    Column("status", String(16)),
    Column("version", Integer),
)
proposals = table(
    "proposals",
    Column("task", String(64), index=True),
    Column("change_key", String(64), index=True),
)
act_events = Table(
    "act_events",
    meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("payload", EvidenceJSON(), nullable=False),
)
calls = table("model_calls", Column("task", String(64), index=True))


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def connect(url=None):
    if url is None and "VL_CLOUD_SQL_INSTANCE" in os.environ:
        if os.environ.get("VL_DATABASE_URL"):
            raise ValueError("请只配置 VL_CLOUD_SQL_INSTANCE 或 VL_DATABASE_URL 其中一项")
        from .cloudsql import Config, cloud_engine

        engine = cloud_engine(Config.load())
    else:
        engine = create_engine(
            url or os.environ.get("VL_DATABASE_URL", "sqlite:///visionlab.sqlite3"),
            pool_pre_ping=True,
        )
    try:
        meta.create_all(engine)
    except Exception:
        engine.dispose()
        raise
    return engine


def add_once(db, t, key, **values):
    old = db.execute(select(t).where(t.c.id == key)).mappings().first()
    if old is None:
        with db.begin_nested():
            db.execute(t.insert().values(id=key, **values))
        return 1
    if any(old[k] != v for k, v in values.items()):
        raise ValueError(f"conflicting record: {key}")
    return 0


KEYS = {
    "training": ["seed", "arm", "step"],
    "selection": ["seed", "appearance", "region"],
    "evaluation": ["role", "arm", "seed", "config"],
}
METRICS = [
    "miou",
    "building",
    "sky",
    "window",
    "stairs",
    "dark_recall",
    "bright_recall",
]


def import_history(engine, folder=ROOT / "data"):
    entries = []
    for kind, keys in KEYS.items():
        with (folder / (kind + ".csv")).open(encoding="utf8") as f:
            for row in csv.DictReader(f):
                for name in keys:
                    if not row.get(name):
                        raise ValueError(name)
                    if name in {"seed", "step", "appearance", "region"}:
                        row[name] = int(row[name])
                for name in ["mean_l1"] if kind == "training" else METRICS:
                    v = row[name] = float(row[name])
                    if not math.isfinite(v) or v < 0 or (name != "mean_l1" and v > 1):
                        raise ValueError(name)
                if (
                    kind != "training"
                    and abs(sum(row[k] for k in METRICS[1:5]) / 4 - row["miou"]) > 1e-6
                ):
                    raise ValueError("class mean mismatch")
                entries.append((digest([kind] + [row[k] for k in keys]), kind, row))
    with engine.begin() as db:
        # Explicit BEGIN avoids SQLite's legacy auto-commit of outer savepoints.
        if db.dialect.name == "sqlite":
            db.exec_driver_sql("BEGIN IMMEDIATE")
        # One round trip instead of one SELECT per sample on every remote startup.
        existing = {
            row.id: (row.kind, row.payload)
            for row in db.execute(select(samples).where(samples.c.id.in_([e[0] for e in entries])))
        }
        pending = []
        for key, kind, payload in entries:
            if key in existing:
                if existing[key] != (kind, payload):
                    raise ValueError(f"conflicting record: {key}")
                continue
            pending.append(dict(id=key, kind=kind, payload=payload))
            existing[key] = (kind, payload)
        if pending:
            db.execute(samples.insert(), pending)
        return len(pending)


def import_monitor(engine, path, source):
    """Read an existing local tracker file without changing the writer's schema."""
    if not source.strip():
        raise ValueError("source required")
    src = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        with engine.begin() as db:
            if db.dialect.name == "sqlite":
                db.exec_driver_sql("BEGIN IMMEDIATE")
            n = 0
            for item in src.execute("SELECT * FROM observations"):
                row = dict(item, source=source)
                n += add_once(
                    db,
                    samples,
                    digest(["monitor", source, row["run"], row["step"], 1]),
                    kind="monitor",
                    payload=row,
                )
            return n
    finally:
        src.close()


def history(db, kind):
    return list(
        db.scalars(
            select(samples.c.payload)
            .where(samples.c.kind == kind)
            .order_by(samples.c.id)
        )
    )
