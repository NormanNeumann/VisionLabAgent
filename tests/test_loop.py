"""No local decoder, training, external requests or VM creation. Replay cloud evidence."""

from copy import deepcopy
import json
import re
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from visionlab import gce, loop, loop_transport as wire, research
from visionlab.api import create_app
from visionlab.credentials import Secrets
from visionlab.loop_contract import checked
from visionlab.loop_policy import candidates, grade, outcome
from visionlab.store import ROOT, connect, digest

API = "/api/research"
BASE = API + "/items/dm/loops"
SPEC = dict(
    id="c" * 32,
    revision=1,
    project=gce.PROJECT,
    vm="vl-loop",
    zone=gce.ZONES[0],
    authorize_upload=True,
)
JOB = BASE + "/vl" + SPEC["id"]
STUDY = dict(
    id="dm",
    name="读码",
    question="能否减少拒读？",
    data="private.csv",
    repo="private_repo",
)
REAL = json.loads((ROOT / "docs/evidence/vl03-confirmed.json").read_text())
OLD = json.loads((ROOT / "docs/evidence/vl03-first-run.json").read_text())


def raw_for(r):
    req = wire.request_for(r)
    for step in REAL["steps"] + OLD["steps"]:
        prev = step["result"]["request"]
        if prev["recipe"] == req["recipe"] and (prev["action"] == "verify") == (
            req["action"] == "verify"
        ):
            raw = deepcopy(step["result"])
            raw.pop("passed", None)
            raw["request"] = req
            return raw
    raise AssertionError(req)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    db = connect("sqlite:///" + str(tmp_path / "app.db"))
    calls = []

    def send(r):
        calls.append((r["pending"]["recipe"], r["collect_only"]))
        return raw_for(r)

    monkeypatch.setattr(wire, "perform", send)

    def start(handler=None):
        app = create_app(
            db,
            model_transport=httpx.MockTransport(
                handler or (lambda r: pytest.fail("network"))
            ),
            secret_store=Secrets(None),
        )
        c = TestClient(app)
        c.headers["X-VisionLab"] = re.search("token='([^']+)'", c.get("/").text)[1]
        return c

    c = start()
    assert c.post(API + "/studies", json=STUDY).status_code == 200
    assert c.post(BASE, json=SPEC).status_code == 403 and not calls
    assert c.post(API + "/execution-policy", json={"gcp_enabled": True}).is_success
    yield c, start, db, calls
    db.dispose()


def status(c):
    return c.get(JOB).json()


def launch(c, **opts):
    response = c.post(BASE, json=dict(SPEC, **opts))
    assert response.status_code == 202, response.text
    return status(c)


def control(c, action, seq=None, code=200):
    token = status(c)["seq"] if seq is None else seq
    response = c.post(JOB + "/control", json=dict(action=action, seq=token))
    assert response.status_code == code, response.text
    return status(c)


def test_replay_auth_no_repeat(setup):
    c, start, _, calls = setup
    assert c.get(BASE, headers={"X-VisionLab": "invalid"}).status_code == 403
    for key, r in (("first-run", OLD), ("confirmed", REAL)):
        res = c.get(API + "/loop-examples/" + key)
        data = res.json()
        if key == "confirmed":
            rep = data.pop("replication")
            assert rep["codes"] == 240 and rep["passed"] == 5
            assert rep["total"]["correct"] == 2628 and rep["total"]["base"] == 2583
        assert data == r
        assert (
            "Cloud Shell CPU" in c.get(API + "/loop-examples/" + key + "/report").text
        )
    assert not c.get(BASE).json()
    r = launch(c)
    assert r["status"] == "candidate", r["message"]
    assert r["calls"] == 0 and len(r["steps"]) == 4
    assert [k for k, _ in calls] == ["zoom2", "smooth", "fallback", "fallback"]
    assert "519/528" in c.get(JOB + "/report").text
    assert launch(start())["steps"] == r["steps"] and len(calls) == 4
    assert c.post(BASE, json=dict(SPEC, minutes=3)).status_code == 409
    assert launch(c, id="a" * 32)["status"] == "candidate"
    assert len(c.get(BASE).json()) == 2


