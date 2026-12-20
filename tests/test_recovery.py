"""B-19. Real process boundaries, isolated databases and mocked paid transports."""

from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys

import httpx
import pytest
from sqlalchemy import event, select

from test_charter import start, RUN, REQUEST, PATH, proposal
from test_holdout import adapter, wait
from test_p0 import BASE, ask, project, reply, retry_for
from test_v05_redesign import make_client, setup_model, API, STUDY
from visionlab import gce, pipeline
from visionlab.research import leases, local_runs, study_artifacts
from visionlab.store import ROOT

MESSAGES = BASE + "/messages"
MONITOR = BASE + "/monitor"


def child(directory, code, expected=0):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sys
from pathlib import Path
sys.path.insert(0, "tests")
from test_charter import start, REQUEST, RUN
from test_holdout import adapter, wait
from test_p0 import BASE, ask
from test_v05_redesign import make_client, setup_model, API, STUDY
directory = Path(sys.argv[1])
"""
            + code,
            str(directory),
        ],
        cwd=ROOT,
        env=dict(os.environ, VL_DB=str(directory / "monitor.db")),
        timeout=30,
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected, result.stderr


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_other_process_decides_without_another_worker(tmp_path, action):
    c = start(tmp_path)
    assert c.post(RUN, json=dict(REQUEST, adapter=adapter(tmp_path))).is_success
    first = wait(c, pending=True)
    child(
        tmp_path,
        f"""
c, _ = make_client(directory)
job = wait(c, pending=True)
assert job["id"] == {first["id"]!r}
assert c.post(RUN, json=dict(REQUEST, adapter=str(directory / "probe.py"))).json()["id"] == job["id"]
url = RUN + "/" + job["id"] + "/decision"
vote = dict(revision=1, fingerprint=job["review"]["fingerprint"], action={action!r}, reason="verified")
assert c.post(url, json=vote).is_success
assert c.post(url, json=vote).status_code == 409
""",
    )
    last = wait(c)
    assert last["status"] == ("completed" if action == "approve" else "failed")
    assert last["trace_id"] == first["trace_id"]
    evaluations = ["dev", "dev"] + (["held", "held"] if action == "approve" else [])
    assert (tmp_path / "calls").read_text().splitlines() == evaluations


def test_abandoned_local_run_retains_partial_receipt(tmp_path):
    child(
        tmp_path,
        """
c = start(directory)
assert c.post(RUN, json=dict(REQUEST, adapter=adapter(directory))).is_success
wait(c, pending=True)
os._exit(72)
""",
        72,
    )
    c, db = make_client(tmp_path)

    def status():
        return c.get(RUN + "/status?revision=1").json()

    job = status()
    url = RUN + "/" + job["id"] + "/reconcile?revision=1&confirmed_stopped=true"
    with db.begin() as conn:
        conn.execute(leases.update().values(expires=0))
    assert status()["status"] == "uncertain"
    assert c.post(url).status_code == 409
    with db.begin() as conn:
        row = conn.scalar(select(local_runs.c.payload))
        conn.execute(local_runs.update().values(payload=dict(row, deadline=0)))
    assert c.post(url).is_success
    assert c.post(url).status_code == 409
    assert status()["review"]["state"] == "expired"
    assert (
        c.post(RUN, json=dict(REQUEST, adapter=str(tmp_path / "probe.py"))).json()[
            "status"
        ]
        == "failed"
    )
    with db.connect() as conn:
        trace = conn.scalar(
            select(study_artifacts.c.payload).where(
                study_artifacts.c.id == job["trace_id"]
            )
        )
        assert pipeline.parse(trace["text"])["status"] == "执行失败"
    assert (tmp_path / "calls").read_text().splitlines() == ["dev", "dev"]


def monitor(c):
    return c.get(MONITOR + "?revision=1").json()


def review(call, tokens):
    return (
        MONITOR + "/calls/" + call["id"] + "/reconcile",
        dict(
            revision=1,
            call_revision=call["revision"],
            fingerprint=call["fingerprint"],
            confirmed_stopped=True,
            tokens=tokens,
            reason="checked provider receipt",
        ),
    )


def test_killed_after_send_reservation_and_single_settlement(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    child(
        tmp_path,
        """
def sent(_):
    (directory / 'sent').touch()
    os._exit(73)
