"""Study-scoped retrieval, cited plans, local lightweight runner, Colab handoff, and append-only telemetry."""

import csv
import hashlib
import json
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
import httpx

from . import grounding, pipeline, local_worker, governance, holdout, probes, label_check
from .leases import Lease
from . import discovery, literature, wasm, review as charter_review
from .design import Design, EXAMPLE
from .assistant import (
    RECOMMENDED_LIMITS_K,
    RetryConfirmation,
    usage_output,
    validate_retry_permission,
)
from .quota import register, accounting
from .policy import Strict
from .store import ROOT, digest
from .research import (
    NOTEBOOK_FILES,
    local_runs,
    find,
    get_execution_policy,
    ledger,
    study_artifacts,
)


class PlanRequest(Strict):
    revision: int = Field(ge=1)
    packet: str = Field(pattern="^[a-f0-9]{64}$")
    route: str = Field(min_length=1, max_length=128)
    share: bool = False
    limit_k: int | None = Field(default=None, ge=1, le=32)
    retry: RetryConfirmation | None = None


class Upload(Strict):
    revision: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=4_000_000)


class LabelUpload(Upload):
    seq: int = Field(ge=1)


class LocalRunRequest(Strict):
    revision: int = Field(ge=1)
    adapter: str = Field(min_length=1, max_length=500)
    authorize_local: bool = False
    request_id: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{0,64}$")
    plan_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    max_trials: int | None = Field(default=None, ge=1, le=8)
    minutes: int | None = Field(default=None, ge=1, le=60)


ADAPTER_TEMPLATE = '''"""VisionLab minimal experiment adapter template.
Usage (after enabling local Mac switch or on Linux):
  python -m scripts.run_study --adapter adapter.py --project {project} --revision {revision} --out results --allow-local-mac
"""

from visionlab.pipeline import Contract, Variant


def materials():
    return (
        "示例研究问题：比较基线与候选预处理在验证集上的主指标与耗时",
        "开发集选型，留出集一次性复验",
        [dict(name="README.md", text="Baseline vs candidate lightweight experiment.")],
    )


def setup(project, revision):
    contract = Contract(
        project=project,
        revision=revision,
        simulated=True,  # Set False only after replacing the simulated evaluate() and baseline description.
        metric="val_acc",
        direction="max",
        tolerance=0.01,
        cost="latency_ms",
        min_saving=0.1,
        max_trials=2,
    )
    baseline = Variant(
        key="baseline",
        change="原始基线配置",
        hypothesis="建立同分区基线对照",
        config={{"scale": 1.0}},
    )
    candidates = [
        Variant(
            key="cand_norm",
            change="启用输入对比度归一化",
            hypothesis="改善低对比度样本特征可分性",
            config={{"scale": 1.0, "norm": True}},
        ),
        Variant(
            key="cand_weight",
            change="归一化 + 类别重加权",
            hypothesis="在保持主指标的前提下提升弱势类召回",
            config={{"scale": 1.0, "norm": True, "weight": 2.0}},
            bounds={{"weight": [1.0, 4.0]}},
        ),
    ]
    return contract, baseline, candidates, ("dev_split", "holdout_split")


def evaluate(variant, split, emit):
    # Replace with your real training/evaluation loop; call emit(step, total, metrics) periodically.
    is_holdout = split == "holdout_split"
    base_acc = 0.72 if not is_holdout else 0.71
    gain = 0.08 if variant.config.get("norm") else 0.0
    if variant.config.get("weight", 1.0) > 1.0:
        gain += 0.04
    for step in range(1, 6):
        progress = step / 5.0
        emit(
            step,
            5,
            {{
                "loss": round(0.95 - 0.55 * progress - gain, 4),
                "val_acc": round(base_acc + gain * progress, 4),
            }},
        )
    return {{
        "val_acc": round(base_acc + gain, 4),
        "latency_ms": 12.0 if not variant.config.get("norm") else 10.2,
    }}
'''


def _sample_jsonl(project: str, revision: int) -> str:
    contract = pipeline.Contract(
        simulated=True,
        project=project,
        revision=revision,
        metric="val_acc",
        direction="max",
        tolerance=0.01,
        cost="latency_ms",
        min_saving=0.1,
        max_trials=2,
    )
    baseline = pipeline.Variant(
        key="baseline",
        change="原始基线配置",
        hypothesis="建立开发集统一基线",
        config={"norm": False},
    )
    candidate = pipeline.Variant(
        key="contrast_norm",
        change="开启对比度归一化预处理",
        hypothesis="改善低对比度样本召回与整体准确率",
        config={"norm": True},
    )

    def _eval(v, split, emit):
        acc = 0.74 if v.key == "baseline" else 0.84
        lat = 12.0 if v.key == "baseline" else 10.2
        if split == "holdout_split":
            acc -= 0.01
        for step in (1, 2, 3):
            emit(
                step,
                3,
                {
                    "loss": round(0.8 - step * 0.15 - (0.08 if v.key != "baseline" else 0), 4),
                    "val_acc": round(acc - (3 - step) * 0.03, 4),
                },
            )
        return {"val_acc": round(acc, 4), "latency_ms": lat}

    lines = []
    pipeline.drive(
        contract,
        baseline,
        [candidate],
        _eval,
        lines.append,
        splits=("dev_split", "holdout_split"),
    )
    return "".join(lines)


