"""Isolated workbench regressions. No cloud credentials, remote jobs or live models."""

import hashlib
import json
import os
import sys
from pathlib import Path
import httpx
import pytest

from visionlab import local_worker, pipeline
from visionlab.store import ROOT
from test_v05_redesign import approve_verification, make_client, setup_model, API, STUDY, DOCS, VALID_PLAN


def run_worker(path, seconds=15):
    snapshots = []
    local_worker.run(
        dict(
            path=str(path),
            sha=hashlib.sha256(path.read_bytes()).hexdigest(),
            item="smoke",
            revision=1,
            trials=1,
            seconds=seconds,
        ),
        snapshots.append,
    )
    return pipeline.parse(snapshots[-1])


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="POSIX worker")
def test_real_digits():
    result = run_worker(ROOT / "validation/digits.py", 45)
    assert result["status"] == "已复验"
    assert result["contract"]["max_trials"] == 1
    assert result["outcome"]["reference_met"]


def test_timeout_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_PROBE_PRIVATE", "never-share")
    path = tmp_path / "spin.py"
    marker = tmp_path / "entered"
    path.write_text(
        f"""import os, time
from pathlib import Path
assert "VL_PROBE_PRIVATE" not in os.environ
assert os.getpid() != {os.getpid()}
Path({str(marker)!r}).touch()
time.sleep(45)
"""
    )
    signals = []
    killpg = os.killpg

    def counted_killpg(group, signal):
        signals.append(group)
        return killpg(group, signal)

    monkeypatch.setattr(os, "killpg", counted_killpg)
    with pytest.raises(TimeoutError):
        run_worker(path, 2)
    assert marker.exists()
    assert len(signals) == 1


BASE = API + "/items/cvstudy"
STUDIO = BASE + "/studio"


def project(tmp_path, monkeypatch, handler, budget=40):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    c, engine = make_client(tmp_path, handler)
    assert c.post(API + "/studies", json=dict(STUDY, token_budget_k=budget)).is_success
    return c, setup_model(c)["routes"]


def reply(text="ok", tokens=80):
    return httpx.Response(
        200,
        json=dict(
            model="mock",
            choices=[dict(message=dict(content=text))],
            usage=dict(total_tokens=tokens) if tokens is not None else {},
        ),
    )


def ask(routes, stage="main", **kw):
    return dict(
        dict(
            id="q",
            revision=1,
            text="diagnose",
            stage=stage,
            route=routes[stage],
            max_calls=1,
            max_output_k_tokens=1,
        ),
        **kw,
    )


def retry_for(c):
    calls = c.get(BASE + "/monitor?revision=1").json()["calls"]
    failed = next(r for r in reversed(calls) if r["status"] == "失败")
    return dict(
        failed_call_id=failed["id"],
        confirmed_reason=failed["error"],
        ack_overage_risk=True,
        override_limit_k=3,
    )


def context(c, marker):
    return c.post(
        STUDIO + "/retrieve",
        json=dict(
            revision=1,
            docs=[
                dict(name="train.py", text="train data evaluation loss model " + marker)
            ],
        ),
    ).json()["id"]


def test_budget_and_revision(tmp_path, monkeypatch):
    seen = []
    c, r = project(
        tmp_path, monkeypatch, lambda req: seen.append(req) or reply(tokens=1900), 3
    )
    assert (
        c.post(BASE + "/messages", json=ask(r, max_output_k_tokens=8)).status_code
        == 409
    )
    assert not seen
    assert c.post(BASE + "/messages", json=ask(r)).is_success
    assert c.post(
        API + "/studies", json=dict(STUDY, revision=1, token_budget_k=3)
    ).is_success
    assert (
        c.post(BASE + "/messages", json=ask(r, id="later", revision=2)).status_code
        == 409
    )
    assert c.get(BASE + "/monitor?revision=2").json()["quota"]["used"] == 1900
    assert len(seen) == 1


