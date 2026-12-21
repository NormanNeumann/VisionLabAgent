"""Local project and evidence records, independent of any task-specific workflow."""

import csv
import hashlib
import io
import math
import re
import sys
import time
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import Field, model_validator
from sqlalchemy import BigInteger, Table, Column, Integer, String, select
from sqlalchemy.exc import IntegrityError

from .design import Design
from .review import Requirements
from .datasets import MAX_BYTES
from .policy import Strict
from .store import ROOT, digest, meta as metadata, table


items = table("research_items", Column("revision", Integer, nullable=False))
revisions = table("research_revisions", Column("item", String(64), index=True))
sources = table("research_csv")
messages = table("research_messages", Column("item", String(64), index=True))
settings = table("model_settings")
links = table("research_runs")
study_artifacts = table(
    "study_artifacts",
    Column("item", String(64), index=True),
    Column("revision", Integer, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("seq", Integer, nullable=False, default=0),
)
loops = table(
    "research_loops",
    Column("item", String(64), index=True),
    Column("active", String(64), nullable=True, unique=True),
    Column("seq", Integer, nullable=False),
)
ledger = table(
    "research_calls",
    Column("item", String(64), index=True),
    Column("revision", Integer, nullable=False),
)


amendments = table(
    "research_amendments",
    Column("item", String(64), index=True),
    Column("revision", Integer, nullable=False),
    Column("state", String(16), nullable=False),
)
leases = Table(
    "research_worker_leases", metadata,
    Column("id", String(64), primary_key=True),
    Column("owner", String(32), nullable=False),
    Column("expires", BigInteger, nullable=False),
)
cloud_runs = table(
    "research_cloud_runs",
    Column("item", String(64), index=True),
    Column("active", String(64), nullable=True, unique=True),
    Column("target", String(64), nullable=True, unique=True),
)
training_requests = table("research_training_requests")
audit = table("research_audit", Column("item", String(64), index=True))
local_runs = table(
    "research_local_runs",
    Column("item", String(64), index=True),
    Column("revision", Integer, nullable=False),
    Column("active", String(64), nullable=True, unique=True),
)


class Rule(Strict):
    name: str = Field(min_length=1, max_length=256)
    unit: str = Field(default="", max_length=40)
    direction: Literal["observe", "high", "low", "range", "gain", "cap"] = "observe"
    min: float | None = None
    max: float | None = None
    value: float | None = None
    base: float | None = None
    each: bool = False

    @model_validator(mode="after")
    def bounds(self):
        if not self.name.strip():
            raise ValueError("指标名不能为空")
        if self.direction in ("range", "gain") and self.min is None:
            raise ValueError("请填写下限")
        if self.direction in ("range", "cap") and self.max is None:
            raise ValueError("请填写上限")
        if self.min is not None and self.direction not in ("high", "range", "gain"):
            raise ValueError("当前方向不使用下限")
        if self.max is not None and self.direction not in ("low", "range", "cap"):
            raise ValueError("当前方向不使用上限")
        if self.direction == "range" and self.min > self.max:
            raise ValueError("下限不能大于上限")
        return self


class Record(Strict):
    id: str = Field(pattern="^[a-zA-Z0-9_-]{1,64}$")
    revision: int = Field(default=0, ge=0)
    name: str = Field(min_length=1, max_length=120)
    criteria: str = Field(default="", max_length=4000)
    rules: list[Rule] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def unique(self):
        if not self.name.strip() or len({r.name.strip() for r in self.rules}) != len(
            self.rules
        ):
            raise ValueError("请填写名称，各项指标不能重名")
        return self


class Study(Record):
    design: Design | None = None
    requirements: Requirements | None = None
    governance_mode: Literal["copilot", "supervised", "autonomous"] = "supervised"
    question: str = Field(min_length=1, max_length=4000)
    repo: str = Field(default="", max_length=4000)
    data: str = Field(default="", max_length=4000)
    budget: str = Field(default="", max_length=1000)
    environment: str = Field(default="", max_length=1000)
    scope: str = Field(default="", max_length=2000)
    token_budget_k: int | None = Field(default=None, ge=1, le=5000)


class ExecutionPolicy(Strict):
    allow_local_mac: bool = False
    local_mac_max_minutes: int = Field(default=10, ge=1, le=60)
    local_mac_max_trials: int = Field(default=3, ge=1, le=8)
    colab_enabled: bool = False
    colab_gpu: Literal["T4", "A100", "CPU"] = "T4"
    gcp_enabled: bool = False


NOTEBOOK_FILES = {
    "VisionLab-PaDiM-Screw.ipynb": {
        "title": "PaDiM 螺钉表面缺陷检测",
        "accelerator": "T4 / A100 GPU",
        "summary": "ResNet-18 特征提取 + 逐位置方差建模，支持 MVTec AD screw 评估与开发包导出。",
    },
    "VisionLab-PatchCore-Screw.ipynb": {
        "title": "PatchCore 特征库缩库消融",
        "accelerator": "T4 / A100 GPU",
        "summary": "Wide ResNet-50-2 局部特征库 + 10%/1% 采样对照，可导入 PaDiM 开发包同图对比。",
    },
    "VisionLab-ZXing-DataMatrix.ipynb": {
        "title": "ZXing-C++ Data Matrix 读码复验",
        "accelerator": "CPU / T4",
        "summary": "48 编码 × 11 退化条件合成读码验证，支持冻结复验与零误读检查。",
    },
}


def get_execution_policy(engine):
    with engine.connect() as db:
        raw = db.scalar(
            select(settings.c.payload).where(settings.c.id == "execution_policy")
        )
    explicit = raw is not None
    policy = ExecutionPolicy.model_validate(raw or {}).model_dump()
    return {
        **policy,
        "explicit": explicit,
        "platform": sys.platform,
    }


def require_gcp_enabled(engine):
    pol = get_execution_policy(engine)
    if not pol["gcp_enabled"]:
        raise HTTPException(
            403,
            "GCP 云端计算当前处于暂缓锁定状态。如需恢复使用，请先在「运行策略」中显式开启 GCP 开关。",
        )


class Grouping(Strict):
    group: str
    baseline: str
    candidate: str
    pair: str = ""


class Experiment(Record):
    source: Literal["csv", "manual"]
    project: str = Field(default="", max_length=64)
    origin: str = Field(default="", max_length=1024)
    observation: str = Field(default="", max_length=8000)
    csv: str | None = Field(default=None, max_length=MAX_BYTES)
    setup: Grouping | None = None


def numeric(text):
    if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text):
        n = float(text)
        if math.isfinite(n) and (n or Decimal(text).is_zero()):
            return Decimal(text)
    raise ValueError("指标列存在空值或无效数值，请检查后再提交")


