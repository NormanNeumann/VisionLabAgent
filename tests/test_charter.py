"""P0 continuation. Single-user API and real local runner; no outbound calls."""

from concurrent.futures import ThreadPoolExecutor
import json
import time
import pytest

from test_v05_redesign import API, STUDY, make_client, approve_verification
from test_p0 import BASE, STUDIO, context
from visionlab import pipeline as p
from visionlab.acceptance import (
    Manifest,
    Partition,
    Evidence,
    MetricGuardrail,
    Measurement,
)

PATH = BASE + "/amendments"
RUN = STUDIO + "/run-local"
REQUEST = dict(
    revision=1,
    adapter="validation/digits.py",
    authorize_local=True,
    max_trials=1,
    request_id="first",
)


def start(tmp_path, **fields):
    c, _ = make_client(tmp_path)
    assert c.post(API + "/studies", json=dict(STUDY, **fields)).is_success
    assert c.post(API + "/execution-policy", json={"allow_local_mac": True}).is_success
    return c


def proposal(c, **changes):
    state = c.get(PATH).json()
    return dict(
        revision=state["revision"],
        evidence_id=state["evidence_id"],
        reason="check a weak class",
        changes=changes,
    )


def decision(c, key, action="approve"):
    return c.post(
        PATH + "/" + key + "/decision",
        json=dict(action=action, revision=1, reason="reviewed change"),
    )


def test_amendment_atomicity_and_rollback(tmp_path):
    c = start(tmp_path)
    assert "data" in c.get(PATH).json()["questions"]
    proof = context(c, "S1")
    body = dict(proposal(c, data="source groups", token_budget_k=80), evidence_id=proof)
    assert c.post(PATH, json=dict(body, evidence_id="b" * 64)).status_code == 409
    assert c.post(PATH, json=dict(body, changes={"id": "other"})).status_code == 422
    assert (
        c.post(
            PATH,
            json=dict(
                body,
                changes={
                    "rules": [dict(name="recall", direction="range", min=2, max=1)]
                },
            ),
        ).status_code
        == 422
    )
    draft = c.post(PATH, json=body).json()
    assert draft["state"] == "pending" and draft["diff"]["token_budget_k"] == dict(
        before=20, after=80
    )
    assert c.post(PATH, json=body).status_code == 409
    assert c.post(RUN, json=REQUEST).status_code == 409
    assert c.post(API + "/studies", json=dict(STUDY, revision=1)).status_code == 409
    assert c.get(BASE + "/history").json()["current"]["revision"] == 1
    assert decision(c, draft["id"]).status_code == 409
    url = PATH + "/" + draft["id"] + "/budget-decision"
    spec = dict(revision=1, reason="approve 80k", action="approve",
                fingerprint=draft["budget_review"]["fingerprint"])
    assert c.post(url, json=dict(spec, fingerprint="0" * 64)).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        votes = list(pool.map(lambda _: c.post(url, json=spec), range(2)))
    assert sorted(r.status_code for r in votes) == [200, 409]
    assert c.get(BASE + "/history").json()["current"]["token_budget_k"] == 20
    assert c.post(RUN, json=REQUEST).status_code == 409
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: decision(c, draft["id"]), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    versions = c.get(BASE + "/history").json()["versions"]
    assert [v["token_budget_k"] for v in versions] == [80, 20]
    state = c.get(PATH).json()
    assert "data" not in state["questions"] and len(state["audit"]) == 3
    assert c.post(PATH, json=body).status_code == 409
    assert (
        c.post(
            PATH, json=dict(proposal(c, criteria="next"), evidence_id=proof)
        ).status_code
        == 409
    )


def test_reject_protects_revision_and_audit(tmp_path):
    c = start(tmp_path)
    assert (
        c.post(
            API + "/studies", json=dict(STUDY, revision=1, token_budget_k=None)
        ).status_code
        == 409
    )
    assert (
        c.post(
            API + "/studies", json=dict(STUDY, revision=1, governance_mode="autonomous")
        ).status_code
        == 409
    )
    key = c.post(PATH, json=proposal(c, token_budget_k=80)).json()["id"]
    row = decision(c, key, "reject").json()["current"]
    assert (
        row["human_override"] and row["revision"] == 1 and row["token_budget_k"] == 20
    )
    assert decision(c, key).status_code == 409
    assert c.post(BASE + "/archive").is_success and c.post(BASE + "/restore").is_success
    assert "human_override" in [e["result"] for e in c.get(PATH).json()["audit"]]


