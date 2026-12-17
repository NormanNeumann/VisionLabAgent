"""Opt-in, stage-routed dialogue. Model output is text only, never a tool invocation."""

import json
import threading
import time
import uuid
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Header, HTTPException
import httpx
from pydantic import Field, model_validator
from sqlalchemy import select

from .credentials import Secrets
from .policy import Strict
from .research import find, history, items, messages, settings, ledger
from .team import ROLES, VERSION, coordinate
from .routing import Endpoint, request
from .store import digest


STAGES = {k: v[1] for k, v in ROLES.items()}


class Connection(Strict):
    id: str = Field(default="", pattern=r"^(?:[0-9a-f]{32})?$")
    name: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    protocol: Literal["responses", "chat", "anthropic", "gemini"]
    url: str = Field(max_length=500)
    storage: Literal["session", "keychain"]

    @model_validator(mode="after")
    def endpoint(self):
        url = urlsplit(self.url)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or "\\" in self.url
            or any(c.isspace() for c in self.url)
            or not self.model.strip()
            or not self.name.strip()
        ):
            raise ValueError("请填写完整 HTTPS 请求地址，不能包含密钥、参数或用户信息")
        return self


class Binding(Strict):
    connection: str
    model: str = Field(default="", max_length=128)


class Routes(Strict):
    default: str
    stages: dict[str, Binding]


class Question(Strict):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    text: str = Field(min_length=1, max_length=4000)
    stage: str
    revision: int = Field(ge=1)
    route: str
    include_evidence: bool = False
    include_history: bool = False
    include_monitor: bool = False
    max_calls: Literal[1, 3, 4] = 4
    share_routes: bool = False


def ask(config, key, prompt, transport, test=False, system=None):
    try:
        ep = Endpoint(
            url=config["url"],
            protocol=config["protocol"],
            model=config["model"],
            key_env="SESSION_ONLY",
        )
        text, meta = request(
            ep,
            prompt,
            transport,
            credential=key,
            structured=False,
            system=system,
            limit=256 if test else 2400,
        )

        # Never persist an arbitrary provider response or request headers.
        actual = str(meta["model"])[:160].replace(key, "[redacted]")
        usage = {
            k: v
            for k, v in (meta["usage"] or {}).items()
            if type(v) is int
            and k
            in {
                "input_tokens",
                "output_tokens",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "promptTokenCount",
                "candidatesTokenCount",
                "totalTokenCount",
            }
        }
        if not isinstance(text, str) or not text.strip():
            fault = HTTPException(
                502, "模型未返回正文，可能达到输出上限。请缩短上下文或更换模型。"
            )
            fault.usage = usage
            raise fault
        return dict(
            model=actual,
            reported=meta["reported"],
            usage=usage,
            reply=text.strip()[:32000].replace(key, "[redacted]"),
        )
    except HTTPException:
        raise
    except ImportError:
        raise HTTPException(503, "缺少网络代理依赖，请更新项目依赖后重试。") from None
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = {
            401: "请检查密钥",
            403: "请核对模型权限",
            404: "请核对请求地址和模型标识",
            429: "请检查额度或稍后再试",
        }.get(code, "请核对协议、模型和请求地址")
        raise HTTPException(502, f"模型服务返回 {code}，{hint}。") from None
    except httpx.TimeoutException:
        raise HTTPException(504, "模型请求超时，未自动重试。") from None
    except httpx.HTTPError:
        raise HTTPException(
            502, "无法连接模型服务，请检查网络和 HTTPS 地址。"
        ) from None
    except Exception:
        raise HTTPException(502, "没有收到可用的文本回复，请检查模型和协议。") from None


def context(db, item, question):
    record = find(db, item)
    if record["revision"] != question.revision:
        raise HTTPException(409, "项目已更新，请重新打开再发送。")

    def summary(r):
        allow = ["kind", "revision", "name", "question", "criteria", "rules"]
        if question.include_evidence:
            allow.extend(["result", "observation", "setup"])
        safe = {k: r[k] for k in allow if k in r}
        if not question.include_evidence:
            safe["rules"] = [
                {k: v for k, v in rule.items() if k not in ("value", "base")}
                for rule in r["rules"]
            ]
        return safe

    data = {"当前记录": summary(record)}
    if question.include_evidence and record["kind"] == "study":
        related = sorted(
            (
                r
                for r in db.scalars(select(items.c.payload))
                if r.get("project") == item
            ),
            key=lambda r: r["updated"],
            reverse=True,
        )
        data["最近关联实验"] = [summary(r) for r in related[:3]]
    if question.include_history:
        turns = [m for m in history(db, item) if m["revision"] == record["revision"]]
        data["本版本最近对话"] = [
            {"提问": m["text"], "回复": m["reply"]} for m in turns[-4:]
        ]
    if question.include_monitor:
        from .monitor import sample, current

        run = sample(current(db, item, question.revision))
        from .research import loops

        loop = db.scalar(
            select(loops.c.payload).where(
                loops.c.id == run["run"], loops.c.item == item
            )
        )
        if loop and loop["spec"]["revision"] == question.revision:
            data["合成读码研究"] = {
                "状态": loop["status"],
                "结论": loop["message"],
                "步骤": [
                    [
                        s["plan"]["action"],
                        s["plan"]["recipe"],
                        s["result"]["score"]["correct"],
                        s["reflection"],
                    ]
                    for s in loop["steps"]
                ],
            }
        data["监控摘要"] = {
            "最近采样(step,loss,val_loss,mIoU,total,unit,ts)": run["rows"][-10:],
            "最佳验证": run.get("best"),
            "开发集对照": [e["comparison"] for e in run["events"] if "comparison" in e][
                -2:
            ],
            "进度": [
                {k: e.get(k) for k in ("title", "detail")} for e in run["events"][-5:]
            ],
        }
    prompt = (
        "资料\n" + json.dumps(data, ensure_ascii=False) + "\n本次提问\n" + question.text
    )
    if len(prompt) > 48000:
        raise HTTPException(422, "上下文过长，请取消附带历史或实验后重试。")
    return prompt