def read_csv(text):
    if not text or len(text.encode()) > MAX_BYTES:
        raise ValueError("请提供不超过 512 KiB 的 CSV")
    reader = csv.reader(
        io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True
    )
    records = [
        [c.strip() for c in row]
        for row in reader
        if row and (len(row) > 1 or row[0].strip())
    ]
    if len(records) < 2:
        raise ValueError("请提供列名和至少一行数据")
    columns, rows = records[0], records[1:]
    if "" in columns or len(set(columns)) != len(columns):
        raise ValueError("列名不能为空或重复")
    if any(len(row) != len(columns) for row in rows):
        raise ValueError("数据行与表头列数不一致")
    return columns, rows


def groups(columns, rows, setup):
    if not setup:
        return [], rows
    if (
        setup.group not in columns
        or setup.baseline == setup.candidate
        or not setup.baseline
        or not setup.candidate
    ):
        raise ValueError("请指定分组列，并选择两个不同的组")
    i = columns.index(setup.group)
    a, b = (
        [row for row in rows if row[i] == name]
        for name in (setup.baseline, setup.candidate)
    )
    if not a or not b:
        raise ValueError("选中的组没有数据")
    if not setup.pair:
        return a, b
    if setup.pair not in columns or setup.group == setup.pair:
        raise ValueError("配对列与分组列不能相同")
    k = columns.index(setup.pair)
    left, right = ({row[k]: row for row in group} for group in (a, b))
    if (
        "" in left
        or len(left) != len(a)
        or len(right) != len(b)
        or left.keys() != right.keys()
    ):
        raise ValueError("两组的配对标识须非空、组内唯一且逐一对应")
    return a, [right[key] for key in left]


