"""Committed decision and outcome events for the research monitor."""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from .store import act_events


@contextmanager
def act_attempt(engine, task, view, plan):
    attempt = uuid4().hex
    version = view["skill"]["version"]

    def record(phase, **details):
        payload = dict(
            task=task,
            version=version,
            attempt=attempt,
            action=plan["action"],
            time=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            phase=phase,
            **details,
        )
        with engine.begin() as db:
            db.execute(act_events.insert().values(payload=payload))

    previous = view["timeline"]
    analysis = previous[-1]["reflection"] if previous else "首轮检查，尚无本任务的执行结果。"
    hypothesis, prediction = view["next_checks"][plan["action"]]
    record(
        "decision",
        analysis=f"{analysis} 待检验假设：{plan.get('hypothesis', hypothesis)}",
        decision=f"选择 {plan['action']}。判据：{plan.get('prediction', prediction)}",
    )
    try:
        yield
    except Exception as exc:
        record("failed", error=type(exc).__name__)
        raise
    else:
        record("succeeded")
