"""The approved adapter writes a marker on each evaluation, including any leak."""

from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from test_charter import RUN, REQUEST, PATH, STUDIO, start, proposal, decision
from test_v05_redesign import make_client


def adapter(
    tmp_path, train="train", dev="dev", held="held", source="held", batch="held"
):
    path = tmp_path / "probe.py"
    path.write_text(
        f"""
from pathlib import Path
from visionlab.pipeline import Contract, Variant
from visionlab.acceptance import Partition, Manifest, Evidence, Measurement

def setup(project, revision):
    global parts
    parts = Manifest(
        train=Partition(ids=[{train!r}], sources=['train'], batches=['train']),
        dev=Partition(ids=[{dev!r}], sources=['dev'], batches=['dev']),
        held=Partition(ids=[{held!r}], sources=[{source!r}], batches=[{batch!r}]),
    )
    return (Contract(project=project, revision=revision, metric='acc', direction='max',
                     tolerance=0.01, manifest=parts),
            Variant(key='original', change='base', hypothesis='baseline'),
            [Variant(key='candidate', change='scale', hypothesis='accuracy improves')],
            ('dev', 'held'))

def evaluate(v, split, emit):
    with Path({str(tmp_path / "calls")!r}).open("a") as f:
        f.write(split + "\\n")
    return Measurement(metrics={{'acc': 0.8 if v.key == 'original' else 0.9}},
                       evidence=Evidence(ids=getattr(parts, split).ids))
"""
    )
    return str(path)


def wait(c, revision=1, *, pending=False):
    for _ in range(300):
        job = c.get(RUN + f"/status?revision={revision}").json()
        if job["status"] != "running":
            assert not pending, job
            return job
        if pending and job.get("review", {}).get("state") == "pending":
            return job
        time.sleep(0.05)
    pytest.fail(f"unexpected worker state: {job}")


def test_pause_reject_and_single_approval(tmp_path):
    c = start(tmp_path)
    body = dict(REQUEST, adapter=adapter(tmp_path))
    assert c.post(RUN, json=body).status_code == 202
    job = wait(c, pending=True)
    calls = tmp_path / "calls"
    assert calls.read_text().splitlines() == ["dev", "dev"]
    assert job["review"]["candidate"] == "candidate"
    assert c.post(RUN, json=body).json()["review"] == job["review"]
    assert c.post(RUN, json=dict(body, request_id="double")).status_code == 409
    assert c.post(PATH, json=proposal(c, data="other")).status_code == 409
    url = RUN + "/" + job["id"] + "/decision"
    spec = dict(
        revision=1,
        fingerprint=job["review"]["fingerprint"],
        reason="reviewed",
        action="reject",
    )
    for change, expected in [
        ({"revision": 2}, 409),
        ({"reason": " "}, 422),
        ({"fingerprint": "a" * 64}, 409),
    ]:
        assert c.post(url, json=dict(spec, **change)).status_code == expected
    assert c.post(url, json=spec).is_success
    stopped = wait(c)
    assert stopped["review"]["state"] == "rejected"
    assert calls.read_text().splitlines() == ["dev", "dev"]
    result = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=1").json()
    assert not result["outcome"] and len(result["rounds"]) == 2

    # A rejection does not consume the holdout. A new approval cannot replay the old one.
    assert c.post(RUN, json=dict(body, request_id="retry")).is_success
    new = wait(c, pending=True)
    spec["action"] = "approve"
    assert c.post(url, json=spec).status_code == 409
    url = RUN + "/" + new["id"] + "/decision"
    assert c.post(url, json=spec).status_code == 409
    spec["fingerprint"] = new["review"]["fingerprint"]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: c.post(url, json=spec).status_code, range(2)))
    assert sorted(results) == [200, 409]
    assert wait(c)["status"] == "completed"
    assert calls.read_text().splitlines() == ["dev"] * 4 + ["held"] * 2
    assert [
        e["result"] for e in c.get(PATH).json()["audit"] if e["action"] == "verify"
    ].count("approved") == 1


def test_holdout_reuse_after_restart_and_revision(tmp_path):
    c = start(tmp_path, governance_mode="autonomous")
    body = dict(REQUEST, adapter=adapter(tmp_path))
    assert c.post(RUN, json=body).is_success
    job = wait(c)
    assert job["status"] == "completed" and job["review"]["state"] == "approved"
    draft = c.post(PATH, json=proposal(c, data="new split")).json()
    assert decision(c, draft["id"]).is_success
    c, _ = make_client(tmp_path)
    calls = tmp_path / "calls"
    before = calls.read_text()
    for n, (changes, label) in enumerate(
        [
            (dict(held="held"), "样本"),
            (dict(source="held"), "源图"),
            (dict(batch="held"), "批次"),
            (dict(dev="held"), "样本"),
            (dict(held="dev", dev="other"), "样本"),
        ]
    ):
        options = dict(held="unused", source="new", batch="new")
        options.update(changes)
        run = dict(
            body, revision=2, request_id=f"r{n}", adapter=adapter(tmp_path, **options)
        )
        assert c.post(RUN, json=run).is_success
        blocked = wait(c, revision=2)
        assert blocked["status"] == "failed" and label in blocked["error"], blocked
        assert blocked["history_blocked"]
        assert calls.read_text() == before
        pending = c.get(PATH).json()["proposals"][0]
        assert pending["state"] == "pending" and pending["source"] == "probe"
        assert pending["finding"]["previous_trace"] == job["trace_id"]
        assert c.post(RUN, json=run).status_code == 409
        assert c.post(
            PATH + "/" + pending["id"] + "/decision",
            json=dict(action="reject", revision=2, reason="keep checks active"),
        ).is_success
    fresh = adapter(tmp_path, held="unused", source="new", batch="new")
    assert c.post(
        RUN, json=dict(body, revision=2, request_id="fresh", adapter=fresh)
    ).is_success
    assert wait(c, revision=2)["status"] == "completed"


