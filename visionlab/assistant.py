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
from .governance import lock_record
from .policy import Strict
from .research import find, history, items, messages, settings, ledger, study_artifacts
from .team import ROLES, VERSION, coordinate
from .routing import Endpoint, request
from .store import digest
from .quota import register, accounting


STAGES = {k: v[1] for k, v in ROLES.items()}

# Unified reasoning + output token limits (unit: k tokens, min 1, max 32).
# Long-form reasoning tasks receive higher presets; short dialogue receives compact presets.
RECOMMENDED_LIMITS_K = {
    "plan": 8,
    "strict": 6,
    "research": 6,
    "verify": 6,
    "write": 6,
    "implement": 6,
    "literature": 4,
    "training": 4,
    "review": 4,
    "main": 4,
    "clarify": 2,
}

STAGE_KINDS = {
    "plan": "长文本推理",
    "strict": "长文本推理",
    "research": "长文本推理",
    "verify": "长文本推理",
    "write": "长文本推理",
    "implement": "长文本推理",
    "literature": "中等分析",
    "training": "中等分析",
    "review": "中等分析",
    "main": "主控协调",
    "clarify": "短对话输出",
}


class RetryConfirmation(Strict):
    failed_call_id: str = Field(min_length=8, max_length=128)
    confirmed_reason: str = Field(min_length=2, max_length=400)
    ack_overage_risk: bool = False
    override_limit_k: int | None = Field(default=None, ge=1, le=32)


def usage_output(usage: dict | None) -> int:
    if not usage:
        return 0
    if "thoughtsTokenCount" in usage:
        return usage["thoughtsTokenCount"] + usage.get("candidatesTokenCount", 0)
    for k in ("output_tokens", "completion_tokens", "candidatesTokenCount"):
        if isinstance(usage.get(k), int):
            return usage[k]
    return 0


def validate_retry_permission(
    db,
    item: str,
    revision: int,
    retry: RetryConfirmation,
    *,
    expected_skill_prefix: str | None = None,
    expected_packet: str | None = None,
    expected_request: str | None = None,
):
    """Strict permission isolation for explicit secondary-confirmation retry of failed calls."""
    if not retry.ack_overage_risk:
        raise HTTPException(
            403,
            "发起重试前必须显式勾选风险确认：已知晓可能消耗超额 Token，且该部分不计入常规额度限制。",
        )
    failed_entry = db.scalar(
        select(ledger.c.payload).where(
            ledger.c.id == retry.failed_call_id,
            ledger.c.item == item,
            ledger.c.revision == revision,
        )
    )
    if failed_entry is None:
        raise HTTPException(
            404, "未在当前研究与版本的调用账本中找到该失败记录，权限隔离已禁止跨项目或跨版本重试。"
        )
    if failed_entry.get("status") != "失败":
        raise HTTPException(
            409, "仅允许对状态为「失败」的调用记录发起二次确认重试，已成功或调用中的记录禁止重试。"
        )
    if expected_skill_prefix and not (failed_entry.get("skill") or "").startswith(
        expected_skill_prefix
    ):
        raise HTTPException(403, "失败记录的操作类型与当前重试请求不匹配，权限隔离已拦截。")
    if expected_packet and failed_entry.get("packet") != expected_packet:
        raise HTTPException(403, "失败记录不属于当前证据包，权限隔离已拦截。")
    if expected_request and failed_entry.get("request_hash") != expected_request:
        raise HTTPException(403, "原操作、问题、路由或证据已变化，不能复用重试授权。")
    actual_reason = (failed_entry.get("error") or "").strip()
    if not actual_reason:
        raise HTTPException(409, "该失败记录没有可确认的错误原因，无法通过二次核验。")
    if retry.confirmed_reason.strip() != actual_reason:
        raise HTTPException(
            422,
            f"确认的失败原因与账本记录不一致。账本记录原因：{actual_reason}",
        )
    prior_retries = [
        p
        for p in db.scalars(
            select(ledger.c.payload).where(
                ledger.c.item == item, ledger.c.revision == revision
            )
        )
        if p.get("retry_of") == retry.failed_call_id
    ]
    if prior_retries:
        raise HTTPException(409, "此授权已使用。若再次失败，请确认最新失败记录。")
    attempt = failed_entry.get("attempt", 0) + 1
    if attempt > 5:
        raise HTTPException(409, "该原始调用已重试 5 次，请核对配置。")
    return failed_entry, attempt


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
    limits_k: dict[str, int] = Field(default_factory=dict)