@pytest.mark.parametrize(
    "options,code",
    [
        (dict(authorize_upload=False), 403),
        (dict(project="other"), 403),
        (dict(vm="-R"), 422),
        (dict(zone="invalid"), 422),
        (dict(max_steps=9), 422),
        (dict(minutes=31), 422),
        (dict(max_calls=1), 422),
        (dict(share_summary=True), 422),
        (dict(planner="main"), 422),
        (dict(revision=2), 409),
        (dict(gain=True), 422),
        (dict(command="test"), 422),
    ],
)
def test_launch_guard(setup, options, code):
    c, _, _, calls = setup
    assert c.post(BASE, json=dict(SPEC, **options)).status_code == code
    assert not calls


def test_approval_cas_and_version(setup):
    c, start, _, calls = setup
    r = launch(c, mode="step")
    assert r["status"] == "waiting" and not calls
    assert c.post(BASE, json=dict(SPEC, id="b" * 32)).status_code == 409
    c = start()
    assert control(c, "approve")["pending"]["recipe"] == "smooth"
    control(c, "approve", r["seq"], 409)
    assert c.post(API + "/studies", json=dict(STUDY, revision=1)).status_code == 200
    assert control(c, "approve", code=409)["status"] == "stale"
    assert len(calls) == 1


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_control_during_action(setup, monkeypatch, action):
    c, _, _, calls = setup
    send = wire.perform

    def controlled(r):
        if not calls:
            control(c, action)
        return send(r)

    monkeypatch.setattr(wire, "perform", controlled)
    r = launch(c)
    assert len(calls) == 1 and len(r["steps"]) == 1
    if action == "pause":
        assert r["status"] == "paused"
        assert control(c, "resume")["status"] == "candidate"
    else:
        assert r["status"] == "cancelled"
        control(c, "resume", code=409)


def test_no_repeat_when_connection_lost(setup, monkeypatch):
    c, start, _, calls = setup
    send = wire.perform

    def flaky(r):
        v = send(r)
        if len(calls) == 1:
            raise TimeoutError
        return v

    monkeypatch.setattr(wire, "perform", flaky)
    assert launch(c)["status"] == "uncertain"
    c = start()
    control(c, "resume", code=409)
    assert control(c, "recover")["status"] == "candidate"
    assert calls[:3] == [("zoom2", False), ("zoom2", True), ("smooth", False)]


@pytest.mark.parametrize(
    "stage,action",
    [("consulting", "rules"), ("running", "recover"), ("planning", "resume")],
)
def test_restart_during_pending(setup, stage, action):
    c, start, db, calls = setup
    r = launch(c, mode="step")
    r.pop("live")
    r.update(status=stage)
    if stage != "running":
        r.update(pending=None)
    with db.begin() as conn:
        conn.execute(research.loops.update().values(payload=r))
    c = start()
    assert status(c)["interrupted_from"] == stage
    assert control(c, action)["status"] == "waiting"
    assert calls == ([("zoom2", True)] if stage == "running" else [])


@pytest.mark.parametrize(
    "opts,expected",
    [
        (dict(gain=19), 1),
        (dict(patience=1), 2),
        (dict(max_steps=3), 2),
        (dict(max_p95_ms=0.01, patience=2), 3),
    ],
)
def test_limits(setup, opts, expected):
    r = launch(setup[0], **opts)
    assert r["status"] == "hold" and len(r["steps"]) == expected


def test_expiry_without_new_trial(setup, monkeypatch):
    c, _, _, calls = setup
    r = launch(c, mode="step")
    monkeypatch.setattr(loop.time, "time", lambda: r["deadline"] + 1)
    assert control(c, "approve", code=409)["status"] == "expired" and not calls