c, _ = make_client(directory, sent)
assert c.post(API+'/studies', json=STUDY).is_success
q = ask(setup_model(c)['routes'])
c.post(BASE + '/messages', json=q)
""",
        73,
    )
    assert (tmp_path / "sent").exists()
    c, db = make_client(tmp_path)
    assert not monitor(c)["outstanding"]
    with db.begin() as conn:
        conn.execute(leases.update().values(expires=0))
    d = monitor(c)
    (call,) = d["outstanding"]
    assert d["quota"]["reserved"] == call["reserved"] > 0
    (profile,) = c.get(API + "/models").json()["connections"].values()
    restored = c.post(
        API + "/models", json=profile, headers={"X-Model-Key": "sk-test-replacement"}
    )
    q = ask(restored.json()["routes"], id="fresh")
    assert c.post(MESSAGES, json=q).status_code == 409
    url, body = review(call, 273)
    for patch, code in [
        ({"revision": 2}, 409),
        ({"call_revision": 2}, 409),
        ({"fingerprint": "a" * 64}, 409),
        ({"confirmed_stopped": False}, 422),
        ({"tokens": -1}, 422),
        ({"reason": " "}, 422),
    ]:
        assert c.post(url, json=dict(body, **patch)).status_code == code
    other, _ = make_client(tmp_path)
    with ThreadPoolExecutor(2) as pool:
        assert sorted(
            pool.map(lambda x: x.post(url, json=body).status_code, [c, other])
        ) == [200, 409]
    d = monitor(c)
    assert (
        not d["outstanding"]
        and d["quota"]["reserved"] == 0
        and d["quota"]["used"] == 273
    )
    assert d["calls"][0]["status"] == "已核账"
    assert [
        x["tokens"] for x in c.get(PATH).json()["audit"] if x["action"] == "billing"
    ] == [273]


def test_timeout_no_retry_until_confirmed_unbilled(tmp_path, monkeypatch):
    calls = []

    def handler(req):
        calls.append(req)
        if len(calls) == 1:
            raise httpx.ReadTimeout("uncertain")
        return reply()

    c, routes = project(tmp_path, monkeypatch, handler)
    q = ask(routes)
    assert c.post(MESSAGES, json=q).status_code == 504
    (call,) = monitor(c)["outstanding"]
    retry = dict(
        failed_call_id=call["id"], confirmed_reason="timeout", ack_overage_risk=True
    )
    assert c.post(MESSAGES, json=dict(q, id="another", retry=retry)).status_code == 409
    assert (
        c.post(MESSAGES, json=dict(q, id="another", max_output_k_tokens=2)).status_code
        == 409
    )
    url, body = review(call, 0)
    assert c.post(url, json=body).is_success
    assert monitor(c)["quota"]["reserved"] == 0 and len(calls) == 1
    assert c.post(MESSAGES, json=dict(q, id="again", retry=retry_for(c))).is_success
    assert len(calls) == 2 and monitor(c)["quota"]["extra"] == 80


def test_lost_message_write_replays_paid_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    calls = []
    c, db = make_client(
        tmp_path, lambda req: calls.append(req) or reply("cached answer")
    )
    assert c.post(API + "/studies", json=STUDY).is_success
    q = ask(setup_model(c)["routes"])

    def fail_insert(conn, cursor, sql, *args):
        if sql.startswith("INSERT INTO research_messages"):
            raise RuntimeError("lost write")

    event.listen(db, "before_cursor_execute", fail_insert)
    with pytest.raises(RuntimeError, match="lost write"):
        c.post(MESSAGES, json=q)
    event.remove(db, "before_cursor_execute", fail_insert)
    assert c.post(MESSAGES, json=dict(q, text="changed")).status_code == 409
    after_restart, _ = make_client(tmp_path)
    assert after_restart.post(MESSAGES, json=q).json()["reply"] == "cached answer"
    assert len(calls) == 1 and "hop_result" not in monitor(c)["calls"][0]


def test_ambiguous_cloud_run_blocks_other_instances(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    c = start(tmp_path)
    other, _ = make_client(tmp_path)
    policy = API + "/execution-policy"
    assert c.post(policy, json=dict(gcp_enabled=True)).is_success
    spec = dict(
        revision=1,
        mode="zxing",
        vm="vl-test",
        project=gce.PROJECT,
        authorize_upload=True,
        request_id="cmd",
    )
    run = BASE + "/run"
    state = BASE + "/training?revision=1"
    sent = []

    def dropped(args):
        sent.append(args.run_id)
        raise TimeoutError()

    monkeypatch.setattr(gce, "command", dropped)
    key = c.post(run, json=spec).json()["run"]
    record = other.get(state).json()
    assert record["state"] == "uncertain" and record["job"].startswith("vl")
    assert other.post(run, json=spec).json()["run"] == key
    assert other.post(run, json=dict(spec, minutes=2)).status_code == 409
    assert other.post(run, json=dict(spec, request_id="new")).status_code == 409
    assert other.post(PATH, json=proposal(other, data="changed")).status_code == 409
    assert c.post(policy, json=dict(gcp_enabled=False)).is_success
    url = run + "/" + key + "/reconcile"
    body = dict(
        revision=1,
        confirmed_stopped=True,
        reason="checked VM",
        fingerprint=record["fingerprint"],
    )
    assert other.post(url, json=dict(body, confirmed_stopped=False)).status_code == 422
    assert other.post(url, json=body).is_success
    assert c.post(url, json=body).status_code == 409
    assert c.get(state).json()["state"] == "idle"
    assert c.post(policy, json=dict(gcp_enabled=True)).is_success
    assert c.post(run, json=spec).json()["run"] == key and sent == [key]


def test_late_response_cannot_overwrite_manual_settlement(tmp_path, monkeypatch):
    from threading import Event

    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    sent, release = Event(), Event()

    def handler(req):
        sent.set()
        assert release.wait(10)
        return reply(tokens=999)

    c, db = make_client(tmp_path, handler)
    assert c.post(API + "/studies", json=STUDY).is_success
    q = ask(setup_model(c)["routes"])
    second, _ = make_client(tmp_path)
    with ThreadPoolExecutor(1) as pool:
        response = pool.submit(c.post, MESSAGES, json=q)
        try:
            assert sent.wait(10)
            assert monitor(second)["outstanding"] == []
            with db.begin() as conn:
                conn.execute(leases.update().values(expires=0))
            (call,) = monitor(second)["outstanding"]
            url, body = review(call, 120)
            assert second.post(url, json=body).is_success
        finally:
            release.set()
        assert response.result().status_code == 409
    assert monitor(c)["quota"]["used"] == 120


def test_recover_completed_trace_after_supervisor_crash(tmp_path):
    child(
        tmp_path,
        """