def test_copilot_and_simulation(tmp_path):
    c = start(tmp_path, governance_mode="copilot")
    assert c.post(RUN, json=REQUEST).status_code == 403
    lines = c.get(STUDIO + "/templates/jsonl?revision=1").text.splitlines()
    obj = json.loads(lines[0])
    obj["contract"]["simulated"] = False
    lines[0] = json.dumps(obj)
    record = c.post(
        STUDIO + "/trace", json=dict(revision=1, text="\n".join(lines))
    ).json()
    assert record["origin"] == "模拟示例"
    assert (
        c.post(
            PATH, json=dict(proposal(c, data="new"), evidence_id=record["id"])
        ).status_code
        == 409
    )


def test_real_run_replay_after_restart(tmp_path):
    c = start(tmp_path, rules=[dict(name="accuracy", direction="gain", min=-0.005)])
    original = c.post(RUN, json=REQUEST).json()
    assert c.post(RUN, json=REQUEST).json()["id"] == original["id"]
    assert c.post(RUN, json=dict(REQUEST, max_trials=2)).status_code == 409
    for _ in range(500):
        job = c.get(RUN + "/status?revision=1").json()
        approve_verification(c, RUN, job)
        if job["status"] != "running":
            break
        time.sleep(0.1)
    assert job["status"] == "completed", job
    c2, _ = make_client(tmp_path)
    assert c2.post(RUN, json=REQUEST).json()["status"] == "completed"
    assert c2.get(RUN + "/status?revision=1").json()["id"] == original["id"]
    audit = c2.get(PATH).json()["audit"]
    assert sorted(e["result"] for e in audit) == ["approved", "authorized", "completed", "pending"]
    trace = c2.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=1").json()
    assert trace["contract"]["checks"][0]["kind"] == "delta"
    assert all(
        r["evidence"]["accuracy_recomputed"] and r["evidence"]["weights_sha256"]
        for r in trace["rounds"]
    )
    assert trace["rounds"][0]["evidence"]["samples"] == 225
    assert trace["rounds"][-1]["evidence"]["samples"] == 899


@pytest.mark.parametrize("field", ["ids", "sources", "batches"])
def test_cross_partition_leakage(field):
    def partition(group):
        return Partition(
            **{
                k: ["same" if k == field else group]
                for k in ("ids", "sources", "batches")
            }
        )

    with pytest.raises(ValueError, match="跨分区"):
        Manifest(train=partition("train"), dev=partition("dev"), held=partition("held"))


def contract(**changes):
    return p.Contract(
        **dict(
            dict(
                project="cv",
                revision=1,
                metric="overall",
                direction="max",
                tolerance=0.0,
                max_trials=2,
                checks=[
                    MetricGuardrail(metric="overall", kind="delta", lower=5),
                    MetricGuardrail(metric="building", kind="delta", lower=3),
                    MetricGuardrail(metric="sky", kind="delta", lower=-3),
                    MetricGuardrail(metric="sky", kind="delta", lower=-5, each=True),
                    MetricGuardrail(metric="latency", kind="relative", upper=0.1),
                    MetricGuardrail(metric="memory", upper=12),
                ],
            ),
            **changes
        )
    )


def variant(k, **kw):
    return p.Variant(key=k, change=k, hypothesis="H" + k, **kw)


def result(v, split, emit):
    base = v.key == "base"
    m = dict(
        overall=70 if base else 75,
        building=70 if base else 73,
        sky=80 if base else 77,
        latency=10 if base else 11,
        memory=12,
    )
    bad = v.key == "bad" or split == "held"
    a, b = (74, 80) if bad else (75, 79)
    seeds = {"0": dict(m, sky=80 if base else a), "1": dict(m, sky=80 if base else b)}
    return Measurement(metrics=m, evidence=Evidence(seeds=seeds))