def _colab_cell(item: str, revision: int, gpu: str) -> str:
    if gpu in ("T4", "A100"):
        guard = (
            "import torch, sys\n"
            f'TARGET_GPU = "{gpu}"\n'
            "assert torch.cuda.is_available(), '硬约束拦截：未检测到 CUDA GPU，请在 Colab「代码执行程序 → 更改运行时类型」中切换 GPU！'\n"
            "gpu_name = torch.cuda.get_device_name(0)\n"
            "print('Detected GPU:', gpu_name)\n"
            "assert TARGET_GPU in gpu_name.upper(), f'硬约束拦截：当前设备为 {gpu_name}，策略要求 {TARGET_GPU} GPU！'\n"
        )
    else:
        guard = "print('当前 Colab 策略：CPU 运行模式')\n"
    return (
        "# VisionLab Google Colab 受控实验执行单元\n"
        + guard
        + "\n"
        + "!git clone --depth 1 <你的 VisionLab 或项目仓库地址> visionlab_work || true\n"
        + "%cd visionlab_work\n"
        + "!python -m pip install -q -r requirements.txt -r validation/requirements.txt\n\n"
        + "!python -m scripts.run_study \\\n"
        + "  --adapter validation/digits.py \\\n"
        + f"  --project {item} \\\n"
        + f"  --revision {revision} \\\n"
        + "  --out results\n\n"
        + "# 自动打包并下载本次运行的 JSONL 日志，上传至本机 VisionLab「实时大屏」\n"
        + "import glob\n"
        + "from google.colab import files\n"
        + "traces = sorted(glob.glob('results/*/*.jsonl'))\n"
        + "assert traces, '未找到运行日志 JSONL'\n"
        + "print('导出日志:', traces[-1])\n"
        + "files.download(traces[-1])\n"
    )


