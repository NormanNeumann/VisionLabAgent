"""Project accounting. Reserve in the same transaction as the unique call ID."""

from contextlib import contextmanager
import time

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from . import governance
from .leases import Lease
from .policy import Strict
from .store import digest
from .research import items, ledger


def usage_total(usage):
    u = usage or {}

    def count(*names):
        return max([0] + [u[k] for k in names if type(u.get(k)) is int])

    inp = count("input_tokens", "prompt_tokens", "promptTokenCount")
    out = count("output_tokens", "completion_tokens", "candidatesTokenCount")
    # Gemini separates thoughts from candidates. OpenAI includes them in output.
    return max(
        count("total_tokens", "totalTokenCount"),
        inp + out + count("thoughtsTokenCount"),
    )


def totals(db, owner):
    used = pending = extra = unknown = 0
    # A child may be detached or reassigned. New entries keep their original owner.
    children = {
        r["id"]
        for r in db.scalars(select(items.c.payload))
        if r.get("project") == owner
    }
    for item, payload in db.execute(select(ledger.c.item, ledger.c.payload)):
        if payload.get("budget_owner", owner if item in children else item) != owner:
            continue
        amount = usage_total(payload.get("usage"))
        if payload.get("reconciliation", {}).get("tokens") == 0:
            continue
        if payload.get("excluded_from_quota"):
            extra += amount
            continue
        usage = payload.get("usage") or {}
        complete = any(
            type(usage.get(k)) is int and usage[k] > 0
            for k in ("total_tokens", "totalTokenCount")
        ) or (
            any(
                k in usage
                for k in ("input_tokens", "prompt_tokens", "promptTokenCount")
            )
            and any(
                k in usage
                for k in ("output_tokens", "completion_tokens", "candidatesTokenCount")
            )
        )
        if amount and complete and payload.get("status") not in ("调用中", "待核对"):
            used += amount
        else:
            reserved = payload.get("reserved_tokens", 0)
            pending += max(reserved, amount)
            if not reserved:
                unknown += 1
    return dict(used=used, reserved=pending, extra=extra, unknown=unknown)


def register(db, item, revision, entry, prompt, system):
    # Acquire SQLite's write lock before the first read. MySQL uses a row lock.
    if db.dialect.name == "sqlite":
        db.execute(
            items.update().where(items.c.id == item).values(revision=items.c.revision)
        )

    def locked(key):
        row = db.scalar(
            select(items.c.payload).where(items.c.id == key).with_for_update()
        )
        if not row or row.get("lifecycle"):
            raise HTTPException(409, "项目不可用，请刷新。")
        return row

    record = locked(item)
    if record["revision"] != revision:
        raise HTTPException(409, "版本已变更，未发送请求。")
    owner = record.get("project") or item
    study = record if owner == item else locked(owner)
    if owner != item and record.get("project_revision") != study["revision"]:
        raise HTTPException(409, "参考实验属于旧任务书，请核对关联版本。")
    # Same intent can arrive with a fresh browser-generated ID. Check all
    # revisions under the item lock, including calls whose process disappeared.
    for previous in db.scalars(select(ledger.c.payload).where(ledger.c.item == item)):
        if previous.get("status") not in ("调用中", "待核对"):
            continue
        # Older ledgers did not always record the input. Never guess whether
        # an unmatched legacy call is safe to repeat.
        if not previous.get("tracked") and not previous.get("intent_hash"):
            raise HTTPException(409, "有旧版调用尚未核对，请先查看活动与账本。")
        if (
            entry.get("intent_hash")
            and previous.get("intent_hash") == entry["intent_hash"]
            or entry.get("request_hash")
            and previous.get("request_hash") == entry["request_hash"]
            or entry.get("message")
            and previous.get("message") == entry["message"]
        ):
            raise HTTPException(
                409, "同一请求正在执行或计费待核对，未再次发送。请查看活动与账本。"
            )
    entry["budget_owner"] = owner
    entry["tracked"] = True
    # UTF-8 bytes plus a framing allowance. This is a conservative estimate, not a price.
    entry["input_reserve"] = len((prompt + (system or "")).encode("utf-8")) + 256
    reserve = entry["input_reserve"] + entry["limit_k"] * 1000
    entry["reserved_tokens"] = reserve
    cap = study.get("token_budget_k")
    if cap and not entry.get("excluded_from_quota"):
        t = totals(db, owner)
        left = max(0, cap * 1000 - t["used"] - t["reserved"])
        if t["unknown"]:
            raise HTTPException(409, "存在无法核算的历史调用，请先核对账本。")
        if reserve > left:
            raise HTTPException(
                409,
                f"常规预算剩余 {left} tokens，本次需预留 {reserve}（含输入估算）。未发送，请缩减上下文或调整额度。",
            )
    db.execute(
        ledger.insert().values(
            id=entry["id"], item=item, revision=revision, payload=entry
        )
    )

    lease = Lease("model", entry["id"])
    lease.acquire(db)
    return lease