def model_router(engine, transport=None, secret_store=None, operations=None):
    router = APIRouter()
    vault = secret_store if secret_store is not None else Secrets()
    lock = threading.RLock()
    pending = set()

    def load():
        with engine.connect() as db:
            return db.scalar(
                select(settings.c.payload).where(settings.c.id == "routing")
            ) or {"connections": {}, "default": "", "stages": {}}

    def commit(state):
        with engine.begin() as db:
            db.execute(settings.delete().where(settings.c.id == "routing"))
            db.execute(settings.insert().values(id="routing", payload=state))

    def resolve(state, stage):
        binding = state["stages"].get(stage, {})
        profile = state["connections"].get(
            binding.get("connection") or state["default"]
        )
        if not profile:
            raise HTTPException(409, "请先配置模型连接。")
        return {**profile, "model": binding.get("model") or profile["model"]}

    def route_id(state, stage):
        if stage == "main":
            return digest({role: resolve(state, role) for role in STAGES})
        return digest(resolve(state, stage))

    def describe(state):
        # Listing profiles never unlocks the Keychain or fetches credentials.
        return dict(
            **state,
            keychain=vault.backend is not None,
            label=vault.label,
            missing=[
                p["id"]
                for p in state["connections"].values()
                if p["storage"] == "session" and vault.account(p) not in vault.memory
            ],
            routes=(
                {k: route_id(state, k) for k in STAGES} if state["default"] else {}
            ),
        )

    @router.get("/models")
    def models():
        with lock:
            return describe(load())

    @router.post("/models")
    def save_model(profile: Connection, x_model_key: str = Header(default="")):
        with lock:
            state = load()
            old = state["connections"].get(profile.id)
            cfg = profile.model_dump()
            if profile.id and not old:
                raise HTTPException(404, "连接不存在。")
            if old and (
                profile.url != old["url"] or profile.protocol != old["protocol"]
            ):
                raise HTTPException(
                    409, "连接地址和协议已绑定密钥，更换服务请新建连接。"
                )
            if any(
                p["name"] == profile.name and k != profile.id
                for k, p in state["connections"].items()
            ):
                raise HTTPException(409, "连接名称重复。")
            cfg["id"] = profile.id or uuid.uuid4().hex
            key = x_model_key.strip()
            if not key and (not old or old["storage"] != profile.storage):
                raise HTTPException(422, "新增连接或切换保存方式时请填写密钥。")
            if key:
                if (
                    len(key) > 4096
                    or not key.isascii()
                    or any(c.isspace() for c in key)
                ):
                    raise HTTPException(422, "密钥格式无效。")
                if any(key in cfg[k] for k in ("name", "model", "url")):
                    raise HTTPException(422, "密钥只能填写在 API Key 输入框中。")
                vault.put(cfg, key)
                if old and old["storage"] != profile.storage:
                    if old["storage"] == "session":
                        vault.memory.pop(vault.account(old), None)
                    else:
                        try:
                            vault.remove(old)
                        except HTTPException:
                            vault.memory.pop(vault.account(cfg), None)
                            raise
                        vault.put(cfg, key)
            state["connections"][cfg["id"]] = cfg
            state["default"] = state["default"] or cfg["id"]
            commit(state)
            return describe(state)

    @router.post("/models/routes")
    def routes(spec: Routes):
        with lock:
            state = load()
            if spec.default not in state["connections"] or any(
                k not in STAGES
                or (v.connection and v.connection not in state["connections"])
                for k, v in spec.stages.items()
            ):
                raise HTTPException(422, "请选择有效的阶段和连接。")
            state.update(spec.model_dump())
            commit(state)
            return describe(state)

    @router.post("/models/{profile}/remove")
    def remove(profile: str):
        with lock:
            state = load()
            config = state["connections"].pop(profile, None)
            if not config:
                raise HTTPException(404, "连接不存在。")
            vault.remove(config)
            if profile == state["default"]:
                state["default"] = next(iter(state["connections"]), "")
            state["stages"] = {
                k: v for k, v in state["stages"].items() if v["connection"] != profile
            }
            commit(state)
            return describe(state)

    @router.post("/models/{profile}/test")
    def probe(profile: str):
        with lock:
            cfg = load()["connections"].get(profile)
            if not cfg:
                raise HTTPException(404, "连接不存在。")
            key = vault.get(cfg)
        result = ask(cfg, key, "Reply only with OK.", transport, test=True)
        result.pop("reply")
        return result

    @router.post("/items/{item}/messages")
    def send(item: str, question: Question):
        if question.stage not in STAGES or not question.text.strip():
            raise HTTPException(422, "请填写问题并选择有效阶段。")
        fingerprint = digest([item, question.model_dump()])
        with lock:
            with engine.connect() as db:
                prior = db.scalar(
                    select(messages.c.payload).where(messages.c.id == question.id)
                )
                if prior:
                    if prior["fingerprint"] != fingerprint:
                        raise HTTPException(409, "消息编号冲突。")
                    return prior
                prompt = context(db, item, question)
            state = load()
            cfg = resolve(state, question.stage)
            if route_id(state, question.stage) != question.route:
                raise HTTPException(409, "模型配置已变更，请刷新页面确认后再发送。")
            if item in pending:
                raise HTTPException(409, "此项目正在等待回复，请勿重复发送。")
            pending.add(item)
        calls = []
        allowed = [
            s
            for s in STAGES
            if s != "main"
            and (question.share_routes or resolve(state, s)["id"] == cfg["id"])
        ]

        def invoke(role, text, system, reason="直接答复", assignment=""):
            if len(calls) >= question.max_calls:
                raise HTTPException(409, "本轮调用预算已用完。")
            with lock:
                with engine.connect() as db:
                    if find(db, item)["revision"] != question.revision:
                        raise HTTPException(409, "研究版本已更改，已停止后续调用。")
                if route_id(load(), question.stage) != question.route:
                    raise HTTPException(409, "模型配置已更新，已停止后续调用。")
                profile = resolve(state, role)
                key = vault.get(profile)
            start = time.monotonic()
            call_id = digest([item, question.id, len(calls)])
            entry = dict(
                role=role,
                connection=profile["name"],
                model=profile["model"],
                requested=profile["model"],
                reason=reason,
                assignment=assignment,
                skill=role + "@" + VERSION,
                message=question.id,
                started=time.time_ns() // 1000000,
                status="调用中",
            )
            from sqlalchemy.exc import IntegrityError

            try:
                with engine.begin() as db:
                    db.execute(
                        ledger.insert().values(
                            id=call_id,
                            item=item,
                            revision=question.revision,
                            payload=entry,
                        )
                    )
            except IntegrityError:
                raise HTTPException(409, "该请求已发出，请检查调用账本。") from None
            calls.append(entry)
            try:
                result = ask(profile, key, text, transport, system=system)
                entry.update(
                    status="完成",
                    usage=result["usage"],
                    model=result["model"],
                    reported=result["reported"],
                )
                if assignment:
                    entry["outcome"] = result["reply"][:8000]
                return result
            except HTTPException as exc:
                entry.update(
                    status="失败", error=exc.detail, usage=getattr(exc, "usage", {})
                )
                raise
            finally:
                entry["duration"] = round((time.monotonic() - start) * 1000)
                with engine.begin() as db:
                    db.execute(
                        ledger.update()
                        .where(ledger.c.id == call_id)
                        .values(payload=entry)
                    )

        try:
            result = coordinate(question, prompt, allowed, invoke)
            record = dict(
                **question.model_dump(),
                **result,
                calls=calls,
                fingerprint=fingerprint,
                connection=cfg["name"],
                requested=cfg["model"],
                created=time.time_ns() // 1_000_000,
            )
            with engine.begin() as db:
                db.execute(
                    messages.insert().values(id=question.id, item=item, payload=record)
                )
            return record
        finally:
            with lock:
                pending.discard(item)

    from .loop import router as loop_router

    def model_access(route, prompt, system, role="main"):
        with lock:
            state = load()
            cfg = resolve(state, "main")
            if route_id(state, "main") != route:
                raise HTTPException(409, "主 Agent 路由已变更")
            available = [
                s
                for s in STAGES
                if s != "main" and resolve(state, s)["id"] == cfg["id"]
            ]
            if prompt is None:
                return available
            if role != "main" and role not in available:
                raise HTTPException(409, "不允许跨连接委派")
            cfg = resolve(state, role)
            key = vault.get(cfg)
        return {
            **ask(cfg, key, prompt, transport, system=system),
            "connection": cfg["name"],
        }

    router.include_router(loop_router(engine, model_access))
    if operations is not None:
        operations.update({"agent.message": send, "agent.delegate": send})
    return router