@pytest.mark.parametrize(
    "fault",
    [
        "step",
        "base",
        "archive",
        "paired",
        "fresh",
        "count",
        "duplicate",
        "independent",
        "grade",
    ],
)
def test_bad_evidence(setup, monkeypatch, fault):
    def bad(r):
        x = raw_for(r)
        if "consistent" in x:
            v = x["score"]
            if fault == "step":
                x["request"]["ordinal"] = 5
            if fault == "base":
                x["reference"]["prediction_hash"] = "0" * 64
            if fault == "archive":
                x["archive"] = "f" * 64
            if fault == "paired":
                v.update(won=0, recovered=[])
            if fault == "fresh":
                x["fresh_archive"] = x["archive"]
            if fault == "count":
                v["wrong"] += 1
            if fault == "duplicate":
                v["recovered"][0] = v["recovered"][1]
            if fault == "independent":
                x["consistent"] = False
            if fault == "grade":
                v.update(wrong=1, reject=0)
        return x

    monkeypatch.setattr(wire, "perform", bad)
    r = launch(setup[0])
    assert r["status"] == ("hold" if fault in {"independent", "grade"} else "invalid")


@pytest.mark.parametrize("reply", ["fallback", "smooth", "stop"])
def test_model_is_bounded(setup, reply):
    _, start, db, calls = setup
    requests = []

    def model(req):
        requests.append(req.content.decode())
        answer = dict(
            recipe=reply,
            hypothesis="降噪",
            prediction="增加",
            falsification="减少",
            reason="低对比",
        )
        return httpx.Response(
            200,
            json=dict(
                model="plan",
                choices=[dict(message=dict(content=json.dumps(answer)))],
                usage=dict(total_tokens=88),
            ),
        )

    c = start(model)
    res = c.post(
        API + "/models",
        headers={"X-Model-Key": "sk-test-example-vl03"},
        json=dict(
            name="mock",
            protocol="chat",
            model="plan",
            url="https://example.invalid/v1/chat/completions",
            storage="session",
        ),
    )
    route = res.json()["routes"]["main"]
    r = launch(c, planner="main", max_calls=1, route=route, share_summary=True)
    assert (
        len(requests) == 1
        and "private" not in requests[0]
        and "vl-loop" not in requests[0]
    )
    assert r["calls"] == 1
    assert len(calls) == (2 if reply == "smooth" else 1)
    with db.connect() as conn:
        entry = conn.scalar(select(research.ledger.c.payload))
    assert entry["usage"]["total_tokens"] == 88
    if reply == "stop":
        assert r["status"] == "hold"
    else:
        assert r["status"] == "blocked"
        assert control(c, "rules")["status"] == "candidate"
    assert len(requests) == 1


def test_policy_reacts_and_ablation():
    steps = deepcopy(REAL["steps"][:1])
    spec = REAL["spec"]
    assert candidates(spec, steps)[0]["recipe"] == "smooth"
    steps[0]["result"]["score"]["failures"] = {"blur_2.2": 18}
    assert candidates(spec, steps)[0]["recipe"] == "sharpen"
    win = deepcopy(REAL["steps"][2])
    win["plan"]["recipe"] = "smooth3"
    assert candidates(spec, steps + [win])[0]["action"] == "ablate"
    assert candidates(dict(spec, max_steps=4), steps + [win])[0]["action"] == "stop"
    assert candidates(spec, REAL["steps"][:2])[0]["recipe"] == "fallback"
    v = win["result"]["score"]
    b = steps[0]["result"]["score"]
    assert grade(b, v, spec)
    assert "误读" in outcome(b, dict(v, wrong=1), spec)


def test_iap_uses_atomic_claim_and_collection_only(tmp_path, monkeypatch):
    run = deepcopy(REAL)
    run.update(
        spec=SPEC,
        steps=[],
        pending=REAL["steps"][0]["plan"],
        deadline=time.time() + 120,
    )
    result = raw_for(run)
    calls = []

    def fake(*args, **kw):
        calls.append(args)
        if args[0] == "instances":
            return dict(
                status="RUNNING",
                networkInterfaces=[{}],
                labels=dict(visionlab="industrial-dev"),
            )
        assert "--tunnel-through-iap" in args
        if args[0] == "ssh":
            assert "mkdir step-1.claimed" in args[3] and "timeout -k" in args[3]
            subprocess.run(["bash", "-n", "-c", args[3]], check=True)
        elif args[1].startswith("vl-loop:"):
            Path(args[2]).write_text(json.dumps(result))

    run["bundle"] = wire.bundle_id(run["seed"])
    monkeypatch.setattr(gce, "gcloud", fake)
    assert wire.perform(run) == result
    assert [x[0] for x in calls] == ["instances", "scp", "ssh", "scp"]
    calls.clear()
    assert wire.perform(dict(run, collect_only=True)) == result
    assert [x[0] for x in calls] == ["instances", "scp"]