def measure(rule, before, after):
    base = sum(before) / len(before) if before else None
    value = sum(after) / len(after)
    delta = None if base is None else value - base
    change = rule.direction in ("gain", "cap")
    if change and base is None:
        raise ValueError("变化量判据需要基线，请提供基线或选择两组对比")
    if rule.each:
        values = (
            [b - a for a, b in zip(before, after, strict=True)] if change else after
        )
    else:
        values = [delta if change else value]
    passed = None
    failures = 0
    if rule.min is not None or rule.max is not None:
        low = Decimal(str(rule.min)) if rule.min is not None else None
        high = Decimal(str(rule.max)) if rule.max is not None else None
        failures = sum(
            (low is not None and n < low) or (high is not None and n > high)
            for n in values
        )
        passed = failures == 0
    if any(not math.isfinite(float(n)) for n in (base, value, delta) if n is not None):
        raise ValueError("数值超出范围，请调整单位")
    return dict(base=base, value=value, delta=delta, passed=passed, failures=failures)


def summarize(exp):
    metrics = []
    if exp.source == "manual":
        if exp.csv is not None or exp.setup:
            raise ValueError("手动记录不能同时包含 CSV 或分组配置")
        if not (exp.observation.strip() or exp.origin.strip() or exp.rules):
            raise ValueError("请填写实测值，或返回上一步补充资料来源或观察记录")
        for rule in exp.rules:
            if rule.value is None:
                raise ValueError("请填写实测值")
            a = [Decimal(str(rule.base))] if rule.base is not None else []
            metrics.append(measure(rule, a, [Decimal(str(rule.value))]))
        meta = dict(rows=1)
    else:
        columns, rows = read_csv(exp.csv)
        left, right = groups(columns, rows, exp.setup)
        for rule in exp.rules:
            if rule.base is not None or rule.value is not None:
                raise ValueError("CSV 指标只从原始列计算")
            if rule.name not in columns or (
                exp.setup and rule.name in (exp.setup.group, exp.setup.pair)
            ):
                raise ValueError("请为「" + rule.name + "」选择独立的数值列")
            if (
                rule.each
                and rule.direction in ("gain", "cap")
                and not (exp.setup and exp.setup.pair)
            ):
                raise ValueError("逐条判断变化量时需要指定配对列")
            col = columns.index(rule.name)
            metrics.append(
                measure(
                    rule,
                    [numeric(r[col]) for r in left],
                    [numeric(r[col]) for r in right],
                )
            )
        meta = dict(
            rows=len(rows),
            before=len(left),
            after=len(right),
            columns=len(columns),
            checksum=hashlib.sha256(exp.csv.encode()).hexdigest(),
        )
    return dict(
        **meta,
        metrics=[
            {k: float(v) if isinstance(v, Decimal) else v for k, v in m.items()}
            for m in metrics
        ],
    )


def find(db, item):
    result = db.scalar(select(items.c.payload).where(items.c.id == item))
    if result is None or result.get("lifecycle"):
        raise HTTPException(404, "记录不存在或已收起，请在项目库恢复。")
    return result


def history(db, item):
    return sorted(
        db.scalars(select(messages.c.payload).where(messages.c.item == item)),
        key=lambda m: m["created"],
    )