def test_deadline_expires_without_holdout_access(tmp_path, monkeypatch):
    from visionlab import local_worker

    original = local_worker.run

    def short_wait(spec, publish, *, checkpoint):
        def bounded(stage, candidate, deadline):

            if stage == "verify":
                deadline = time.monotonic() + 0.1
            checkpoint(stage, candidate, deadline)

        original(spec, publish, checkpoint=bounded)

    monkeypatch.setattr(local_worker, "run", short_wait)
    c = start(tmp_path)
    assert c.post(RUN, json=dict(REQUEST, adapter=adapter(tmp_path))).is_success
    job = wait(c)
    assert job["status"] == "failed" and job["review"]["state"] == "expired"
    assert (tmp_path / "calls").read_text().splitlines() == ["dev", "dev"]
    assert (
        c.post(
            RUN + "/" + job["id"] + "/decision",
            json=dict(
                revision=1,
                action="approve",
                reason="too late",
                fingerprint=job["review"]["fingerprint"],
            ),
        ).status_code
        == 409
    )


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_invalid_setup_probe_survives_restart_and_never_waives_checks(tmp_path, action):
    c = start(tmp_path, governance_mode="autonomous", data="原始数据")
    body = dict(REQUEST, adapter=adapter(tmp_path, source="dev"))
    assert c.post(RUN, json=body).is_success
    failed = wait(c)
    assert failed["status"] == "failed" and not failed["trace_id"]
    assert not (tmp_path / "calls").exists()
    c, _ = make_client(tmp_path)
    state = c.get(PATH).json()
    (draft,) = state["proposals"]
    assert draft["evidence_id"] == failed["id"]
    assert draft["finding"]["field"] == "sources" and draft["finding"]["count"] == 1
    assert draft["diff"]["data"]["before"] == "原始数据"
    assert "源图" in draft["diff"]["data"]["after"]
    assert any(
        e["actor"] == "worker" and e["action"] == "probe" for e in state["audit"]
    )
    assert c.post(RUN, json=dict(body, request_id="pending")).status_code == 409
    current = decision(c, draft["id"], action).json()["current"]
    revision = 2 if action == "approve" else 1
    assert current["revision"] == revision
    assert (
        current["data"] == draft["diff"]["data"]["after" if revision == 2 else "before"]
    )
    assert c.post(
        RUN, json=dict(body, request_id="replay", revision=revision)
    ).is_success
    assert wait(c, revision)["probe"]["kind"] == "overlap"
    if action == "reject":
        again = c.get(PATH).json()["proposals"][0]
        assert decision(c, again["id"], "reject").is_success
    script = tmp_path / "probe.py"
    script.write_text(
        script.read_text()
        .replace("sources=['train']", "sources=[]")
        .replace("sources=['dev']", "sources=[]")
    )
    assert c.post(
        RUN, json=dict(body, request_id="missing", revision=revision)
    ).is_success
    assert wait(c, revision)["probe"]["kind"] == "missing"
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize("issue", ["seeds", "guardrail"])
def test_development_probe_stops_before_autonomous_verification(tmp_path, issue):
    rules = (
        [] if issue == "seeds" else [dict(name="recall", direction="gain", min=-0.01)]
    )
    c = start(tmp_path, governance_mode="autonomous", rules=rules)
    adapter(tmp_path)
    script = tmp_path / "probe.py"
    script.write_text(
        script.read_text().split("    return Measurement")[0]
        + """
    base = v.key == 'original'
    a,b = (0.8,0.8) if base else (0.7,1.0)
    recall = 0.8 if base else 0.6
    seeds = {'0': dict(acc=a, recall=recall), '1': dict(acc=b, recall=recall)}
    return Measurement(metrics=dict(acc=(a+b)/2, recall=recall),
                       evidence=Evidence(seeds=seeds, ids=getattr(parts, split).ids))
"""
    )
    assert c.post(RUN, json=dict(REQUEST, adapter=str(script))).is_success
    job = wait(c)
    assert job["probe"]["kind"] == issue and "review" not in job
    assert (tmp_path / "calls").read_text().splitlines() == ["dev", "dev"]
    (draft,) = c.get(PATH).json()["proposals"]
    assert draft["trace_id"] == job["trace_id"]
    assert draft["finding"]["candidate"] == "candidate"
    if issue == "seeds":
        assert draft["diff"]["rules"]["after"][0]["each"]
    else:
        assert "recall" in draft["diff"]["criteria"]["after"]
    assert decision(c, draft["id"]).is_success