def test_feedback_priority_and_holdout_veto():
    lines = []
    t = p.drive(
        contract(),
        variant("base"),
        [
            variant("bad", priority=3),
            variant("unrelated", priority=2),
            variant("fix", priority=1, addresses=["sky"], reject_if="sky loss"),
        ],
        result,
        lines.append,
        splits=("dev", "held"),
    )
    assert [r["variant"]["key"] for r in t["rounds"]] == [
        "base",
        "bad",
        "fix",
        "base",
        "fix",
    ]
    assert "sky" in t["rounds"][2]["note"]
    assert t["outcome"]["violations"][0]["seed"] == "0"
    assert (
        not t["outcome"]["comparable"]
        and t["outcome"]["stop_reason"] == "not_confirmed"
    )
    assert p.parse("".join(lines)) == t
    tampered = list(map(json.loads, lines))
    tampered[3]["evidence"]["seeds"]["0"]["sky"] = 78
    with pytest.raises(ValueError, match="均值"):
        p.parse("\n".join(map(json.dumps, tampered)))


@pytest.mark.parametrize("fault", ["labels", "ids", "predictions", "score"])
def test_classification_recompute_requires_exact_match(fault):
    manifest = Manifest(
        train=Partition(ids=["t"]), dev=Partition(ids=["d"]), held=Partition(ids=["h"])
    )

    def evaluate(v, s, emit):
        details = dict(ids=[s], labels=[0], predictions=[0])
        score = 1.0
        if v.key == "fix":
            if fault == "score":
                score = 0.0
            else:
                details[fault] = ["x"] if fault == "ids" else [1]
        return Measurement(metrics={"accuracy": score}, evidence=Evidence(**details))

    with pytest.raises(ValueError):
        p.drive(
            contract(metric="accuracy", checks=[], manifest=manifest),
            variant("base"),
            [variant("fix")],
            evaluate,
            lambda line: None,
            splits=("d", "h"),
        )


def test_interrupted_job_must_be_reconciled(tmp_path):
    from visionlab.research import local_runs

    c, db = make_client(tmp_path)
    assert c.post(API + "/studies", json=STUDY).is_success
    token = "d" * 64
    job = dict(
        id=token,
        status="running",
        deadline=time.time() + 30,
        trace_id="",
        started=time.time(),
    )
    with db.begin() as conn:
        conn.execute(
            local_runs.insert().values(
                id=token, item="cvstudy", revision=1, active="cvstudy", payload=job
            )
        )
    status = c.get(STUDIO + "?revision=1").json()["local_job"]
    assert status["status"] == "uncertain"
    url = RUN + "/" + token + "/reconcile?revision=1"
    assert c.post(url).status_code == 403
    url += "&confirmed_stopped=true"
    assert c.post(url).status_code == 409
    with db.begin() as conn:
        conn.execute(
            local_runs.update().values(payload=dict(job, deadline=time.time() - 10))
        )
    assert c.post(url).json()["status"] == "failed"
    assert c.post(url).status_code == 409
    assert c.post(BASE + "/archive").is_success


def test_selector_cannot_read_holdout_inventory():
    manifest = Manifest(
        train=Partition(ids=["train"]),
        dev=Partition(ids=["dev"]),
        held=Partition(ids=["secret"]),
    )

    def select(view, variants):
        assert "secret" not in str(view)
        return "candidate", "first"

    def evaluate(v, s, emit):
        return Measurement(metrics={"score": 0.9}, evidence=Evidence(ids=[s]))

    p.drive(
        contract(metric="score", checks=[], manifest=manifest),
        variant("base"),
        [variant("candidate")],
        evaluate,
        lambda line: None,
        select=select,
        splits=("dev", "secret"),
    )


def test_missing_seed_and_zero_relative_base_are_not_passes():
    spec = contract(
        checks=[MetricGuardrail(metric="latency", kind="relative", upper=0.1)]
    )
    with pytest.raises(ValueError, match="正基线"):
        p.compare({"overall": 1, "latency": 0}, {"overall": 2, "latency": 1}, spec)
    with pytest.raises(ValueError, match="逐种子"):
        p.drive(
            contract(),
            variant("base"),
            [variant("fix")],
            lambda *args: result(*args).metrics,
            lambda line: None,
            splits=("dev", "held"),
        )
    with pytest.raises(ValueError, match="冲突"):
        contract(
            checks=[
                MetricGuardrail(metric="a", lower=2),
                MetricGuardrail(metric="a", upper=1),
            ]
        )