class Question(Strict):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    text: str = Field(min_length=1, max_length=4000)
    stage: str
    revision: int = Field(ge=1)
    route: str
    include_evidence: bool = False
    include_history: bool = False
    include_monitor: bool = False
    include_studio_evidence: bool = False
    include_studio_plan: bool = False
    include_studio_trace: bool = False
    packet_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    plan_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    trace_id: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    trace_seq: int | None = Field(default=None, ge=1)
    max_calls: Literal[1, 3, 4] = 4
    share_routes: bool = False
    max_output_k_tokens: int | None = Field(default=None, ge=1, le=32)
    retry: RetryConfirmation | None = None


def ask(config, key, prompt, transport, test=False, system=None, limit_k=None):
    limit = 256 if test else (limit_k * 1000 if limit_k else 2400)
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
            limit=limit,
        )

        # Never persist an arbitrary provider response or request headers.
        actual = str(meta["model"])[:160].replace(key, "[redacted]")
        usage = {
            k: v
            for k, v in (meta["usage"] or {}).items()
            if type(v) is int and v >= 0
            and k
            in {
                "input_tokens",
                "output_tokens",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "promptTokenCount",
                "candidatesTokenCount",
                "thoughtsTokenCount",
                "totalTokenCount",
            }
        }
        if not isinstance(text, str) or not text.strip():
            out_tok = usage_output(usage)
            hit_cap = out_tok >= max(1, limit - 32)
            msg = (
                f"达到推理+输出合并额度上限（{limit // 1000 if limit >= 1000 else limit} {'k tokens' if limit >= 1000 else 'tokens'}，实际输出 {out_tok} tokens），模型未返回正文。建议调高额度后显式重试。"
                if hit_cap
                else "模型未返回正文，可能达到输出上限或被过滤。请检查额度设置或更换模型。"
            )
            fault = HTTPException(502, msg)
            fault.usage = usage
            fault.error_code = "output_limit_reached" if hit_cap else "empty_reply"
            raise fault
        return dict(
            model=actual,
            reported=meta["reported"],
            usage=usage,
            reply=text.strip()[:32000].replace(key, "[redacted]"),
            limit_tokens=limit,
        )
    except HTTPException:
        raise
    except ImportError:
        fault = HTTPException(503, "缺少网络代理依赖，请更新项目依赖后重试。")
        fault.error_code = "dependency_missing"
        raise fault from None
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        hint = {
            401: "请检查密钥",
            403: "请核对模型权限",
            404: "请核对请求地址和模型标识",
            429: "请检查额度或稍后再试",
        }.get(code, "请核对协议、模型和请求地址")
        fault = HTTPException(502, f"模型服务返回 {code}，{hint}。")
        fault.error_code = f"provider_http_{code}"
        raise fault from None
    except httpx.TimeoutException:
        fault = HTTPException(504, "模型请求超时，未自动重试。")
        fault.error_code = "provider_timeout"
        raise fault from None
    except httpx.HTTPError:
        fault = HTTPException(502, "无法连接模型服务，请检查网络和 HTTPS 地址。")
        fault.error_code = "network_error"
        raise fault from None
    except Exception:
        fault = HTTPException(502, "没有收到可用的文本回复，请检查模型和协议。")
        fault.error_code = "invalid_response"
        raise fault from None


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
                if r.get("project") == item and r.get("project_revision") == record["revision"]
                and not r.get("lifecycle")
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
    if record["kind"] == "study" and (
        question.include_studio_evidence
        or question.include_studio_plan
        or question.include_studio_trace
    ):
        rows = list(
            db.execute(
                select(study_artifacts.c.kind, study_artifacts.c.payload).where(
                    study_artifacts.c.item == item,
                    study_artifacts.c.revision == question.revision,
                )
            )
        )
        by_kind = {"context": [], "plan": [], "trace": []}
        for kind, payload in rows:
            if kind in by_kind:
                by_kind[kind].append(payload)
        def selected(kind, key, enabled):
            if not enabled:
                return None
            matches = [r for r in by_kind[kind] if not key or r["id"] == key]
            if len(matches) != 1:
                raise HTTPException(409, "所选资料、计划或运行不存在或不唯一，请重新选择。")
            return matches[0]

        ctx = selected("context", question.packet_id, question.include_studio_evidence)
        pl = selected("plan", question.plan_id, question.include_studio_plan)
        raw_trace = selected("trace", question.trace_id, question.include_studio_trace)
        if ctx and pl and pl["packet"] != ctx["id"]:
            raise HTTPException(409, "所选计划不属于当前证据包，未发送。")
        if ctx:
            data["项目代码与文档证据"] = {
                "快照": ctx["id"], "来源": ctx.get("github") or "本地脱敏文件",
                "commit": ctx.get("commit", ""),
                "未命中关键词": ctx.get("missing", []),
                "片段": [
                    {
                        "id": s["id"],
                        "file": s["name"],
                        "lines": f"L{s['start']}-L{s['end']}",
                        "text": s["text"][:900],
                    }
                    for s in ctx.get("excerpts", [])
                ],
            }
        if pl:
            data["已生成的三阶段计划"] = {
                "快照": pl["packet"], "计划": pl["id"], "model": pl.get("model", ""),
                "plan": pl.get("plan"),
            }
        if raw_trace:
            from . import pipeline as _pipeline

            if question.trace_seq and question.trace_seq != raw_trace["seq"]:
                raise HTTPException(409, "运行已更新，请刷新后重新确认。")
            if "text" in raw_trace:
                try:
                    parsed = _pipeline.parse(raw_trace["text"])
                    linked = parsed["contract"].get("plan_hash")
                    if linked and pl and linked != pl["hash"]:
                        raise HTTPException(409, "本次运行与计划指纹不匹配，请取消附带或重新选择。")
                    if linked and ctx and not any(p["hash"] == linked and p["packet"] == ctx["id"] for p in by_kind["plan"]):
                        raise HTTPException(409, "当前证据与运行所用计划不匹配。")
                    data["最近实验运行与轮后摘要"] = {
                        "人工覆写": bool(
                            record.get("human_override")
                            or parsed["contract"].get("human_override")
                        ),
                        "来源": raw_trace.get("origin", "历史导入，未经独立复算"),
                        "关联": (
                            "计划指纹一致"
                            if linked and pl
                            else "独立运行，不能归因于所选计划"
                        ),
                        "run": parsed["run"],
                        "status": parsed["status"],
                        "停止依据": "人工覆写，仅供参考" if record.get("human_override") else parsed.get("conclusion",""),
                        "contract": {
                            "metric": parsed["contract"]["metric"],
                            "direction": parsed["contract"]["direction"],
                            "tolerance": parsed["contract"]["tolerance"],
                            "cost": parsed["contract"].get("cost"),
                        },
                        "outcome": (
                            {"summary": "人工覆写，不能认定通过独立复验。"}
                            if record.get("human_override")
                            else parsed.get("outcome")
                        ),
                        "rounds": [
                            {
                                "phase": r["phase"],
                                "key": r["variant"]["key"],
                                "change": r["variant"]["change"],
                                "split": r["split"],
                                "metrics": r["metrics"],
                                "comparison": r.get("comparison"),
                                "达到事前预测": r.get("prediction_met"),
                            }
                            for r in parsed["rounds"][-8:]
                        ],
                    }
                    from .label_check import matches

                    proof = next(
                        (p for k, p in rows if k == "label_check" and matches(p, raw_trace)), None
                    )
                    if proof:
                        data["最近实验运行与轮后摘要"]["封存分类复算"] = {
                            "范围": proof["scope"],
                            "样本数": proof["samples"],
                            "结果": [
                                {k: score[k] for k in ("phase", "accuracy", "macro_recall")}
                                for score in proof["scores"]
                            ],
                        }
                    if parsed["contract"].get("simulated"):
                        data["最近实验运行与轮后摘要"] = {"来源": "模拟示例，不构成任何研究证据"}
                except ValueError:
                    raise HTTPException(409, "无法读取所选运行，请重新导入。") from None
    prompt = (
        "资料\n" + json.dumps(data, ensure_ascii=False) + "\n本次提问\n" + question.text
    )
    if len(prompt) > 48000:
        raise HTTPException(422, "上下文过长，请取消附带历史、代码证据或实验后重试。")
    return prompt