def save(engine, spec):
    study = isinstance(spec, Study)
    data = spec.model_dump(exclude={"csv"})
    data["kind"] = "study" if study else "experiment"
    if study:
        if spec.design and not spec.revision:
            raise HTTPException(422, "实验设计须提交修订并审批")
        if not spec.question.strip() or any(
            r.value is not None or r.base is not None for r in spec.rules
        ):
            raise HTTPException(422, "请填写研究问题，实测数据应记录在参考实验中")
    else:
        try:
            data["result"] = summarize(spec)
        except (ValueError, csv.Error, ArithmeticError) as exc:
            raise HTTPException(422, str(exc)) from exc
    data["revision"] += 1
    data["updated"] = time.time_ns() // 1_000_000
    key = digest([spec.id, data["revision"]])
    try:
        with engine.begin() as db:
            if not study and spec.project:
                owner = find(db, spec.project)
                if owner["kind"] != "study":
                    raise HTTPException(422, "请选择有效的研究项目")
                data["project_revision"] = owner["revision"]
            values = dict(payload=data, revision=data["revision"])
            if spec.revision:
                from .governance import lock_record, check_idle, pending, expire_training

                previous = lock_record(db, spec.id, spec.revision)
                if study:
                    check_idle(db, spec.id)
                    if pending(db, spec.id, spec.revision):
                        raise HTTPException(409, "有待审提案，请先处理。")
                    prior = Study.model_validate(
                        {k: previous[k] for k in Study.model_fields if k in previous}
                    )
                    if spec.token_budget_k and (
                        not prior.token_budget_k
                        or spec.token_budget_k < prior.token_budget_k
                    ):
                        from .governance import record

                        record(
                            db,
                            spec.id,
                            spec.revision,
                            "reduce_budget",
                            key,
                            "applied",
                            previous=prior.token_budget_k,
                            limit=spec.token_budget_k,
                        )
                        prior = prior.model_copy(
                            update={"token_budget_k": spec.token_budget_k}
                        )
                    if prior != spec or previous.get("human_override"):
                        raise HTTPException(
                            409, "任务书变更请提交修订提案，批准后签发新版本。"
                        )
                    expire_training(db, spec.id, spec.revision)
                if previous["kind"] != data["kind"]:
                    raise HTTPException(409, "不能更改记录类型")
                changed = db.execute(
                    items.update()
                    .where(items.c.id == spec.id, items.c.revision == spec.revision)
                    .values(**values)
                )
                if changed.rowcount != 1:
                    raise HTTPException(409, "记录已有新版本，请重新打开")
            else:
                db.execute(items.insert().values(id=spec.id, **values))
            db.execute(revisions.insert().values(id=key, item=spec.id, payload=data))
            if not study and spec.csv is not None:
                db.execute(sources.insert().values(id=key, payload={"csv": spec.csv}))
    except IntegrityError as exc:
        raise HTTPException(409, "此记录已保存，请刷新后查看") from exc
    return data