def test_atomic_plan_reservation(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, finish = Event(), Event()

    def handler(req):
        started.set()
        assert finish.wait(5)
        return reply(json.dumps(VALID_PLAN), None)

    c, r = project(tmp_path, monkeypatch, handler, 8)
    a, b = context(c, "A"), context(c, "B")
    body = dict(packet=a, route=r["main"], revision=1, share=True, limit_k=4)
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(c.post, STUDIO + "/plan", json=body)
        try:
            assert started.wait(3)
            assert (
                c.post(STUDIO + "/plan", json=dict(body, packet=b)).status_code == 409
            )
            assert c.delete(BASE).status_code == 409
        finally:
            finish.set()
        assert task.result().is_success
    assert c.get(BASE + "/monitor?revision=1").json()["quota"]["reserved"] >= 4000


DELEGATE = json.dumps(
    dict(
        action="delegate",
        tasks=[dict(stage="training", prompt="inspect loss", reason="check")],
    )
)


def test_each_hop_budget(tmp_path, monkeypatch):
    calls = []
    c, r = project(
        tmp_path, monkeypatch, lambda req: calls.append(req) or reply(DELEGATE, 2800), 6
    )
    res = c.post(BASE + "/messages", json=ask(r, max_calls=3))
    assert res.status_code == 409 and len(calls) == 1, res.text


def test_retry_only_failed_hop(tmp_path, monkeypatch):
    limits = []
    answers = iter([DELEGATE, "", "expert result", "reviewed"])

    def handler(req):
        limits.append(json.loads(req.content)["max_tokens"])
        return reply(next(answers))

    c, r = project(tmp_path, monkeypatch, handler)
    q = ask(r, max_calls=3)
    assert c.post(BASE + "/messages", json=q).status_code == 502
    retry = retry_for(c)
    for patch in (dict(text="different"), dict(max_calls=4), dict(share_routes=True)):
        assert (
            c.post(
                BASE + "/messages", json=dict(q, id="other", retry=retry, **patch)
            ).status_code
            == 403
        )
    result = c.post(BASE + "/messages", json=dict(q, id="retry", retry=retry))
    assert result.is_success, result.text
    assert limits == [1000, 4000, 3000, 1000]
    assert [x["excluded_from_quota"] for x in result.json()["calls"]] == [True, False]
    assert (
        c.post(BASE + "/messages", json=dict(q, id="again", retry=retry)).status_code
        == 409
    )
    assert c.get(BASE + "/monitor?revision=1").json()["quota"]["extra"] == 80


def test_wrong_operation_and_route(tmp_path, monkeypatch):
    sent = []
    c, r = project(tmp_path, monkeypatch, lambda req: sent.append(req) or reply(""))
    p = dict(packet=context(c, "A"), revision=1, route=r["main"], share=True)
    assert c.post(STUDIO + "/plan", json=p).status_code == 502
    retry = retry_for(c)
    assert c.post(BASE + "/messages", json=ask(r, retry=retry)).status_code == 403
    assert (
        c.post(STUDIO + "/plan", json=dict(p, route="changed", retry=retry)).status_code
        == 403
    )
    assert len(sent) == 1


def test_selected_snapshots_and_simulation(tmp_path, monkeypatch):
    prompts = []

    def handler(req):
        body = json.loads(req.content)
        prompts.append(body["messages"][-1]["content"])
        return reply(json.dumps(VALID_PLAN))

    c, r = project(tmp_path, monkeypatch, handler)
    a = context(c, "SNAP_A")
    plan = c.post(
        STUDIO + "/plan", json=dict(packet=a, revision=1, share=True, route=r["main"])
    ).json()
    b = context(c, "SNAP_B")
    q = ask(
        r, include_studio_evidence=True, include_studio_plan=True, plan_id=plan["id"]
    )
    assert c.post(BASE + "/messages", json=q).status_code == 409
    assert c.post(BASE + "/messages", json=dict(q, packet_id=b)).status_code == 409
    sample = c.get(STUDIO + "/templates/jsonl?revision=1").text
    trace = c.post(STUDIO + "/trace", json=dict(revision=1, text=sample)).json()
    assert trace["contract"]["simulated"] and "模拟示例" in pipeline.report(trace)
    old = sample.splitlines()
    first = json.loads(old[0])
    del first["contract"]["simulated"]
    old[0] = json.dumps(first)
    assert pipeline.parse("\n".join(old))["status"] == "模拟完成"
    q.update(packet_id=a, include_studio_trace=True, trace_id=trace["id"])
    assert c.post(BASE + "/messages", json=dict(q, trace_seq=1)).status_code == 409
    assert c.post(BASE + "/messages", json=q).is_success
    assert len(prompts) == 2 and "SNAP_A" in prompts[-1] and "SNAP_B" not in prompts[-1]
    assert "模拟示例" in prompts[-1] and "latency_ms" not in prompts[-1]


def test_reference_and_reversible_lifecycle(tmp_path, monkeypatch):
    prompts = []

    def handler(req):
        prompts.append(json.loads(req.content)["messages"][-1]["content"])
        return reply()

    c, r = project(tmp_path, monkeypatch, handler)
    assert c.post(
        API + "/experiments",
        json=dict(
            id="ref",
            project="cvstudy",
            name="ref",
            source="manual",
            observation="OLD_REF",
        ),
    ).is_success
    assert c.post(API + "/studies", json=dict(STUDY, revision=1)).is_success
    assert c.post(
        BASE + "/messages", json=ask(r, revision=2, include_evidence=True)
    ).is_success
    assert "OLD_REF" not in prompts[-1]
    for endpoint in ("/archive", "/delete"):
        assert c.post(BASE + endpoint).is_success
        assert c.get(API + "/inactive").json()[0]["name"] == STUDY["name"]
        assert c.get(BASE + "/history").status_code == 404
        assert c.post(BASE + "/restore").is_success
        assert len(c.get(BASE + "/history").json()["messages"]) == 1
        assert len(c.get(BASE + "/monitor?revision=2").json()["calls"]) == 1
        assert any(x.get("project") == "cvstudy" for x in c.get(API).json())


@pytest.mark.parametrize("kind,path", [("tree", "src"), ("blob", "src/model.py")])
def test_fixed_ref_and_file(kind, path):
    from visionlab import grounding

    urls = []

    def handler(req):
        urls.append(req.url.path)
        if "commits" in req.url.path:
            return httpx.Response(
                200, json={"sha": "a" * 40, "commit": {"tree": {"sha": "b" * 40}}}
            )
        if "trees" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        dict(path=p, size=50, mode="100644")
                        for p in ["src/model.py", "src/train.py"]
                    ]
                },
            )
        return httpx.Response(200, text="train model test loss")

    src = grounding.Search(
        revision=1,
        github=f"https://github.com/a/b/{kind}/release/{path}#L1",
        allow_public_read=True,
    )
    packet = grounding.retrieve(
        dict(STUDY, revision=1), src, httpx.MockTransport(handler)
    )
    assert urls[0].endswith("/commits/release") and packet["commit"] == "a" * 40
    assert len(packet["documents"]) == (1 if kind == "blob" else 2)


