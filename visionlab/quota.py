"""Project accounting. Reserve in the same transaction as the unique call ID."""

from fastapi import HTTPException
from sqlalchemy import select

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
        if amount and complete:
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
    entry["budget_owner"] = owner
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