def model_router(engine, transport=None, secret_store=None, operations=None):
    router = APIRouter()
    vault = secret_store if secret_store is not None else Secrets()
    lock = threading.RLock()
    pending = set()

    def load():
        with engine.connect() as db:
            raw = db.scalar(
                select(settings.c.payload).where(settings.c.id == "routing")
            ) or {"connections": {}, "default": "", "stages": {}, "limits_k": {}}
            if "limits_k" not in raw:
                raw = {**raw, "limits_k": {}}
            return raw

    def commit(state):
        with engine.begin() as db:
            db.execute(settings.delete().where(settings.c.id == "routing"))
            db.execute(settings.insert().values(id="routing", payload=state))

    def resolve_limit_k(state, stage, override=None):
        if override is not None:
            return int(override)
        saved = state.get("limits_k") or {}
        if stage in saved and isinstance(saved[stage], int) and 1 <= saved[stage] <= 32:
            return saved[stage]
        return RECOMMENDED_LIMITS_K.get(stage, 4)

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
        effective_limits = {
            k: resolve_limit_k(state, k) for k in RECOMMENDED_LIMITS_K
        }
        return {
            **state,
            "limits_k": effective_limits,
            "recommended_limits_k": RECOMMENDED_LIMITS_K,
            "stage_kinds": STAGE_KINDS,
            "keychain": vault.backend is not None,
            "label": vault.label,
            "missing": [
                p["id"]
                for p in state["connections"].values()
                if p["storage"] == "session" and vault.account(p) not in vault.memory
            ],
            "routes": (
                {k: route_id(state, k) for k in STAGES} if state["default"] else {}
            ),
        }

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
            if any(
                k not in RECOMMENDED_LIMITS_K or not (1 <= v <= 32)
                for k, v in spec.limits_k.items()
            ):
                raise HTTPException(422, "各阶段 Token 额度须为 1 至 32 之间的整数（单位 k tokens）。")
            state.update(
                default=spec.default,
                stages={k: v.model_dump() for k, v in spec.stages.items()},
                limits_k=dict(spec.limits_k) if spec.limits_k else state.get("limits_k", {}),
            )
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
        fingerprint = digest([item, question.model_dump(exclude={"retry"})])
        retry_spec = question.retry
        is_retry = retry_spec is not None
        retry_attempt = 0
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
                original = question.model_dump(exclude={"id", "retry"})
                request_hash = digest(["dialogue", item, prompt, {
                    k: v for k, v in original.items() if k != "max_output_k_tokens"
                }])
                failed = {}
                if is_retry:
                    failed, retry_attempt = validate_retry_permission(
                        db, item, question.revision, retry_spec, expected_request=request_hash
                    )
                    if "original_question" in failed:
                        original = failed["original_question"]
                    if failed.get("operation") != "dialogue":
                        raise HTTPException(403, "仅支持同一对话操作重试。")
            state = load()
            cfg = resolve(state, question.stage)
            if route_id(state, question.stage) != question.route:
                raise HTTPException(409, "模型配置已变更，请刷新页面确认后再发送。")
            if item in pending:
                raise HTTPException(409, "此项目正在等待回复，请勿重复发送。")
            pending.add(item)
        # Reuse completed hops only when their exact inputs still match.
        replay = failed.get("completed_hops", [])
        completed = []
        calls = []
        allowed = [
            s
            for s in STAGES
            if s != "main"
            and (question.share_routes or resolve(state, s)["id"] == cfg["id"])
        ]

        def invoke(role, text, system, reason="直接答复", assignment=""):
            hop = len(completed)
            hop_hash = digest([role, text, system, assignment])
            if hop < len(replay):
                cached = replay[hop]
                if cached["hash"] != hop_hash:
                    raise HTTPException(409, "委派输入已变更。")
                completed.append(cached)
                return cached["result"]
            retry_hop = is_retry and hop == len(replay)
            if retry_hop and failed.get("input_hash") != hop_hash:
                raise HTTPException(403, "失败步骤与本次操作不一致。")
            if hop >= question.max_calls:
                raise HTTPException(409, "本轮调用预算已用完。")
            with lock:
                with engine.connect() as db:
                    if find(db, item)["revision"] != question.revision:
                        raise HTTPException(409, "研究版本已更改，已停止后续调用。")
                cur_state = load()
                if route_id(cur_state, question.stage) != question.route:
                    raise HTTPException(409, "模型配置已更新，已停止后续调用。")
                profile = resolve(state, role)
                override_k = original["max_output_k_tokens"] if role == question.stage else None
                if retry_hop:
                    override_k = retry_spec.override_limit_k or failed["limit_k"]
                effective_limit_k = resolve_limit_k(cur_state, role, override_k)
            call_id = (
                digest(["dialogue-retry", retry_spec.failed_call_id])
                if retry_hop else digest([item, question.id, hop])
            )
            entry = dict(
                id=call_id,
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
                limit_k=effective_limit_k,
                operation="dialogue", request_hash=request_hash, input_hash=hop_hash,
                intent_hash=digest(["dialogue", item, question.stage, question.text.strip()]),
                original_question=original, completed_hops=list(completed),
                is_retry=retry_hop, attempt=retry_attempt if retry_hop else 0,
                retry_of=retry_spec.failed_call_id if retry_hop else "",
                confirmed_reason=retry_spec.confirmed_reason if retry_hop else "",
                excluded_from_quota=retry_hop,
            )
            from sqlalchemy.exc import IntegrityError

            # Existing receipts are immutable. Check before opening the keychain.
            # The unique ledger ID still arbitrates racing first attempts.
            with engine.connect() as db:
                previous = db.scalar(select(ledger.c.payload).where(
                    ledger.c.id == call_id, ledger.c.item == item,
                    ledger.c.revision == question.revision,
                ))
            if previous:
                if (previous.get("status") == "完成" and previous.get("hop_result")
                    and previous["message"] == question.id
                    and previous.get("request_hash") == request_hash
                    and previous.get("input_hash") == hop_hash
                    and previous.get("limit_k") == effective_limit_k):
                    cached = previous.pop("hop_result")
                    completed.append(dict(hash=hop_hash, result=cached))
                    calls.append(previous)
                    return cached
                raise HTTPException(409, "该调用已登记，未重发，请核对账本。")
            key = vault.get(profile)
            try:
                with engine.begin() as db:
                    lease = register(db, item, question.revision, entry, text, system)
            except IntegrityError:
                raise HTTPException(409, "该请求已发出，请检查调用账本。") from None
            calls.append(entry)
            with accounting(engine, lease, entry):
                try:
                    result = ask(
                        profile,
                        key,
                        text,
                        transport,
                        system=system,
                        limit_k=effective_limit_k,
                    )
                    entry.update(
                        status="完成",
                        usage=result["usage"],
                        model=result["model"],
                        reported=result["reported"],
                    )
                    entry["hop_result"] = result
                    entry.pop("completed_hops", None)
                    entry.pop("original_question", None)
                    completed.append(dict(hash=hop_hash, result=result))
                    if assignment:
                        entry["outcome"] = result["reply"][:8000]
                except HTTPException as exc:
                    entry.update(
                        status="失败",
                        error=exc.detail, original_question=original, completed_hops=completed,
                        error_code=getattr(exc, "error_code", "provider_error"),
                        usage=getattr(exc, "usage", {}),
                    )
                    raise
            entry.pop("hop_result", None)
            return result

        try:
            result = coordinate(question, prompt, allowed, invoke)
            record = dict(
                **question.model_dump(exclude={"retry"}),
                **result,
                calls=calls,
                fingerprint=fingerprint,
                connection=cfg["name"],
                requested=cfg["model"],
                is_retry=is_retry,
                retry_of=retry_spec.failed_call_id if is_retry else "",
                created=time.time_ns() // 1_000_000,
            )
            with engine.begin() as db:
                lock_record(db, item, question.revision)
                prior = db.scalar(select(messages.c.payload).where(messages.c.id == question.id))
                if prior:
                    if prior["fingerprint"] != fingerprint:
                        raise HTTPException(409, "消息编号冲突。")
                    return prior
                db.execute(
                    messages.insert().values(id=question.id, item=item, payload=record)
                )
            return record
        finally:
            with lock:
                pending.discard(item)

    from .loop import router as loop_router

    def model_access(route, prompt, system, role="main", limit_k=None):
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
            effective_k = resolve_limit_k(state, "plan" if limit_k == "plan" else role, None if limit_k == "plan" else limit_k)
        return {
            **ask(cfg, key, prompt, transport, system=system, limit_k=effective_k),
            "connection": cfg["name"],
            "limit_k": effective_k,
        }

    def get_plan_limit_k(override=None):
        with lock:
            return resolve_limit_k(load(), "plan", override)

    model_access.plan_limit_k = get_plan_limit_k
    model_access.role_limit = lambda role: resolve_limit_k(load(), role)

    from .studio import router as studio_router

    router.include_router(studio_router(engine, model_access))
    router.include_router(loop_router(engine, model_access))
    if operations is not None:
        operations.update({"agent.message": send, "agent.delegate": send})
    return router