def router(engine, guard, transport=None, secret_store=None, operations=None):
    from .assistant import model_router
    from .monitor import router as monitor_router
    from .jobs import router as job_router
    from .governance import router as governance_router

    def authorize(x_visionlab: str = Header(default="")):
        guard(x_visionlab)

    api = APIRouter(prefix="/api/research", dependencies=[Depends(authorize)])
    if operations is None:
        operations = {}
    api.include_router(governance_router(engine))
    api.include_router(monitor_router(engine, operations))
    api.include_router(job_router(engine, operations))
    api.include_router(model_router(engine, transport, secret_store, operations))

    @api.get("/loop-examples/{name}")
    def example_run(name: str):
        from .loop import example

        return example(name)

    @api.get("/loop-examples/{name}/report", response_class=Response)
    def example_report(name: str):
        from .loop import brief, example

        return Response(brief(example(name)), media_type="text/plain")

    @api.get("/execution-policy")
    def read_execution_policy():
        return get_execution_policy(engine)

    @api.post("/execution-policy")
    def save_execution_policy(spec: ExecutionPolicy):
        payload = spec.model_dump()
        with engine.begin() as db:
            db.execute(settings.delete().where(settings.c.id == "execution_policy"))
            db.execute(
                settings.insert().values(id="execution_policy", payload=payload)
            )
        return get_execution_policy(engine)

    @api.get("/notebooks")
    def list_notebooks():
        nb_dir = ROOT / "notebooks"
        out = []
        for fname, meta in NOTEBOOK_FILES.items():
            p = nb_dir / fname
            if p.is_file():
                out.append(
                    dict(
                        file=fname,
                        size=p.stat().st_size,
                        **meta,
                    )
                )
        return out

    @api.get("/notebooks/{filename}")
    def download_notebook(filename: str):
        if filename not in NOTEBOOK_FILES:
            raise HTTPException(404, "未找到该 Colab Notebook 模板")
        p = (ROOT / "notebooks" / filename).resolve()
        if not p.is_file() or p.parent != (ROOT / "notebooks").resolve():
            raise HTTPException(404, "Notebook 文件不可用")
        return FileResponse(
            p,
            filename=filename,
            media_type="application/x-ipynb+json",
            headers={"Cache-Control": "no-store"},
        )

    @api.post("/gce/quota")
    def gce_quota():
        require_gcp_enabled(engine)
        from .gce import quota_status

        try:
            return quota_status()
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from exc

    @api.get("")
    def catalog():
        with engine.connect() as db:
            rows = list(db.scalars(select(items.c.payload)))
        active = {r["id"] for r in rows if not r.get("lifecycle")}
        # Hide a temporarily unavailable parent without erasing its stored link.
        return sorted(
            (dict(r, project="", parent_hidden=True)
             if r.get("project") and r["project"] not in active else r
             for r in rows if r["id"] in active),
            key=lambda r: r["updated"], reverse=True,
        )

    @api.get("/inactive")
    def inactive():
        with engine.connect() as db:
            return sorted(
                ({k: r[k] for k in ("id", "name", "kind", "revision", "lifecycle", "moved_at")}
                 for r in db.scalars(select(items.c.payload)) if r.get("lifecycle")),
                key=lambda r: -r["moved_at"],
            )

    @api.post("/studies")
    def study(spec: Study):
        return save(engine, spec)

    @api.post("/experiments")
    def experiment(spec: Experiment):
        return save(engine, spec)

    def move(item, state):
        with engine.begin() as db:
            if db.dialect.name == "sqlite":
                db.execute(items.update().where(items.c.id == item).values(revision=items.c.revision))
            row = db.scalar(select(items.c.payload).where(items.c.id == item).with_for_update())
            if not row:
                raise HTTPException(404, "找不到这条记录")
            if state:
                active_loop = db.scalar(select(loops.c.id).where(loops.c.active == item))
                busy = any(c.get("status") in ("调用中", "待核对") for c in
                           db.scalars(select(ledger.c.payload).where(ledger.c.item == item)))
                running = db.scalar(
                    select(local_runs.c.id).where(local_runs.c.active == item)
                )
                if (
                    running
                    or busy
                    or active_loop
                    or db.scalar(select(cloud_runs.c.id).where(cloud_runs.c.active == item))
                ):
                    raise HTTPException(409, "项目有运行中的任务，请等候结束或先取消。")
                row.update(lifecycle=state, moved_at=time.time_ns() // 1_000_000)
            else:
                row.pop("lifecycle", None)
                row.pop("moved_at", None)
            db.execute(items.update().where(items.c.id == item).values(payload=row))
        return dict(id=item, kind=row["kind"], lifecycle=state,
                    deleted=item if state == "trash" else None)

    @api.delete("/items/{item}")
    @api.post("/items/{item}/delete")
    def trash(item: str):
        return move(item, "trash")

    @api.post("/items/{item}/archive")
    def archive(item: str):
        return move(item, "archive")

    @api.post("/items/{item}/restore")
    def restore(item: str):
        return move(item, "")

    @api.get("/items/{item}/history")
    def timeline(item: str):
        with engine.connect() as db:
            current = find(db, item)
            versions = db.scalars(
                select(revisions.c.payload).where(revisions.c.item == item)
            )
            return dict(
                current=current,
                versions=sorted(versions, key=lambda r: r["revision"], reverse=True),
                messages=history(db, item),
            )

    @api.get("/items/{item}/{version}/source")
    def source(item: str, version: int):
        with engine.connect() as db:
            find(db, item)
            obj = db.scalar(
                select(sources.c.payload).where(sources.c.id == digest([item, version]))
            )
            if not obj:
                raise HTTPException(404, "此版本没有 CSV")
            return Response(
                obj["csv"].encode(),
                media_type="text/csv",
                headers={
                    "Content-Disposition": "attachment; filename=source.csv",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    return api