def test_exhausted_project_retry_bound_until_success(tmp_path, monkeypatch):
    from sqlalchemy import insert
    from visionlab.research import ledger

    sent = []

    def handler(req):
        sent.append(req)
        return reply("" if len(sent) == 1 else "success")

    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    c, engine = make_client(tmp_path, handler)
    assert c.post(API + "/studies", json=dict(STUDY, token_budget_k=4)).is_success
    route = setup_model(c)["routes"]
    q = ask(route)
    assert c.post(BASE + "/messages", json=q).status_code == 502
    retry = retry_for(c)
    with engine.begin() as db:
        db.execute(
            insert(ledger).values(
                id="prior",
                item="cvstudy",
                revision=1,
                payload=dict(started=1, status="完成", usage=dict(total_tokens=3920)),
            )
        )
    assert c.post(BASE + "/messages", json=dict(q, id="regular")).status_code == 409
    assert c.post(BASE + "/messages", json=dict(q, id="retry", retry=retry)).is_success
    assert len(sent) == 2
    totals = c.get(BASE + "/monitor?revision=1").json()["quota"]
    assert totals["used"] == 4000 and totals["extra"] == 80


def test_five_retry_cap_cannot_be_reset_by_new_failed_id(tmp_path, monkeypatch):
    sent = []
    c, r = project(tmp_path, monkeypatch, lambda req: sent.append(req) or reply(""))
    body = ask(r)
    for i in range(6):
        assert c.post(BASE + "/messages", json=body).status_code == 502
        body = dict(body, id="retry" + str(i), retry=retry_for(c))
    assert c.post(BASE + "/messages", json=body).status_code == 409
    assert len(sent) == 6