from visionlab import local_worker
original = local_worker.run
def crash(*args, **kwargs):
    original(*args, **kwargs)
    os._exit(74)
local_worker.run = crash
c = start(directory, governance_mode="autonomous")
assert c.post(RUN, json=dict(REQUEST, adapter=adapter(directory))).is_success
wait(c)
""",
        74,
    )
    c, db = make_client(tmp_path)
    with db.begin() as conn:
        job = conn.scalar(select(local_runs.c.payload))
        conn.execute(local_runs.update().values(payload=dict(job, deadline=0)))
        conn.execute(leases.update().values(expires=0))
    path = RUN + "/" + job["id"] + "/reconcile?revision=1&confirmed_stopped=true"
    result = c.post(path).json()
    assert result["status"] == "completed" and result["trace_id"] == job["trace_id"]
    assert (tmp_path / "calls").read_text().splitlines() == [
        "dev",
        "dev",
        "held",
        "held",
    ]


def test_cloud_live_owner_and_vm_reservation(tmp_path, monkeypatch):
    from threading import Event

    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    c = start(tmp_path)
    other, _ = make_client(tmp_path)
    assert c.post(API + "/studies", json=dict(STUDY, id="peer")).is_success
    assert c.post(API + "/execution-policy", json=dict(gcp_enabled=True)).is_success
    spec = dict(
        revision=1,
        mode="zxing",
        vm="vl-test",
        project=gce.PROJECT,
        authorize_upload=True,
        request_id="cmd",
    )
    sent, release = Event(), Event()
    calls = []

    def running(args):
        calls.append(args)
        sent.set()
        assert release.wait(10)

    monkeypatch.setattr(gce, "command", running)
    with ThreadPoolExecutor(1) as pool:
        response = pool.submit(c.post, BASE + "/run", json=spec)
        try:
            assert sent.wait(10)
            record = other.get(BASE + "/training?revision=1").json()
            assert (
                record["state"] == "running" and calls[0].reserved_job == record["job"]
            )
            body = dict(
                revision=1,
                confirmed_stopped=True,
                reason="live",
                fingerprint=record["fingerprint"],
            )
            assert (
                other.post(
                    BASE + "/run/" + record["run"] + "/reconcile", json=body
                ).status_code
                == 409
            )
            assert other.post(API + "/items/peer/run", json=spec).status_code == 409
        finally:
            release.set()
        key = response.result().json()["run"]
    assert other.post(BASE + "/run", json=spec).json()["run"] == key
    assert len(calls) == 1


def test_plan_transport_lost_no_automatic_retry(tmp_path, monkeypatch):
    from test_p0 import context, STUDIO

    seen = []
    c, routes = project(
        tmp_path, monkeypatch, lambda req: seen.append(req) or httpx.Response(503)
    )
    spec = dict(revision=1, route=routes["main"], packet=context(c, "A"), share=True)
    assert c.post(STUDIO + "/plan", json=spec).status_code == 502
    assert c.post(STUDIO + "/plan", json=spec).status_code == 409
    assert c.get(STUDIO + "?revision=1").json()["failed_plans"] == []
    (call,) = monitor(c)["outstanding"]
    url, body = review(call, 874)
    assert c.post(url, json=body).is_success
    assert c.post(STUDIO + "/plan", json=spec).status_code == 409
    assert len(seen) == 1 and monitor(c)["quota"]["used"] == 874


def test_lost_ownership_during_upload_fences_remote_launch(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from visionlab.leases import Lease

    _, engine = make_client(tmp_path)
    owner = Lease("cloud", "job")
    with engine.begin() as db:
        owner.acquire(db)
    commands = []

    def fake(*args, **kwargs):
        commands.append(args[0])
        if args[0] == "instances":
            return dict(
                status="RUNNING",
                labels={"visionlab": "industrial-dev"},
                networkInterfaces=[{}],
            )
        if args[0] == "scp":
            with engine.begin() as db:
                db.execute(leases.update().values(expires=0))
                Lease("cloud", "job").discard_stale(db)

    def guard():
        with engine.connect() as db:
            owner.guard(db)

    monkeypatch.setattr(gce, "gcloud", fake)
    bundle = tmp_path / ("vl" + "8" * 32)
    bundle.mkdir()
    with pytest.raises(HTTPException) as error:
        gce.remote_run("vl-test", gce.ZONES[0], bundle, zxing=True, before_send=guard)
    assert error.value.status_code == 409
    assert commands == ["instances", "scp"]


def test_heartbeat_renews_only_current_owner(tmp_path, monkeypatch):
    import time
    from visionlab import leases as workers
    from fastapi import HTTPException

    _, engine = make_client(tmp_path)
    monkeypatch.setattr(workers, "TTL", 4)
    owner, successor = workers.Lease("loop", "run"), workers.Lease("loop", "run")
    with engine.begin() as db:
        owner.acquire(db)
        initial = db.scalar(select(leases.c.expires))
    with owner.heartbeat(engine):
        limit = time.monotonic() + 5
        while True:
            with engine.connect() as db:
                if db.scalar(select(leases.c.expires)) > initial:
                    break
            assert time.monotonic() < limit
            time.sleep(0.05)
        with engine.begin() as db:
            db.execute(leases.update().values(expires=0))
            successor.acquire(db)
            with pytest.raises(HTTPException):
                owner.guard(db)
            assert not owner.release(db)
            successor.guard(db)


def test_approved_training_request_cannot_be_reopened(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    calls = []
    monkeypatch.setattr(gce, "command", calls.append)
    c = start(tmp_path)
    assert c.post(API + "/execution-policy", json=dict(gcp_enabled=True)).is_success
    spec = dict(
        revision=1,
        mode="screw",
        vm="vl-test",
        project=gce.PROJECT,
        authorize_upload=True,
        request_id="train",
        data="/tmp/not-uploaded",
    )
    req = c.post(BASE + "/run", json=spec).json()
    assert c.post(BASE + "/run", json=spec).json() == req
    vote = dict(
        revision=1, action="approve", fingerprint=req["fingerprint"], reason="mock"
    )
    assert c.post(BASE + "/training/" + req["id"] + "/decision", json=vote).is_success
    assert c.post(BASE + "/run", json=spec).status_code == 409
    assert len(calls) == 1


def test_completion_between_status_read_and_lease_check(tmp_path, monkeypatch):
    """Polling must not turn an already committed result into an orphan."""
    from visionlab.leases import Lease

    c, engine = make_client(tmp_path)
    assert c.post(API + "/studies", json=STUDY).is_success
    job = dict(id="a" * 64, status="running", started=1)
    lease = Lease("local", job["id"])
    with engine.begin() as db:
        lease.acquire(db)
        db.execute(local_runs.insert().values(
            id=job["id"], item=STUDY["id"], revision=1, active=STUDY["id"], payload=job
        ))
    live = Lease.live

    def finish_before_check(self, db):
        with engine.begin() as writer:
            assert lease.release(writer)
            writer.execute(local_runs.update().where(local_runs.c.id == job["id"]).values(
                active=None, payload=dict(job, status="completed", trace_id="final")
            ))
        return live(self, db)

    monkeypatch.setattr(Lease, "live", finish_before_check)
    result = c.get(RUN + "/status?revision=1").json()
    assert result["status"] == "completed" and result["trace_id"] == "final"