def router(engine, model_access):
    api = APIRouter(prefix="/items/{item}/studio")
    a = study_artifacts
    review_changed = threading.Condition()

    def study(db, item, revision):
        r = find(db, item)
        if r["kind"] != "study" or r["revision"] != revision:
            raise HTTPException(409, "请打开当前研究项目版本")
        return r

    def read(db, item, revision, key):
        return db.scalar(
            select(a.c.payload).where(
                a.c.id == key, a.c.item == item, a.c.revision == revision
            )
        )

    def add(db, item, revision, key, kind, payload):
        db.execute(
            a.insert().values(
                id=key, item=item, revision=revision, kind=kind, payload=payload
            )
        )

    def upsert_trace(item: str, revision: int, text: str, *, local=None):
        trace = pipeline.parse(text)
        c = trace["contract"]
        if c["project"] != item or c["revision"] != revision:
            raise HTTPException(409, "日志来自其他项目或版本")
        key = digest(["trace", item, revision, trace["run"]])
        origin = "模拟示例" if c.get("simulated") else ("本机运行" if local else "用户导入")
        trace["origin"] = origin
        norm = text.rstrip("\r\n") + "\n"
        with engine.begin() as db:
            if local:
                token, owner = local
                charter = governance.lock_record(db, item, revision)
                job = active_run(db, item, revision, token)
                owner.guard(db)
                if not job["trace_id"]:
                    job["trace_id"] = key
                    db.execute(local_runs.update().where(local_runs.c.id == token).values(payload=job))
                elif job["trace_id"] != key:
                    raise HTTPException(409, "回执与原作业不符")
            else:
                charter = study(db, item, revision)
            if c.get("design") or (local and charter.get("design")):
                from .acceptance import compile_rules
                contract = pipeline.Contract.model_validate(c)
                signed = Design.model_validate(charter["design"]) if charter.get("design") else None
                if (contract.design != signed or
                        compile_rules(charter["rules"], contract) != contract.checks):
                    raise HTTPException(409, "日志的实验设计或验收约束与已签发版本不符。")
            prev = read(db, item, revision, key)
            if prev:
                if prev.get("origin", "模拟示例" if c.get("simulated") else "用户导入") != origin:
                    raise HTTPException(409, "不可覆盖其他来源的运行。")
                if prev["text"] == norm:
                    return dict(id=key, **trace)
                if prev["status"] != "进行中" or not norm.startswith(prev["text"]):
                    raise HTTPException(409, "历史记录不可改写，请另建运行")
            record = dict(
                id=key,
                created=time.time(),
                run=trace["run"], origin=origin,
                status=trace["status"],
                can_pivot=bool(origin == "本机运行" and c.get("design")
                               and trace["stop_reason"] == "falsified" and not trace["outcome"]
                               and not c.get("human_override")),
                seq=trace["seq"],
                text=norm,
            )
            if prev:
                updated = db.execute(
                    a.update()
                    .where(a.c.id == key, a.c.seq == prev["seq"])
                    .values(payload=record, seq=trace["seq"])
                )
                if not updated.rowcount:
                    raise HTTPException(409, "日志已有新版本")
            else:
                db.execute(
                    a.insert().values(
                        id=key,
                        item=item,
                        revision=revision,
                        kind="trace",
                        seq=trace["seq"],
                        payload=record,
                    )
                )
        return dict(id=key, **trace)

    @api.post("/retrieve")
    def retrieve(item: str, spec: grounding.Search):
        with engine.connect() as db:
            r = study(db, item, spec.revision)
        try:
            context = grounding.retrieve(r, spec)
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) and len(str(exc)) <= 120 else ""
            raise HTTPException(
                422,
                detail or "无法取得有效资料。请检查公开仓库、网络或上传脱敏文本。",
            ) from None
        key = digest(["context", item, context])
        record = dict(id=key, created=time.time(), **context)
        try:
            with engine.begin() as db:
                study(db, item, spec.revision)
                add(db, item, spec.revision, key, "context", record)
        except IntegrityError:
            with engine.connect() as db:
                return read(db, item, spec.revision, key)
        return record

    @api.post("/papers")
    def save_paper(item: str, spec: literature.Paper):
        content = spec.model_dump()
        key = digest(["paper", item, content])
        record = dict(id=key, created=time.time(), **content)
        with engine.begin() as db:
            row = governance.lock_record(db, item, spec.revision)
            if row["kind"] != "study":
                raise HTTPException(422, "请选择研究任务书")
            if existing := read(db, item, spec.revision, key):
                return existing
            add(db, item, spec.revision, key, "paper", record)
        return record

    def prior_rejections(db, item, row):
        from .research import revisions

        history = []
        signed = row.get("design") or {}
        original_sha = signed.get("adapter_sha256")
        revision = row["revision"]
        # Follow only approved parent links. Do not scan unrelated runs.
        while parent := (signed.get("discovery") or {}).get("trace"):
            previous = db.execute(
                select(a.c.revision, a.c.payload).where(
                    a.c.item == item,
                    a.c.id == parent,
                    a.c.kind == "trace",
                    a.c.revision < revision,
                )
            ).first()
            if not previous or len(history) >= 80:
                raise HTTPException(409, "开发反例链不完整或过长，请人工复核")
            revision = previous.revision
            old = db.scalar(
                select(revisions.c.payload).where(
                    revisions.c.item == item, revisions.c.id == digest([item, revision])
                )
            )
            if not old:
                raise HTTPException(409, "反例缺少已签发的历史版本")
            try:
                evidence = discovery.counterexamples(
                    previous.payload, old, original_sha
                )
            except ValueError:
                raise HTTPException(409, "历史开发反例不符合当前证据约束") from None
            for e in evidence.values():
                history.append(
                    dict(
                        revision=revision,
                        parameter=e["parameter"],
                        value=e["value"],
                        mechanism=e["mechanism"],
                    )
                )
            signed = old["design"]
        return history

    @api.post("/hypotheses")
    def hypotheses(item: str, spec: discovery.Request):
        revision = spec.revision
        with engine.connect() as db:
            row = study(db, item, revision)
            context = read(db, item, revision, spec.packet)
            trace = read(db, item, revision, spec.trace) if spec.trace else None
            ideas = read(db, item, revision, spec.idea_id) if spec.idea_id else None
            papers = []
            for paper_id in spec.paper_ids:
                p = db.scalar(
                    select(a.c.payload).where(
                        a.c.item == item,
                        a.c.revision == revision,
                        a.c.id == paper_id,
                        a.c.kind == "paper",
                    )
                )
                if not p:
                    raise HTTPException(422, "论文摘录不属于当前研究版本")
                papers.append(p)
            prior = prior_rejections(db, item, row) if spec.trace else []
        system, skill = literature.skill(spec, discovery.SYSTEM)
        try:
            prompt, sha = discovery.prepare(
                spec,
                row,
                context,
                trace,
                get_execution_policy(engine),
                ideas,
                papers,
                prior,
            )
        except ValidationError:
            raise HTTPException(422, "请检查适配器、量纲和证据格式") from None
        except (ValueError, TypeError, RecursionError, OverflowError) as exc:
            raise HTTPException(422, str(exc)[:300]) from None
        key = digest(
            [
                "hypotheses-v2",
                skill["sha256"],
                spec.paper_ids,
                item,
                revision,
                spec.packet,
                spec.trace,
                spec.route,
                sha,
                spec.mode,
                spec.idea_id,
                prompt,
            ]
        )
        fingerprint = digest([key, row, system, spec.limit_k])
        if not spec.share:
            return dict(
                prompt=prompt,
                system=system,
                skill=skill,
                fingerprint=fingerprint,
                adapter_sha256=sha,
            )
        if spec.fingerprint != fingerprint:
            raise HTTPException(409, "未预览或授权范围已变化，请重新核对")
        with engine.connect() as db:
            if existing := read(db, item, revision, key):
                return existing
        model_access(spec.route, None, None)
        entry = dict(
            id=key,
            message=key,
            role="main",
            skill="visionlab-research@" + skill["version"],
            skill_hash=skill["sha256"],
            packet=spec.packet,
            status="调用中",
            started=time.time_ns() // 1000000,
            reason="审查研究任务书"
            if spec.mode == "review"
            else "提出竞争假设与最小对照",
            model="main",
            usage={},
            input_hash=digest(prompt),
            intent_hash=digest(["hypotheses", item, prompt]),
            limit_k=spec.limit_k,
            operation="charter-review" if spec.mode == "review" else "hypotheses",
        )
        try:
            with engine.begin() as db:
                lease = register(db, item, revision, entry, prompt, system)
        except IntegrityError:
            raise HTTPException(409, "请求已登记，请先核对账本，未再次发送") from None
        with accounting(engine, lease, entry) as settle:
            try:
                response = model_access(
                    spec.route, prompt, system, limit_k=spec.limit_k
                )
            except HTTPException as exc:
                entry.update(
                    status="失败",
                    usage=getattr(exc, "usage", {}) or {},
                    error=str(exc.detail),
                    error_code=getattr(exc, "error_code", "provider_error"),
                )
                raise
            entry.update(
                model=response["model"],
                usage=response["usage"],
                connection=response["connection"],
            )
            try:
                result = discovery.compile_answer(
                    response["reply"], spec, prompt, sha, entry["model"], skill
                )
            except (ValueError, TypeError, RecursionError, OverflowError):
                msg = "返回格式、证据原文、预测或参数范围未通过检查，未创建实验。请核对账本和资料。"
                entry.update(status="失败", error=msg, error_code="hypothesis_invalid")
                raise HTTPException(422, msg) from None
            record = dict(
                id=key,
                revision=revision,
                packet=spec.packet,
                trace=spec.trace,
                skill=skill,
                paper_ids=spec.paper_ids,
                model=entry["model"],
                created=time.time(),
                usage=entry["usage"],
                snapshot=digest(row),
                **result,
            )
            with engine.begin() as db:
                study(db, item, revision)
                add(db, item, revision, key, "hypothesis", record)
                entry.update(
                    status="完成",
                    outcome="等待补证" if "pause" in result else "待研究者核对",
                )
                settle(db)
            return record

    @api.post("/plan")
    def plan(item: str, spec: PlanRequest):
        if not spec.share:
            raise HTTPException(403, "需要授权发送预览中的片段")
        revision = spec.revision
        canonical_key = digest(["plan-v04", item, spec.packet, spec.route])
        retry_spec = spec.retry
        is_retry = retry_spec is not None
        retry_attempt = 0

        with engine.connect() as db:
            study(db, item, revision)
            context = read(db, item, revision, spec.packet)
            if not context or not context.get("excerpts"):
                raise HTTPException(422, "未检索到可引用的片段，请补充资料")
            existing = read(db, item, revision, canonical_key)
            if existing:
                return existing
            if is_retry:
                failed, retry_attempt = validate_retry_permission(
                    db,
                    item,
                    revision,
                    retry_spec,
                    expected_skill_prefix="project-plan@",
                    expected_packet=spec.packet,
                )
                if failed.get("message") != canonical_key:
                    raise HTTPException(403, "计划重试只能使用原证据和原模型路由。")

        model_access(spec.route, None, None)
        prompt = grounding.prompt(context)
        if grounding.SECRET.search(prompt):
            raise HTTPException(422, "研究问题或证据含疑似敏感数据，请先脱敏")

        plan_limit_resolver = getattr(model_access, "plan_limit_k", None)
        requested_limit_k = (
            retry_spec.override_limit_k
            if is_retry and retry_spec.override_limit_k is not None
            else spec.limit_k
        )
        effective_limit_k = (
            plan_limit_resolver(requested_limit_k)
            if callable(plan_limit_resolver)
            else (requested_limit_k or RECOMMENDED_LIMITS_K["plan"])
        )

        call_key = (
            digest(["retry", retry_spec.failed_call_id, retry_attempt])
            if is_retry
            else canonical_key
        )
        entry = dict(
            id=call_key,
            role="main",
            message=canonical_key,
            packet=spec.packet,
            skill="project-plan@0.4",
            status="调用中",
            started=time.time_ns() // 1000000,
            reason=(
                f"二次确认重试生成研究计划（第 {retry_attempt} 次重试）"
                if is_retry
                else "根据项目证据制定研究计划"
            ),
            model="main",
            input_hash=digest(prompt),
            intent_hash=digest(["plan", item, prompt]),
            usage={},
            limit_k=effective_limit_k,
            is_retry=is_retry, attempt=retry_attempt, operation="plan",
            retry_of=retry_spec.failed_call_id if is_retry else "",
            confirmed_reason=retry_spec.confirmed_reason if is_retry else "",
            excluded_from_quota=is_retry,
        )
        try:
            with engine.begin() as db:
                lease = register(db, item, revision, entry, prompt, grounding.SYSTEM)
        except IntegrityError:
            raise HTTPException(
                409,
                "该请求已登记，请检查调用账本。系统不会自动重发；如上次失败，请在确认失败原因与超额风险后发起二次确认重试。",
            ) from None

        with accounting(engine, lease, entry) as settle:
            try:
                response = model_access(
                    spec.route,
                    prompt,
                    grounding.SYSTEM,
                    limit_k=effective_limit_k,
                )
                entry.update(
                    model=response["model"],
                    usage=response["usage"],
                    connection=response["connection"],
                )
                raw_reply = response["reply"].strip()
                if raw_reply.startswith("```"):
                    raw_reply = (
                        raw_reply.removeprefix("```json")
                        .removeprefix("```")
                        .removesuffix("```")
                        .strip()
                    )
                body = grounding.ResearchPlan.model_validate_json(
                    raw_reply
                ).validate_sources(context)
                record = dict(
                    id=canonical_key,
                    created=time.time(),
                    packet=spec.packet,
                    plan=body,
                    model=response["model"],
                    usage=entry["usage"],
                    limit_k=effective_limit_k,
                    is_retry=is_retry,
                    retry_of=retry_spec.failed_call_id if is_retry else "",
                    revision=revision,
                    hash=digest([item, context["id"], body]),
                )
                with engine.begin() as db:
                    study(db, item, revision)
                    add(db, item, revision, canonical_key, "plan", record)
                    entry.update(status="完成", outcome="已校验引用编号，建议仍需实验验证")
                    settle(db)
                return record
            except Exception as exc:
                usage = getattr(exc, "usage", entry["usage"]) or {}
                out_tok = usage_output(usage)
                cap = effective_limit_k * 1000
                if isinstance(exc, HTTPException):
                    err_msg = str(exc.detail)
                    err_code = getattr(exc, "error_code", "provider_error")
                elif out_tok >= max(1, cap - 32):
                    err_code = "output_limit_reached"
                    err_msg = (
                        f"达到推理+输出合并额度上限（{effective_limit_k} k tokens，实际输出 {out_tok} tokens），"
                        "模型计划 JSON 被截断。建议提高本次额度后进行二次确认重试。"
                    )
                elif isinstance(exc, ValidationError):
                    err_code = "plan_schema_invalid"
                    err_msg = "模型未返回符合三阶段协议的完整 JSON 计划，未创建实验。"
                elif isinstance(exc, ValueError):
                    err_code = "citation_invalid"
                    err_msg = f"证据引用校验未通过：{exc}"
                else:
                    err_code = "plan_validation_failed"
                    err_msg = "模型或证据校验失败"
                entry.update(
                    status="失败",
                    usage=usage,
                    error=err_msg,
                    error_code=err_code,
                )
                if isinstance(exc, HTTPException):
                    raise
                raise HTTPException(422, err_msg) from None

    @api.get("")
    def history(item: str, revision: int):
        with engine.connect() as db:
            row=study(db, item, revision)
            rows = db.execute(
                select(a.c.kind, a.c.payload).where(
                    a.c.item == item, a.c.revision == revision
                )
            )
            data = {"context": [], "plan": [], "trace": [], "hypothesis": [], "paper": []}
            for k, r in rows:
                if k not in data:
                    continue
                if k == "context":
                    if questions:=charter_review.evidence_questions(row,r):
                        r=dict(r, review_questions=questions)
                if k == "trace":
                    if "origin" not in r and "原始基线配置" in r.get("text", ""):
                        parsed = pipeline.parse(r["text"])
                        if parsed["contract"]["simulated"]:
                            r = dict(r, origin="模拟示例", status=parsed["status"])
                    r = {**{i: r[i] for i in ("id", "created", "run", "status", "seq")},
                         "can_pivot": r.get("can_pivot", False),
                         "origin": r.get("origin", "历史记录，来源未核实")}
                data[k].append(r)
            ledger_rows = list(
                db.execute(
                    select(ledger.c.id, ledger.c.payload).where(
                        ledger.c.item == item, ledger.c.revision == revision
                    )
                )
            )
        retried_ok = {
            p.get("retry_of")
            for _, p in ledger_rows
            if p.get("retry_of")
        }
        failed_plans = []
        for row_id, p in ledger_rows:
            if (p.get("skill") or "").startswith("project-plan@") and p.get("status") == "失败":
                failed_plans.append(
                    dict(
                        id=row_id,
                        packet=p.get("packet", ""),
                        message=p.get("message", ""),
                        model=p.get("model", ""),
                        connection=p.get("connection", ""),
                        error=p.get("error", "模型或证据校验失败"),
                        error_code=p.get("error_code", "plan_validation_failed"),
                        usage=p.get("usage", {}),
                        limit_k=p.get("limit_k"), input_reserve=p.get("input_reserve"),
                        duration=p.get("duration"),
                        started=p.get("started", 0),
                        is_retry=bool(p.get("is_retry")),
                        retry_of=p.get("retry_of", ""),
                        resolved=row_id in retried_ok,
                    )
                )
        failed_plans.sort(key=lambda x: -x["started"])
        local_job = run_local_status(item, revision)
        return {
            **{k: sorted(v, key=lambda x: -x["created"]) for k, v in data.items()},
            "failed_plans": failed_plans,
            "local_job": local_job if local_job["status"] != "idle" else None,
        }

    @api.post("/trace")
    def ingest(item: str, spec: Upload):
        with engine.connect() as db:
            study(db, item, spec.revision)
        try:
            saved = upsert_trace(item, spec.revision, spec.text)
            # Use the same override and verification metadata as a refreshed view.
            return trace(item, saved["id"], spec.revision)
        except HTTPException:
            raise
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            msg = str(exc).strip()
            detail = (
                f"日志不符合协议：{msg}"
                if msg and len(msg) <= 220
                else "日志结构、步序、指标、配置或分区不符合协议"
            )
            raise HTTPException(422, detail) from None
        except IntegrityError:
            raise HTTPException(409, "日志已被并发写入，请刷新") from None

    @api.post("/trace/{key}/labels")
    def verify_labels(item: str, key: str, spec: LabelUpload):
        proof_id = label_check.check_id(key)
        with engine.begin() as db:
            governance.lock_record(db, item, spec.revision)
            r = read(db, item, spec.revision, key)
            if not r or "text" not in r or r["seq"] != spec.seq:
                raise HTTPException(409, "运行不存在或已更新，请重新选择")
            try:
                result = label_check.recompute(r, pipeline.parse(r["text"]), spec.text)
            except (ValueError, csv.Error) as exc:
                raise HTTPException(422, str(exc)[:240]) from None
            existing = read(db, item, spec.revision, proof_id)
            if existing:
                if existing != result:
                    raise HTTPException(409, "已复算的证据不可覆盖")
                return existing
            add(db, item, spec.revision, proof_id, "label_check", result)
            governance.record(
                db, item, spec.revision, "labels", key, "completed",
                fingerprint=digest(result), samples=result["samples"],
            )
            return result

    @api.get("/trace/{key}")
    def trace(item: str, key: str, revision: int):
        with engine.connect() as db:
            charter = study(db, item, revision)
            r = read(db, item, revision, key)
            if not r or "text" not in r:
                raise HTTPException(404, "没有对应的实验日志")
            proof = read(db, item, revision, label_check.check_id(key))
        parsed = pipeline.parse(r["text"])
        if label_check.matches(proof, r):
            parsed["label_check"] = proof
        origin = "模拟示例" if parsed["contract"]["simulated"] else r.get("origin", "历史记录，来源未核实")
        if charter.get("human_override") and not parsed["contract"]["simulated"]:
            parsed["human_override"] = True
            if parsed.get("conclusion"):
                parsed["conclusion"] = "存在人工覆写，结果仅供参考。"
            if parsed["outcome"]:
                parsed.update(
                    status="人工覆写",
                    stop_reason="human_override",
                    outcome=dict(
                        parsed["outcome"],
                        stop_reason="human_override",
                        summary="人工覆写，仅供参考，不能判定通过独立复验。",
                    ),
                )
        return dict(id=key, origin=origin, **parsed)

    @api.get("/templates/jsonl")
    def template_jsonl(item: str, revision: int):
        with engine.connect() as db:
            study(db, item, revision)
        body = _sample_jsonl(item, revision)
        return Response(
            body.encode("utf-8"),
            media_type="application/x-ndjson",
            headers={
                "Content-Disposition": f"attachment; filename=visionlab-sample-{item[:12]}-v{revision}.jsonl",
                "Cache-Control": "no-store",
            },
        )

    @api.get("/templates/adapter")
    def template_adapter(item: str, revision: int, packet: str = ""):
        from .preflight import draft

        with engine.connect() as db:
            charter = study(db, item, revision)
            context = read(db, item, revision, packet) if packet else None
            if packet and (not context or "excerpts" not in context):
                raise HTTPException(409, "请选择当前版本的证据包")
        body = (
            draft(charter, context)
            if packet
            else ADAPTER_TEMPLATE.format(project=item, revision=revision)
        )
        return Response(
            body.encode("utf-8"),
            media_type="text/x-python",
            headers={
                "Content-Disposition": f"attachment; filename=adapter-{item[:12]}.py",
                "Cache-Control": "no-store",
            },
        )

    @api.get("/colab")
    def colab_handoff(item: str, revision: int):
        with engine.connect() as db:
            study(db, item, revision)
        pol = get_execution_policy(engine)
        nb_dir = ROOT / "notebooks"
        notebooks = [
            dict(file=fname, **meta)
            for fname, meta in NOTEBOOK_FILES.items()
            if (nb_dir / fname).is_file()
        ]
        return dict(
            enabled=pol["colab_enabled"],
            gpu=pol["colab_gpu"],
            notebooks=notebooks,
            cell=_colab_cell(item, revision, pol["colab_gpu"]) if pol["colab_enabled"] else "",
            note=(
                f"当前已授权 Google Colab {pol['colab_gpu']} 运行策略（含硬性设备断言）。"
                if pol["colab_enabled"]
                else "Google Colab GPU 策略当前为锁定状态，请先在运行策略开关中开启并选择 T4 / A100 / CPU。"
            ),
        )

    def active_run(db, item, revision, token):
        job = db.scalar(select(local_runs.c.payload).where(
            local_runs.c.id == token, local_runs.c.active == item,
            local_runs.c.item == item, local_runs.c.revision == revision,
        ).with_for_update())
        if not job or job["status"] != "running":
            raise HTTPException(409, "作业已失效")
        return job

    def run_view(db, job):
        if job["status"] == "running" and not Lease("local", job["id"]).live(db):
            # SQLite may observe a completion committed between these two reads.
            # Release and the terminal payload are written in one transaction.
            current = db.scalar(select(local_runs.c.payload).where(local_runs.c.id == job["id"]))
            if current and current["status"] != "running":
                return current
            return dict(job, status="uncertain", error="原进程心跳中断，保留回执，未自动重跑。")
        return job

    def save_review(db, item, revision, job, review, actor):
        if review["state"] != "rejected":
            governance.require_execution(db, item, revision, local=True)
        job["review"] = review
        db.execute(local_runs.update().where(local_runs.c.id == job["id"]).values(payload=job))
        governance.record(
            db, item, revision, "verify", job["id"], review["state"],
            actor=actor, trace_id=job["trace_id"], fingerprint=review["fingerprint"],
            candidate=review["candidate"], reason=review.get("reason", ""),
        )

    @api.post("/run-local/{token}/decision")
    def decide_verify(item: str, token: str, spec: governance.BoundDecision):
        reason = spec.reason.strip()
        if not reason:
            raise HTTPException(422, "请填写复验审批理由")
        with engine.begin() as db:
            governance.lock_record(db, item, spec.revision)
            job = active_run(db, item, spec.revision, token)
            review = job.get("review", {})
            if (
                review.get("state") != "pending" or review["fingerprint"] != spec.fingerprint
                or not Lease("local", token).live(db) or time.time() >= job["deadline"]
            ):
                raise HTTPException(409, "复验申请已失效，请刷新运行状态")
            if spec.action == "approve":
                trace = read(db, item, spec.revision, job["trace_id"])
                if not trace or digest([token, job["request_hash"], trace["text"], review["candidate"]]) != spec.fingerprint:
                    raise HTTPException(409, "冻结证据已变化，未放行复验")
            state = "approved" if spec.action == "approve" else "rejected"
            save_review(db, item, spec.revision, job, dict(review, state=state, reason=reason), "local_user")
        with review_changed:
            review_changed.notify_all()
        return job

    @api.post("/run-local", status_code=202)
    def run_local(item: str, spec: LocalRunRequest):
        pol = get_execution_policy(engine)
        if not spec.authorize_local:
            raise HTTPException(403, "启动本机轻量实验前必须明确勾选本地执行授权。")
        if sys.platform != "linux" and not (pol["allow_local_mac"] and sys.platform == "darwin"):
            raise HTTPException(
                403,
                "硬约束拦截：当前未开启 Mac 本地轻量执行开关。请在「运行策略」中显式开启后再运行。",
            )
        with engine.connect() as db:
            charter = governance.require_execution(db, item, spec.revision, local=True)
            plan_hash = ""
            if spec.plan_id:
                record = read(db, item, spec.revision, spec.plan_id)
                if not record or "plan" not in record:
                    raise HTTPException(409, "关联计划不存在或版本错误。")
                plan_hash = record["hash"]
        raw_path = spec.adapter.strip()
        candidate_path = (
            (ROOT / raw_path).resolve()
            if raw_path in ("validation/digits.py", EXAMPLE, discovery.EXAMPLE, wasm.EXAMPLE)
            else Path(raw_path).expanduser().resolve()
        )
        design = charter.get("design")
        isolated = bool((design or {}).get("wasm_runtime"))
        suffix = ".wat" if isolated else ".py"
        if not candidate_path.is_file() or candidate_path.suffix != suffix:
            raise HTTPException(422, "请提供与签发设计匹配的已审阅文件（" + suffix + "）。")
        if isolated and candidate_path.stat().st_size > wasm.MAX_SOURCE:
            raise HTTPException(422, "WebAssembly 文本超出 16 KiB 限制。")
        if charter.get("requirements") or isolated:
            if not design:
                raise HTTPException(409, "已明确执行条件，请先签发匹配的实验设计。")
            signed = Design.model_validate(design)
            try:
                charter_review.enforce(charter, space=signed.space, spec=signed, policy=pol)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        if not design and candidate_path in {(ROOT / p).resolve() for p in (EXAMPLE, discovery.EXAMPLE)}:
            raise HTTPException(409, "请先在任务书审查中生成并批准实验设计。")
        if design and ((spec.max_trials or 0)>design["trials"] or (spec.minutes or 0)>design["minutes"]):
            raise HTTPException(409, "超出已签发的实验设计预算。")
        max_trials = spec.max_trials or (design or {}).get("trials") or pol["local_mac_max_trials"]
        if max_trials > pol["local_mac_max_trials"]:
            raise HTTPException(
                422,
                f"候选轮次上限 ({max_trials}) 超出本机轻量策略约束（≤ {pol['local_mac_max_trials']}）。",
            )
        max_minutes = spec.minutes or (design or {}).get("minutes") or pol["local_mac_max_minutes"]
        if max_minutes > pol["local_mac_max_minutes"]:
            raise HTTPException(
                422,
                f"时限 ({max_minutes} 分钟) 超出本机轻量策略约束（≤ {pol['local_mac_max_minutes']} 分钟）。",
            )
        run_token = digest([item, spec.revision, spec.request_id or uuid.uuid4().hex])
        adapter_sha = hashlib.sha256(candidate_path.read_bytes()).hexdigest()
        if design and adapter_sha != design["adapter_sha256"]:
            raise HTTPException(409, "脚本与已批准的实验设计不符，请重新审查。")
        request_hash = digest(
            [spec.model_dump(), adapter_sha, plan_hash, max_trials, max_minutes]
        )
        lease = Lease("local", run_token)
        job_state = dict(
            id=run_token,
            request_hash=request_hash,
            status="running",
            adapter=str(candidate_path.name),
            backend="wasmtime" if isolated else "trusted-python",
            adapter_sha256=adapter_sha,
            started=time.time(),
            ended=None,
            trace_id="",
            error="",
            platform=sys.platform,
            deadline=time.time() + max_minutes * 60,
        )
        try:
            with engine.begin() as db:
                governance.lock_record(db, item, spec.revision)
                prior = db.scalar(select(local_runs.c.payload).where(local_runs.c.id == run_token))
                if prior:
                    if prior["request_hash"] != request_hash:
                        raise HTTPException(409, "本次授权编号已用于不同的脚本或运行条件。")
                    return run_view(db, prior)
                lease.acquire(db)
                charter = governance.require_execution(db, item, spec.revision, local=True)
                db.execute(
                    local_runs.insert().values(
                        id=run_token,
                        item=item,
                        revision=spec.revision,
                        active=item,
                        payload=job_state,
                    )
                )
                governance.record(
                    db,
                    item,
                    spec.revision,
                    "execute",
                    run_token,
                    "authorized",
                    adapter_sha256=adapter_sha,
                    trials=max_trials,
                    minutes=max_minutes,
                    mode=charter.get("governance_mode", "supervised"),
                    plan=plan_hash,
                )
        except IntegrityError:
            raise HTTPException(409, "已有本地作业或待核对作业，未再次执行。") from None

        def finish():
            with engine.begin() as db:
                row = governance.lock_record(db, item, spec.revision)
                if not lease.release(db):
                    return  # A manual reconciliation already fenced out this worker.
                current = active_run(db, item, spec.revision, run_token)
                if "review" in current:
                    review = current["review"]
                    if review["state"] == "pending":
                        review["state"] = "expired"
                    job_state["review"] = review
                if "probe" in job_state:
                    governance.propose_finding(db, item, row, job_state)
                db.execute(
                    local_runs.update()
                    .where(local_runs.c.id == run_token, local_runs.c.active == item)
                    .values(active=None, payload=job_state)
                )
                governance.record(
                    db, item, spec.revision, "execute", run_token,
                    job_state["status"], actor="worker", trace_id=job_state["trace_id"],
                )

        def recheck():
            if time.time() >= job_state["deadline"]:
                raise TimeoutError("已到原作业时限，未放行新动作。")
            with engine.connect() as db:
                lease.guard(db)
                governance.require_execution(db, item, spec.revision, local=True)
            if sys.platform == "darwin" and not get_execution_policy(engine)["allow_local_mac"]:
                raise ValueError("本机执行开关已关闭")

        def checkpoint(stage, candidate, deadline):
            recheck()
            with engine.connect() as db:
                trace = read(db, item, spec.revision, job_state["trace_id"])
                contract = json.loads(trace["text"].split("\n", 1)[0])["contract"]
                manifest = contract.get("manifest")
                if stage == "baseline":
                    if not contract.get("simulated"):
                        try:
                            charter_review.validate_manifest(charter.get("requirements"), manifest)
                            holdout.check_history(db, item, trace["id"], manifest)
                        except ValueError:
                            job_state["history_blocked"] = True
                            raise
                    return
            if contract.get("simulated"):
                return
            development = pipeline.parse(trace["text"])
            probes.check_development(development, trace["text"], candidate)
            metric = contract["metric"]
            automatic = charter.get("governance_mode") == "autonomous" and bool(manifest)
            review = dict(
                state="approved" if automatic else "pending",
                candidate=candidate,
                samples=len(manifest["held"]["ids"]) if manifest else None,
                metric=metric,
                scores=[
                    [row["variant"]["key"], row["metrics"][metric]]
                    for row in development["rounds"]
                ],
                fingerprint=digest([run_token, request_hash, trace["text"], candidate]),
                reason="任务书预授权" if automatic else "",
            )
            with engine.begin() as db:
                governance.lock_record(db, item, spec.revision)
                current = active_run(db, item, spec.revision, run_token)
                lease.guard(db)
                save_review(db, item, spec.revision, current, review, "worker")
            while review["state"] == "pending":
                remaining = min(deadline - time.monotonic(), job_state["deadline"] - time.time())
                if remaining <= 0:
                    raise TimeoutError("等待复验审批超时，未放行封存集")
                with review_changed:
                    review_changed.wait(timeout=min(remaining, 0.4))
                with engine.connect() as db:
                    current = active_run(db, item, spec.revision, run_token)
                    lease.guard(db)
                    review = current["review"]
            if review["state"] != "approved":
                raise ValueError("已驳回复验，保留开发集结果，未放行封存集")
            recheck()

        def worker():
            def publish(text):
                saved = upsert_trace(item, spec.revision, text, local=(run_token, lease))
                job_state["trace_id"] = saved["id"]

            try:
                with lease.heartbeat(engine):
                    recheck()
                    local_worker.run(
                        dict(
                            path=str(candidate_path),
                            sha=adapter_sha,
                            revision=spec.revision,
                            item=item,
                            trials=max_trials,
                            seconds=max(1, int(job_state["deadline"] - time.time())),
                            plan_hash=plan_hash,
                            rules=charter["rules"],
                            design=design,
                            human_override=charter.get("human_override", False),
                        ),
                        publish,
                        checkpoint=checkpoint,
                    )
                final = dict(status="completed", ended=time.time())
            except Exception as exc:
                if isinstance(exc, probes.Blocked):
                    job_state["probe"] = exc.finding
                detail = str(exc)[:240]
                if job_state["trace_id"]:
                    try:
                        with engine.connect() as db:
                            prior = read(db, item, spec.revision, job_state["trace_id"])
                        if prior and prior["status"] == "进行中":
                            end = pipeline.Event(
                                run=prior["run"], seq=prior["seq"] + 1, at=time.time(),
                                phase="error", kind="end", timed_out=isinstance(exc, TimeoutError),
                                note="运行中断，未生成结论 · " + type(exc).__name__,
                            )
                            publish(prior["text"] + end.model_dump_json(exclude_defaults=True) + "\n")
                    except Exception:
                        detail += "。末条回执写入失败，保留上次快照。"
                final = dict(status="failed", ended=time.time(), error=detail)

            job_state.update(final)
            finish()

        try:
            threading.Thread(target=worker, daemon=True).start()
        except RuntimeError:
            job_state.update(status="failed", ended=time.time(), error="无法启动工作线程")
            finish()
            raise HTTPException(503, job_state["error"]) from None
        return run_local_status(item, spec.revision)

    @api.post("/run-local/{token}/reconcile")
    def reconcile(
        item: str, token: str, revision: int, confirmed_stopped: bool = False
    ):
        if not confirmed_stopped:
            raise HTTPException(403, "需先确认原进程已停止。")
        with engine.begin() as db:
            governance.lock_record(db, item, revision)
            job = active_run(db, item, revision, token)
            if time.time() < job["deadline"]:
                raise HTTPException(409, "尚未到原作业时限。")
            Lease("local", token).discard_stale(db)
            if job.get("review", {}).get("state") == "pending":
                job["review"] = dict(job["review"], state="expired")
            job.update(
                status="failed",
                ended=time.time(),
                error="进程中断，人工确认已停止。保留回执，未重新提交。",
            )
            if job["trace_id"]:
                trace = read(db, item, revision, job["trace_id"])
                if trace and trace.get("origin") == "本机运行":
                    receipt = pipeline.parse(trace["text"])
                    if receipt["status"] == "开发结束" or (receipt["outcome"] and job.get("review", {}).get("state") == "approved"):
                        job.update(status="completed", error="")
                    elif receipt["status"] == "进行中":
                        end = pipeline.Event(
                            run=trace["run"], seq=trace["seq"]+1,
                            at=max(time.time(), receipt["updated"]), phase="error",
                            kind="end", note="原执行中断，保留回执，未生成结论",
                        )
                        trace.update(status="执行失败", seq=end.seq,
                            text=trace["text"]+end.model_dump_json(exclude_defaults=True)+"\n")
                        db.execute(a.update().where(a.c.id==trace["id"]).values(payload=trace, seq=end.seq))
            db.execute(
                local_runs.update()
                .where(local_runs.c.id == token)
                .values(payload=job, active=None)
            )
            governance.record(
                db,
                item,
                revision,
                "reconcile",
                token,
                "completed" if job["status"] == "completed" else "interrupted",
                trace_id=job["trace_id"],
            )
        return job

    @api.get("/run-local/status")
    def run_local_status(item: str, revision: int):
        with engine.connect() as db:
            study(db, item, revision)
            latest = max(
                db.scalars(
                    select(local_runs.c.payload).where(
                        local_runs.c.item == item, local_runs.c.revision == revision
                    )
                ),
                key=lambda x: (x["status"] == "running", x["started"]),
                default=None,
            )
            return run_view(db, latest) if latest else dict(status="idle")

    return api