def test_real_evidence_revalidated():
    for run in (REAL, OLD):
        for i, s in enumerate(run["steps"]):
            x = deepcopy(s["result"])
            x.pop("passed", None)
            v = checked(dict(run, steps=run["steps"][:i], pending=s["plan"]), x)
            assert digest(v) == s["hash"]


def test_worker_version_and_interrupted_monitor(setup, monkeypatch):
    c, _, _, calls = setup
    launch(c, mode="step")
    monkeypatch.setattr(wire, "bundle_id", lambda seed: "a" * 64)
    assert control(c, "approve")["status"] == "stale" and not calls


def test_optional_monitor_write_failure(setup, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(loop.tracker, "event", fail)
    assert launch(setup[0])["status"] == "candidate"


def test_expires_on_next_launch(setup, monkeypatch):
    c, _, _, calls = setup
    r = launch(c, mode="step")
    monkeypatch.setattr(loop.time, "time", lambda: r["deadline"] + 1)
    res = c.post(BASE, json=dict(SPEC, id="b" * 32, mode="step"))
    assert res.status_code == 202 and status(c)["status"] == "expired" and not calls


def test_preflight_failure_can_resume_only_without_submission(setup, monkeypatch):
    c, _, _, calls = setup
    send = wire.perform

    def fail(r):
        raise wire.NotSubmitted("未开机")

    monkeypatch.setattr(wire, "perform", fail)
    run = launch(c)
    assert (
        run["status"] == "paused"
        and not calls
        and run["attempts"][0]["state"] == "未提交"
    )
    monkeypatch.setattr(wire, "perform", send)
    run = control(c, "resume")
    assert run["status"] == "candidate"
    assert (
        len(run["attempts"]) == 5
        and run["attempts"][1]["request_hash"] == run["attempts"][0]["request_hash"]
    )
    assert "提交与恢复记录" in c.get(JOB + "/report").text


def test_failed_recovery_cannot_become_new_submission(setup, monkeypatch):
    c, _, _, _ = setup

    def fail(r):
        if r["collect_only"]:
            raise wire.NotSubmitted("无法访问实例")
        raise TimeoutError()

    monkeypatch.setattr(wire, "perform", fail)
    assert launch(c)["status"] == "uncertain"
    assert control(c, "recover")["status"] == "uncertain"
    run = control(c, "resume", code=409)
    assert [a["operation"] for a in run["attempts"]] == ["提交", "仅取回"]


def test_replication_rejects_reused_codes():
    from visionlab.replication import audit

    data = json.loads((ROOT / "docs/evidence/vl03-replicates.json").read_text())
    assert audit(data, REAL)["improved_codes"] == 45
    data["checks"][0]["codes"] = data["checks"][1]["codes"]
    with pytest.raises(ValueError):
        audit(data, REAL)


@pytest.mark.parametrize(
    "roles,budget,success",
    [
        (["verify"], 3, True),
        (["strict", "verify"], 4, True),
        (["strict", "verify"], 3, False),
        (["verify", "verify"], 4, False),
        (["unknown"], 4, False),
        (["verify"], 2, False),
    ],
)
def test_expert_decision_round(setup, roles, budget, success):
    _, start, db, calls = setup
    requests = []

    def model(req):
        requests.append(json.loads(req.content))
        i = len(requests)
        if i == 1:
            text = json.dumps(
                dict(
                    action="delegate",
                    tasks=[
                        dict(stage=role, prompt=role, reason="检查主因")
                        for role in roles
                    ],
                )
            )
        elif i == len(roles) + 2:
            text = json.dumps(
                dict(
                    recipe="smooth",
                    hypothesis="降噪",
                    prediction="增加",
                    falsification="减少",
                    reason="低对比",
                )
            )
        else:
            text = "reply-to-" + roles[i - 2]
        return httpx.Response(
            200,
            json=dict(
                model="plan",
                choices=[dict(message=dict(content=text))],
                usage=dict(total_tokens=11),
            ),
        )

    c = start(model)
    res = c.post(
        API + "/models",
        headers={"X-Model-Key": "sk-test-example-loop"},
        json=dict(
            name="mock",
            protocol="chat",
            model="plan",
            url="https://example.invalid/v1/chat/completions",
            storage="session",
        ),
    )
    route = res.json()["routes"]["main"]
    r = launch(c, planner="team", max_calls=budget, route=route, share_summary=True)
    assert r["calls"] == len(requests) == (len(roles) + 2 if success else 1)
    with db.connect() as conn:
        entries = list(conn.scalars(select(research.ledger.c.payload)))
    assert sum(x["usage"]["total_tokens"] for x in entries) == 11 * len(requests)
    assert len(calls) == (2 if success else 1)
    assert r["status"] == "blocked"
    if success:
        assert r["steps"][1]["plan"]["reviewers"] == roles
        assert all("reply-to-" + role in str(requests[-1]) for role in roles)
        if len(roles) > 1:
            assert "reply-to-strict" not in str(requests[2])
    run = control(c, "rules")
    assert run["status"] == "candidate"
    assert run["calls"] == len(requests)


def test_team_other_connection_denied(setup):
    _, start, _, calls = setup
    sent = []

    def model(req):
        sent.append(req)
        text = json.dumps(
            dict(
                action="delegate",
                tasks=[dict(stage="verify", prompt="review", reason="复核")],
            )
        )
        return httpx.Response(
            200,
            json=dict(
                model="plan", choices=[dict(message=dict(content=text))], usage={}
            ),
        )

    c = start(model)

    def add(name):
        return c.post(
            API + "/models",
            headers={"X-Model-Key": "sk-test-example-loop-" + name},
            json=dict(
                name=name,
                protocol="chat",
                model="plan",
                url="https://example.invalid/v1/chat/completions",
                storage="session",
            ),
        ).json()

    first = add("first")["default"]
    other = next(k for k in add("second")["connections"] if k != first)
    route = c.post(
        API + "/models/routes",
        json=dict(default=first, stages={"verify": dict(connection=other)}),
    ).json()["routes"]["main"]
    r = launch(c, planner="team", max_calls=4, route=route, share_summary=True)
    assert r["status"] == "blocked" and len(sent) == len(calls) == 1
    assert "private.csv" not in sent[0].content.decode()


def test_forged_group_transfer_is_rejected():
    s = REAL["steps"][1]
    raw = deepcopy(s["result"])
    raw["score"]["failures"]["clean"] = raw["score"]["failures"].pop("contrast_16")
    with pytest.raises(ValueError):
        checked(dict(REAL, steps=REAL["steps"][:1], pending=s["plan"]), raw)


def test_evidence_reports_and_worker_version():
    assert wire.bundle_id(REAL["seed"]) == REAL["bundle"]
    assert "本次没有完成新编码复验" in loop.brief(loop.example("first-run"))
    text = loop.brief(loop.example("confirmed"))
    assert "2583 → 2628" in text and "未经过 IAP" in text and "5/5" in text


def test_policy_revocation_blocks_approval_and_preserves_cancel(setup):
    c, _, _, calls = setup
    assert launch(c, mode="step")["status"] == "waiting"
    assert c.post(API + "/execution-policy", json={"gcp_enabled": False}).is_success
    assert control(c, "approve", code=403)["status"] == "paused"
    assert control(c, "cancel")["status"] == "cancelled"
    assert not calls


def test_second_server_cannot_recover_live_action(setup, monkeypatch):
    c, start, _, calls = setup
    second = start()
    send = wire.perform

    def controlled(r):
        current = status(second)
        assert current["live"] and current["status"] == "running"
        control(second, "recover", code=409)
        control(second, "pause")
        return send(r)

    monkeypatch.setattr(wire, "perform", controlled)
    assert launch(c)["status"] == "paused"
    assert len(calls) == 1 and not calls[0][1]
