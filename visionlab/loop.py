"""A persistent controller for versioned, allow-listed research on GCE."""

import json
import secrets
import threading
import time

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from typing import Literal
from pydantic import Field

from . import gce, loop_transport, tracker
from .store import digest, ROOT
from .leases import Lease
from .quota import register, accounting
from . import governance
from .research import find, links, loops, get_execution_policy, require_gcp_enabled
from .policy import Strict
from .loop_contract import Mandate, decide_with_team, checked
from .loop_policy import (
    VERSION,
    RECIPES,
    LABEL,
    candidates,
    final_result,
    outcome,
)

TERMINAL = {"candidate", "hold", "cancelled", "invalid", "expired", "stale"}


class Control(Strict):
    seq: int = Field(ge=0)
    action: Literal["pause", "resume", "cancel", "approve", "recover", "rules"]


def brief(run):
    spec = run["spec"]
    target = (
        "Cloud Shell CPU · 仅子进程验收，区域和实例字段为测试占位，未经过 IAP"
        if run.get("validation_transport")
        else f'{spec["project"]} / {spec["zone"]} / {spec["vm"]}'
    )
    lines = [
        f'# VisionLab · 工业读码研究报告 · {run["id"]}',
        "",
        run["question"],
        run["criteria"],
        "",
        f'项目版本 {spec["revision"]} · {target}',
        f'执行器 {run["version"]} · {run["bundle"]}',
        f'开发种子 42，预留复验种子 {run["seed"]}。每组 48 个编码 × 11 种条件。仅合成数据。',
        f'目标净增 ≥ {spec["gain"]} 张，误读不增加，新增失败 ≤ {spec["max_lost"]} 张，P95 上限 '
        + (str(spec["max_p95_ms"]) + " ms" if spec["max_p95_ms"] else "未设"),
        f'动作 {len(run["steps"])}/{spec["max_steps"]}，主模型调用 {run["calls"]}/{spec["max_calls"]}，任务时限 {spec["minutes"]} 分钟。',
        "",
        "## 结论",
        run["message"],
        "状态 " + run["status"],
        "",
    ]
    for i, s in enumerate(run["steps"], 1):
        p = s["plan"]
        r = s["result"]
        v = r["score"]
        ref = r.get("fresh_base", r["reference"])
        lines.extend(
            [
                f'## {i} · {LABEL[p["action"]]} · {RECIPES[p["recipe"]][0]}',
                p["reason"],
                "选择来源 · "
                + s["source"]
                + (" · " + ", ".join(p["reviewers"]) if p.get("reviewers") else ""),
                "假设 · " + p["hypothesis"],
                "预测 · " + p["prediction"],
                "反证 · " + p["falsification"],
                f'基线 {ref["correct"]}/528 → 本轮 {v["correct"]}/528（{100*v["correct"]/528:.2f}%），误读 {v["wrong"]}，拒读 {v["reject"]}，挽回 {v["won"]}，新增失败 {v["lost"]}，P95 {v["p95_ms"]:.3f} ms。',
                s["reflection"],
                "失败分组 · " + json.dumps(v["failures"], ensure_ascii=False),
                "新增失败 · " + ("、".join(v["regressed"]) or "无"),
                "输入 SHA-256 · " + r.get("fresh_archive", r["archive"]),
                "证据 SHA-256 · " + s["hash"],
                "",
            ]
        )
    if run.get("replication"):
        from .replication import markdown

        lines.extend(markdown(run["replication"]))
    if run.get("attempts"):
        lines.extend(
            [
                "## 提交与恢复记录",
                "耗时为工作台观测到的秒数，包含网络往返，不代表云端计费时长。",
            ]
        )
        for a in run["attempts"]:
            seconds = (
                f'{a["ended"]-a["started"]:.2f} 秒'
                if "ended" in a
                else "未取得结束回执"
            )
            lines.append(
                f'- 第 {a["ordinal"]} 步 · {a["operation"]} · {a["state"]} · {seconds}'
            )
        lines.append("")
    if run.get("pending"):
        lines.extend(["## 待处理动作", run["pending"]["reason"]])
    lines.extend(
        [
            "## 复验边界",
            "以 JSON 中的种子、配方顺序和执行器版本复现。耗时涵盖实际触发的解码与预处理（最多三次尝试），不含数据生成、网络与图像加载。单机 P95 受负载影响。",
            (
                "新编码与开发编码隔离。独立进程仍使用同一解码库。"
                if any(s["plan"]["action"] == "verify" for s in run["steps"])
                else "本次没有完成新编码复验。"
            )
            + "没有测试真实产线，未自动替换配置。",
        ]
    )
    return "\n".join(lines)


