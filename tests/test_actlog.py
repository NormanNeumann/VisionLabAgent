import pytest
from sqlalchemy import select

from visionlab import agent
from visionlab.policy import Spec, confirm
from visionlab.store import act_events, connect


def test_act_events_are_visible_before_dispatch_and_survive_failure(tmp_path, monkeypatch):
    engine = connect("sqlite:///" + str(tmp_path / "agent.db"))
    confirm(engine, "demo", Spec(request="check", mode="fixture", max_actions=3, max_drop_pp=2))

    def events():
        with engine.connect() as db:
            return db.scalars(select(act_events.c.payload).order_by(act_events.c.id)).all()

    real_execute = agent.execute

    def failing_execute(*args, **kwargs):
        assert [e["phase"] for e in events()] == ["decision"]
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(agent, "execute", failing_execute)
    with pytest.raises(RuntimeError):
        agent.run(engine, "demo", steps=1)
    decision, failure = events()
    assert decision["analysis"] and decision["decision"]
    assert failure["attempt"] == decision["attempt"]
    assert failure["phase"] == "failed" and failure["error"] == "RuntimeError"
    monkeypatch.setattr(agent, "execute", real_execute)
    agent.run(engine, "demo", steps=1)
    retry, success = events()[2:]
    assert success["phase"] == "succeeded"
    assert retry["attempt"] == success["attempt"] != failure["attempt"]
    assert retry["time"] <= success["time"]