def test_two_trace_ids_are_not_interchangeable(tmp_path, monkeypatch):
    prompts = []

    def handler(req):
        prompts.append(json.loads(req.content)["messages"][-1]["content"])
        return reply()

    c, r = project(tmp_path, monkeypatch, handler)
    traces = []
    for trial in range(2):
        lines = []
        pipeline.drive(
            pipeline.Contract(
                project="cvstudy",
                revision=1,
                metric="accuracy",
                direction="max",
                tolerance=0.01,
            ),
            pipeline.Variant(key="b", change="baseline", hypothesis="ref"),
            [pipeline.Variant(key="c", change="candidate", hypothesis="better")],
            lambda v, split, emit: {
                "accuracy": 0.5 if v.key == "b" else 0.6 + trial / 10
            },
            lines.append,
            splits=("dev", "holdout"),
        )
        response = c.post(STUDIO + "/trace", json=dict(revision=1, text="".join(lines)))
        assert response.is_success, response.text
        traces.append(response.json())
    q = ask(r, include_studio_trace=True)
    assert c.post(BASE + "/messages", json=q).status_code == 409
    assert c.post(BASE + "/messages", json=dict(q, trace_id=traces[0]["id"])).is_success
    assert traces[0]["run"] in prompts[0] and traces[1]["run"] not in prompts[0]
    assert "用户导入" in prompts[0]


def test_mac_workbench_real_digits_and_plan_link(tmp_path, monkeypatch):
    import time

    c, r = project(tmp_path, monkeypatch, lambda req: reply(json.dumps(VALID_PLAN)))
    packet = context(c, "digits")
    plan = c.post(
        STUDIO + "/plan",
        json=dict(revision=1, route=r["main"], packet=packet, share=True),
    ).json()
    assert c.post(API + "/execution-policy", json=dict(allow_local_mac=True)).is_success
    result = c.post(
        STUDIO + "/run-local",
        json=dict(
            adapter="validation/digits.py",
            revision=1,
            authorize_local=True,
            max_trials=1,
            plan_id=plan["id"],
        ),
    )
    assert result.status_code == 202, result.text
    for _ in range(450):
        job = c.get(STUDIO + "/run-local/status?revision=1").json()
        approve_verification(c, STUDIO + "/run-local", job)
        if job["status"] != "running":
            break
        time.sleep(0.1)
    assert job["status"] == "completed", job
    log = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=1").json()
    assert log["status"] == "已复验" and log["origin"] == "本机运行"
    assert log["contract"]["plan_hash"] == plan["hash"]
    assert log["contract"]["adapter_sha256"] == job["adapter_sha256"]
    assert len([x for x in log["rounds"] if x["phase"] == "trial"]) == 1