def finalize(run, status, message):
    run.update(status=status, message=message, finished=time.time(), intent="")


def advance(run, raw):
    result = checked(run, raw)
    p = run["pending"]
    if p["action"] == "inspect":
        reflection = (
            f'基线拒读 {result["score"]["reject"]} 张，按失败类型安排后续检查。'
        )
    elif p["action"] == "verify" and not result["consistent"]:
        reflection = "独立进程复算出现分歧，禁止采纳。"
    else:
        reflection = outcome(
            result.get("fresh_base", result["reference"]), result["score"], run["spec"]
        )
    step = dict(
        plan=p,
        result=result,
        reflection=reflection,
        hash=digest(result),
        completed=time.time(),
        source=run["source"],
    )
    run["steps"].append(step)
    run.update(pending=None, source="", collect_only=False)
    next_actions = candidates(run["spec"], run["steps"])
    if next_actions[0]["action"] == "stop":
        run["stop"] = next_actions[0]
        finalize(run, final_result(run["steps"]), run["stop"]["reason"])
    else:
        run.update(status="planning", message=reflection)


def example(name):
    if name not in {"first-run", "confirmed"}:
        raise HTTPException(404, "没有这项示例")
    path = ROOT / "docs" / "evidence" / ("vl03-" + name + ".json")
    if not path.is_file():
        raise HTTPException(404, "本安装未包括示例记录")
    data = json.loads(path.read_text())
    if not data.get("validation_transport") or any(
        digest(step["result"]) != step["hash"] for step in data["steps"]
    ):
        raise HTTPException(409, "示例记录不完整")
    if name == "confirmed":
        from .replication import load

        try:
            data["replication"] = load(data)
        except (OSError, ValueError, TypeError, KeyError):
            raise HTTPException(409, "多种子复验记录不完整") from None
    return data