def ambiguous(code):
    return code in {
        "provider_timeout",
        "network_error",
        "invalid_response",
        "provider_http_408",
    } or code.startswith("provider_http_5")


@contextmanager
def accounting(engine, lease, entry):
    """Settle exactly one reservation. A process kill leaves it for reconciliation."""
    started = time.monotonic()

    settled = False

    def settle(db):
        nonlocal settled
        # Match the reconciliation lock order (call first, then lease).
        if db.dialect.name != "sqlite":
            db.scalar(
                select(ledger.c.id).where(ledger.c.id == entry["id"]).with_for_update()
            )
        if not lease.release(db):
            raise HTTPException(409, "该调用已经人工核对，不覆盖核对记录。")
        entry["duration"] = round((time.monotonic() - started) * 1000)
        db.execute(
            ledger.update().where(ledger.c.id == entry["id"]).values(payload=entry)
        )
        settled = True

    try:
        with lease.heartbeat(engine):
            yield settle
    finally:
        if not settled:
            if entry["status"] == "调用中" or ambiguous(entry.get("error_code", "")):
                entry.update(
                    status="待核对", error="未确认模型请求是否计费，请核对供应商账单。"
                )
            with engine.begin() as db:
                settle(db)


def pending_review(db, key, entry):
    if entry.get("status") == "待核对":
        return True
    if entry.get("status") != "调用中":
        return False
    if (
        not entry.get("tracked")
        and time.time() * 1000 < entry.get("started", 0) + 180_000
    ):
        return False
    return not Lease("model", key).live(db)


def fingerprint(item, revision, key, entry):
    return digest([item, revision, key, entry])


class Reconciliation(Strict):
    revision: int = Field(ge=1)
    call_revision: int = Field(ge=1)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed_stopped: bool
    tokens: int = Field(ge=0, le=10**12)
    reason: str = Field(min_length=1, max_length=500)


def reconcile(db, item, key, spec):
    reason = spec.reason.strip()
    if not reason or not spec.confirmed_stopped:
        raise HTTPException(422, "请核对供应商账单，确认调用已结束并填写依据。")
    governance.lock_record(db, item, spec.revision)
    entry = db.scalar(
        select(ledger.c.payload)
        .where(
            ledger.c.id == key,
            ledger.c.item == item,
            ledger.c.revision == spec.call_revision,
        )
        .with_for_update()
    )
    if (
        not entry
        or not pending_review(db, key, entry)
        or fingerprint(item, spec.call_revision, key, entry) != spec.fingerprint
    ):
        raise HTTPException(409, "该调用仍在执行、记录已变化或已核对。")
    if spec.tokens < usage_total(entry.get("usage")):
        raise HTTPException(422, "核对用量不能低于已有回执。")
    Lease("model", key).discard_stale(db)
    now = time.time_ns() // 1_000_000
    entry.update(
        status="已核账" if spec.tokens else "失败",
        reconciliation=dict(
            tokens=spec.tokens,
            reason=reason,
            at=now,
            actor="local_user",
            previous_usage=entry.get("usage", {}),
            previous_status=entry["status"],
            previous_error=entry.get("error", ""),
        ),
        usage=dict(total_tokens=spec.tokens),
        error="已按账单核对用量，未收到完整回复，未重发。"
        if spec.tokens
        else "人工核对未计费，未重发。",
        error_code="reconciled_billed" if spec.tokens else "reconciled_unbilled",
    )
    db.execute(ledger.update().where(ledger.c.id == key).values(payload=entry))
    governance.record(
        db,
        item,
        spec.call_revision,
        "billing",
        key,
        entry["error_code"],
        reason=reason,
        tokens=spec.tokens,
        fingerprint=spec.fingerprint,
    )
    return dict(id=key, status=entry["status"], tokens=spec.tokens)