def test_adapter_draft_uses_only_selected_packet(tmp_path):
    from visionlab.preflight import inspect_source

    c = start(tmp_path, rules=[dict(name="recall", direction="gain", min=0.1)])
    packet = context(
        c, "\ndef train_model():\n    raise RuntimeError('UNTRUSTED_EXCERPT')\n"
    )
    context(c, "\ndef other_model(): pass")
    path = STUDIO + "/templates/adapter?revision=1&packet="
    assert c.get(path + "a" * 64).status_code == 409
    src = c.get(path + packet).text
    assert (
        "train_model" in src
        and "other_model" not in src
        and "UNTRUSTED_EXCERPT" not in src
    )
    assert packet in src and "recall" in src
    assert len(inspect_source(src)["issues"]) == 2
    assert inspect_source("def setup(): pass")["issues"]


def test_cloud_routes_reject_before_transport(tmp_path, monkeypatch):
    from test_loop import SPEC
    from visionlab import gce, loop_transport

    monkeypatch.setattr(
        gce, "command", lambda *_: pytest.fail("unexpected cloud command")
    )
    monkeypatch.setattr(
        loop_transport, "perform", lambda *_: pytest.fail("unexpected cloud job")
    )
    c = start(tmp_path, governance_mode="copilot")
    assert c.post(API + "/execution-policy", json=dict(gcp_enabled=True)).is_success
    assert c.post(BASE + "/loops", json=SPEC).status_code == 403
    job = dict(SPEC, mode="zxing")
    job.pop("id")
    assert c.post(BASE + "/run", json=job).status_code == 403


def test_direct_edits_only_tighten_limit(tmp_path):
    c = start(tmp_path)
    for changes in (
        dict(data="other"),
        dict(rules=[dict(name="x", direction="high")]),
        dict(token_budget_k=40),
    ):
        assert (
            c.post(
                API + "/studies", json=dict(STUDY, revision=1, **changes)
            ).status_code
            == 409
        )
    assert c.post(
        API + "/studies", json=dict(STUDY, revision=1, token_budget_k=10)
    ).is_success
    assert c.get(PATH).json()["audit"][0]["action"] == "reduce_budget"


def test_different_split_names_do_not_hide_repeated_ids():
    def evaluate(v, split, emit):
        return Measurement(metrics={"overall": 1.0}, evidence=Evidence(ids=["same"]))

    with pytest.raises(ValueError, match="重叠"):
        p.drive(
            contract(checks=[]),
            variant("base"),
            [variant("trial")],
            evaluate,
            lambda line: None,
            splits=("dev", "held"),
        )


def test_trial_limit_does_not_imply_success():
    trace = p.drive(
        contract(max_trials=1),
        variant("base"),
        [variant("bad")],
        result,
        lambda line: None,
        splits=("dev", "held"),
    )
    assert trace["stop_reason"] == "trial_limit"
    assert trace["rounds"][-1]["phase"] == "verify_base"


@pytest.mark.parametrize("changes", [dict(budget="4h"), dict(token_budget_k=None)])
def test_reject_budget_cancels_entire_amendment_after_refresh(tmp_path, changes):
    c = start(tmp_path)
    draft = c.post(PATH, json=proposal(c, data="also changed", **changes)).json()
    c, _ = make_client(tmp_path)
    gate = c.get(PATH).json()["proposals"][0]["budget_review"]
    assert decision(c, draft["id"]).status_code == 409
    url = PATH + "/" + draft["id"] + "/budget-decision"
    vote = dict(revision=1, reason="too expensive", action="reject", fingerprint=gate["fingerprint"])
    assert c.post(url, json=dict(vote, reason=" ")).status_code == 422
    result = c.post(url, json=vote).json()
    assert result["proposal"]["state"] == "rejected"
    assert result["current"]["revision"] == 1 and result["current"]["data"] == ""
    assert result["current"]["token_budget_k"] == 20
    assert decision(c, draft["id"]).status_code == 409
    assert c.post(url, json=dict(vote, action="approve")).status_code == 409
    assert any(e["action"] == "budget" and e["result"] == "rejected"
               for e in c.get(PATH).json()["audit"])