def router(engine, model_access=None):
    api = APIRouter(prefix="/items/{item}/loops")
    lock = threading.RLock()
    worker = threading.local()

    def live(job):
        with engine.connect() as db:
            return Lease("loop", job).live(db)

    def guard(db):
        if getattr(worker, "lease", None):
            worker.lease.guard(db)

    def get(item, job):
        with engine.connect() as db:
            r = db.scalar(
                select(loops.c.payload).where(loops.c.id == job, loops.c.item == item)
            )
        if not r:
            raise HTTPException(404, "研究运行不存在")
        return r

    def save(r, claim=None):
        old = r["seq"]
        r.update(seq=old + 1, updated=time.time())
        with engine.begin() as db:
            change = db.execute(
                loops.update()
                .where(loops.c.id == r["id"], loops.c.seq == old)
                .values(
                    payload=r,
                    seq=r["seq"],
                    active=None if r["status"] in TERMINAL else r["item"],
                )
            )
            guard(db)
            if claim:
                claim.acquire(db)
            if not change.rowcount:
                raise HTTPException(409, "研究进度已更新，请刷新")

    def valid_version(r):
        with engine.connect() as db:
            return find(db, r["item"])["revision"] == r["spec"]["revision"]

    def blocked(r):
        with engine.connect() as db:
            try:
                governance.require_execution(db, r["item"], r["spec"]["revision"])
            except HTTPException:
                return True
        return False

    def boundary(r, allow_collect=False):
        if r["intent"] == "cancel":
            finalize(
                r,
                "cancelled",
                "已取消后续动作，不再提交实验。已发出的云端动作受原时限约束。",
            )
        elif not valid_version(r):
            finalize(r, "stale", "项目已更新，不在新版本下继续执行或采纳。")
        elif time.time() >= r["deadline"] and not allow_collect:
            finalize(r, "expired", "任务时限已到，保留部分证据，不再发起动作。")
        elif r["status"] != "paused" and not get_execution_policy(engine)["gcp_enabled"]:
            r.update(status="paused", message="GCP 已锁定，已暂停后续动作。", intent="")
        elif blocked(r):
            r.update(
                status="paused", message="任务书限制执行，已暂停后续动作。", intent=""
            )
        elif r["intent"] == "pause":
            r.update(
                status="paused", message="已在动作边界暂停，任务计时继续。", intent=""
            )
        else:
            return False
        return True

    def settle_idle(r):
        # These states cannot have an outstanding chargeable request.
        with lock:
            if r["status"] in {"paused", "waiting", "blocked"} and not live(r["id"]):
                if boundary(r):
                    save(r)
        return r

    def consult(r, options):
        allowed = model_access(r["spec"]["route"], None, None)
        hops = 0

        def invoke(role, prompt, system, reason, parse):
            nonlocal hops
            with lock:
                current = get(r["item"], r["id"])
                if (
                    current["status"] != "consulting"
                    or current["intent"]
                    or time.time() >= current["deadline"]
                    or not valid_version(current)
                ):
                    raise ValueError("已暂停或版本变化")
                if hops:
                    if current["calls"] >= current["spec"]["max_calls"] or hops >= 4:
                        raise ValueError("调用超限")
                    current["calls"] += 1
                    save(current)
                hops += 1
            return model_hop(current, role, prompt, system, reason, parse)

        return decide_with_team(r, options, allowed, invoke)

    def model_hop(r, role, prompt, system, reason, parse):
        spec = r["spec"]
        call_id = digest([r["id"], "choice", r["calls"]])
        entry = dict(
            role=role,
            message=r["id"],
            intent_hash=digest(["loop", r["item"], role, prompt, system]),
            skill="loop@" + VERSION,
            status="调用中",
            started=time.time_ns() // 1000000,
            reason=reason,
            model=role,
            input_hash=digest(prompt),
            assignment=prompt,
            route=spec["route"],
            usage={},
        )
        entry.update(id=call_id, limit_k=model_access.role_limit(role))
        with engine.begin() as db:
            lease = register(db, r["item"], spec["revision"], entry, prompt, system)
            guard(db)
        with accounting(engine, lease, entry):
            try:
                answer = model_access(spec["route"], prompt, system, role, limit_k=entry["limit_k"])
                entry.update(
                    model=answer["model"],
                    usage=answer["usage"],
                    connection=answer["connection"],
                )
                parsed = parse(answer["reply"])
                if isinstance(parsed, dict):
                    outcome_text = parsed["reason"]
                elif isinstance(parsed, str):
                    outcome_text = parsed
                else:
                    outcome_text = "委派 " + ", ".join(t.stage for t in parsed.tasks)
                entry.update(status="完成", outcome=outcome_text)
                return parsed
            except Exception as exc:
                entry.update(
                    status="失败",
                    error_code=getattr(exc, "error_code", "invalid_plan"),
                    error="计划无效或模型连接不可用",
                    usage=getattr(exc, "usage", entry["usage"]),
                )
                raise

    def record_event(job, title, **details):
        # Main checkpoint and remote receipt are authoritative even if the optional view fails.
        import sqlite3

        try:
            tracker.event(job, title, **details)
        except (sqlite3.Error, OSError):
            import logging

            logging.getLogger(__name__).warning("Monitor unavailable for %s", job)

    def drive(item, job):
        try:
            while True:
                with lock:
                    r = get(item, job)
                    if r["status"] in TERMINAL:
                        return
                    if boundary(r, r.get("collect_only", False)):
                        save(r)
                        return
                    if not r["collect_only"] and (
                        r["version"] != VERSION
                        or loop_transport.bundle_id(r["seed"]) != r["bundle"]
                    ):
                        finalize(
                            r, "stale", "执行器已更新，禁止在同一委托混用不同版本。"
                        )
                        save(r)
                        return
                    options = candidates(r["spec"], r["steps"])
                    if r["pending"] is None:
                        if options[0]["action"] == "stop":
                            r["stop"] = options[0]
                            finalize(r, final_result(r["steps"]), options[0]["reason"])
                            save(r)
                            return
                        if (
                            r["planner"] in {"main", "team"}
                            and options[0]["action"] == "experiment"
                        ):
                            if r["calls"] >= r["spec"]["max_calls"]:
                                r.update(
                                    status="blocked",
                                    message="主模型额度用尽，可切换为规则继续。",
                                )
                                save(r)
                                return
                            r.update(
                                status="consulting",
                                calls=r["calls"] + 1,
                                message="主 Agent 正在选择实验",
                            )
                            save(r)
                        else:
                            r.update(
                                pending=options[0],
                                source="harness" if len(options) == 1 else "rules",
                            )
                    consult_now = r["pending"] is None
                if consult_now:
                    try:
                        plan = consult(r, options)
                    except Exception:
                        with lock:
                            r = get(item, job)
                            if not boundary(r):
                                r.update(
                                    status="blocked",
                                    message="模型调用失败、配置变更或计划越界。未执行新动作，可改用规则。",
                                )
                            save(r)
                            return
                    with lock:
                        r = get(item, job)
                        if boundary(r):
                            save(r)
                            return
                        if plan["action"] == "stop":
                            r["stop"] = plan
                            finalize(r, "hold", plan["reason"])
                            save(r)
                            return
                        r.update(
                            pending=plan,
                            source="team" if plan.get("reviewers") else "main",
                        )
                with lock:
                    # Re-read intent before admitting work. A proposal cannot change the tool signature.
                    latest = get(item, job)
                    if r["seq"] != latest["seq"]:
                        latest.update(pending=r["pending"], source=r["source"])
                        r = latest
                    if boundary(r, r.get("collect_only", False)):
                        save(r)
                        return
                    if not any(
                        all(o[k] == r["pending"][k] for k in ("action", "recipe"))
                        for o in options
                    ):
                        finalize(r, "invalid", "方案不在当前允许集合中")
                        save(r)
                        return
                    if (
                        r["spec"]["mode"] == "step"
                        and not r["approved"]
                        and not r["collect_only"]
                    ):
                        r.update(
                            status="waiting",
                            message="请核对假设与实验，批准后只执行当前一步。",
                        )
                        save(r)
                        return
                    r.setdefault("attempts", []).append(
                        dict(
                            ordinal=len(r["steps"]) + 1,
                            started=time.time(),
                            state="等待回执",
                            request_hash=digest(loop_transport.request_for(r)),
                            operation="仅取回" if r["collect_only"] else "提交",
                        )
                    )
                    r.update(
                        status="running",
                        approved=False,
                        message=(
                            "正在取回证据" if r["collect_only"] else "已登记云端动作"
                        ),
                    )
                    save(r)
                    record_event(
                        job,
                        "研究 · " + LABEL[r["pending"]["action"]],
                        detail=r["pending"]["reason"],
                    )
                try:
                    require_gcp_enabled(engine)
                    with engine.connect() as db:
                        governance.require_execution(db, item, r["spec"]["revision"])
                        guard(db)
                    raw = loop_transport.perform(r)
                except Exception as exc:
                    with lock:
                        r = get(item, job)
                        retryable = (
                            isinstance(exc, loop_transport.NotSubmitted)
                            and not r["collect_only"]
                        )
                        r["attempts"][-1].update(
                            ended=time.time(), state="未提交" if retryable else "待确认"
                        )
                        if r["intent"] == "cancel":
                            boundary(r)
                        elif retryable:
                            if not boundary(r):
                                r.update(
                                    status="paused",
                                    message=str(exc) + " 可继续原步骤。",
                                )
                        else:
                            r.update(
                                status="uncertain",
                                collect_only=True,
                                message="未确认远端结果（"
                                + type(exc).__name__
                                + "）。仅允许取回原结果，不会自动重发。",
                            )
                        save(r)
                        return
                with lock:
                    r = get(item, job)
                    r["attempts"][-1].update(ended=time.time(), state="已取回")
                    previous = r["intent"]
                    try:
                        advance(r, raw)
                    except (TypeError, ValueError, KeyError, StopIteration):
                        r["attempts"][-1].update(state="拒绝回执")
                        finalize(
                            r,
                            "invalid",
                            "证据与当前任务、样本或历史预测不匹配，拒绝采纳。",
                        )
                        save(r)
                        return
                    if (
                        previous == "cancel"
                        or not valid_version(r)
                        or time.time() >= r["deadline"]
                    ):
                        r["intent"] = previous
                        boundary(r)
                    elif r["status"] not in TERMINAL:
                        boundary(r)
                    save(r)
                    record_event(
                        job,
                        "研究 · " + r["steps"][-1]["reflection"],
                        detail=r["message"],
                    )
                    if r["status"] != "planning":
                        return
        except Exception:
            with lock:
                r = get(item, job)
                if r["status"] not in TERMINAL:
                    uncertain = r["status"] == "running"
                    r.update(
                        status="uncertain" if uncertain else "blocked",
                        collect_only=uncertain,
                        message="流程中断，保留检查点。请检查工作台与云端记录。",
                    )
                    save(r)

    def run_worker(item, job, claim):
        worker.lease = claim
        try:
            with claim.heartbeat(engine):
                drive(item, job)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
        finally:
            del worker.lease
            with engine.begin() as db:
                claim.release(db)

    def view(r):
        settle_idle(r)
        response = dict(r, live=live(r["id"]))
        if not response["live"] and r["status"] in (
            "planning",
            "running",
            "consulting",
        ):
            response.update(
                interrupted_from=r["status"],
                status="interrupted",
                message="服务曾中断。恢复时已发出的动作只取回结果。",
            )
        return response

    @api.post("", status_code=202)
    def start(item: str, spec: Mandate, background: BackgroundTasks):
        require_gcp_enabled(engine)
        if not spec.authorize_upload or spec.project != gce.PROJECT:
            raise HTTPException(403, "需明确授权当前项目与运行目标")
        try:
            gce.validate_target(spec.vm, spec.zone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        job = "vl" + spec.id
        with lock:
            with engine.connect() as db:
                existing = db.scalar(select(loops.c.payload).where(loops.c.id == job))
                if existing:
                    if (
                        existing["item"] != item
                        or existing["spec"] != spec.model_dump()
                    ):
                        raise HTTPException(409, "请求编号冲突")
                    return view(existing)
                study = governance.require_execution(db, item, spec.revision)
                if study["kind"] != "study" or study["revision"] != spec.revision:
                    raise HTTPException(409, "请打开当前研究项目版本")
            with engine.connect() as db:
                active = db.scalar(
                    select(loops.c.payload).where(loops.c.active == item)
                )
            if active:
                settle_idle(active)
            if spec.planner in {"main", "team"}:
                model_access(spec.route, None, None)
            seed = 100 + secrets.randbelow(2**30)
            now = time.time()
            r = dict(
                id=job,
                item=item,
                question=study["question"],
                criteria=study["criteria"],
                spec=spec.model_dump(),
                seed=seed,
                bundle=loop_transport.bundle_id(seed),
                version=VERSION,
                seq=0,
                status="planning",
                updated=now,
                created=now,
                deadline=now + spec.minutes * 60,
                planner=spec.planner,
                calls=0,
                pending=None,
                source="",
                attempts=[],
                steps=[],
                intent="",
                approved=False,
                collect_only=False,
                message="等待检查基线",
            )
            try:
                with engine.begin() as db:
                    governance.lock_record(db, item, spec.revision)
                    if (
                        governance.require_execution(db, item, spec.revision)[
                            "revision"
                        ]
                        != spec.revision
                    ):
                        raise HTTPException(409, "研究版本已变化")
                    db.execute(
                        loops.insert().values(
                            id=job, item=item, active=item, seq=0, payload=r
                        )
                    )
                    claim = Lease("loop", job)
                    claim.acquire(db)
                    key = digest([item, spec.revision])
                    db.execute(links.delete().where(links.c.id == key))
                    db.execute(
                        links.insert().values(
                            id=key, payload=dict(run=job, source="local")
                        )
                    )
            except IntegrityError:
                raise HTTPException(409, "已有未结束的委托，请先恢复或取消。") from None
            background.add_task(run_worker, item, job, claim)
            return view(r)

    @api.get("")
    def index(item: str):
        with engine.connect() as db:
            find(db, item)
            records = db.scalars(
                select(loops.c.payload).where(loops.c.item == item)
            ).all()
        with lock:
            return sorted(
                [
                    dict(
                        id=r["id"],
                        revision=r["spec"]["revision"],
                        status=r["status"],
                        created=r["created"],
                    )
                    for r in map(settle_idle, records)
                ],
                key=lambda r: r["created"],
                reverse=True,
            )

    @api.get("/{job}")
    def status(item: str, job: str):
        with lock:
            return view(get(item, job))

    @api.get("/{job}/report", response_class=PlainTextResponse)
    def report(item: str, job: str):
        with lock:
            return brief(settle_idle(get(item, job)))

    @api.post("/{job}/control")
    def control(item: str, job: str, spec: Control, background: BackgroundTasks):
        with lock:
            r = get(item, job)
            if r["seq"] != spec.seq or r["status"] in TERMINAL:
                raise HTTPException(409, "运行已结束或进度已变化")
            a = spec.action
            if a not in ("pause", "cancel"):
                require_gcp_enabled(engine)
                with engine.connect() as db:
                    governance.require_execution(db, item, r["spec"]["revision"])
            if live(job):
                if a not in ("pause", "cancel") or r["intent"] == "cancel":
                    raise HTTPException(409, "正在运行，请等待当前动作完成")
                r.update(
                    intent=a,
                    message="将在当前动作结束后" + ("暂停" if a == "pause" else "取消"),
                )
                save(r)
                return view(r)
            if a == "cancel":
                finalize(
                    r, "cancelled", "已取消后续动作，已发出的远端命令仍受时限约束。"
                )
                save(r)
                return view(r)
            allowed = {
                "paused": "resume",
                "blocked": "rules",
                "uncertain": "recover",
                "waiting": "approve",
                "running": "recover",
                "consulting": "rules",
                "planning": "resume",
            }
            if allowed.get(r["status"]) != a:
                raise HTTPException(409, "当前状态不支持此操作")
            if r["intent"] == "cancel":
                boundary(r)
                save(r)
                return view(r)
            r.update(intent="", approved=a == "approve", collect_only=a == "recover" or r.get("collect_only", False))
            if a == "rules":
                r["planner"] = "rules"
            if boundary(r, a == "recover"):
                save(r)
                return view(r)
            r.update(
                status="running" if a == "recover" else "planning", message="继续研究"
            )
            claim = Lease("loop", job)
            save(r, claim)
            background.add_task(run_worker, item, job, claim)
            return view(r)

    return api
