"""B-01 to B-06, B-08 and B-09. No paid service or external data."""

import json

import pytest

from test_charter import PATH, RUN, REQUEST, decision, start, proposal
from test_holdout import wait
from test_p0 import STUDIO
from test_v05_redesign import API, STUDY
from visionlab import design, governance, pipeline as p
from visionlab.acceptance import Manifest, Partition, Measurement, Evidence
from visionlab.store import ROOT

DRAFT = PATH + "/design"
SPEC = dict(revision=1, gain=0.05, minutes=2, trials=2)
QUESTION = "Wine 分类中，较大的邻域或标准化能否提高准确率？"
SOURCE = (ROOT / design.EXAMPLE).read_text()
TASK = dict(
    name="Wine 分类", question=QUESTION, criteria="相同分区的准确率至少提高 0.05"
)


def preview(c, **kw):
    resp = c.post(DRAFT, json=dict(SPEC, **kw))
    assert resp.is_success, resp.text
    return resp.json()


def approve(c, **kw):
    draft = preview(c, **kw)
    body = dict(
        dict(SPEC, **kw),
        fingerprint=draft["fingerprint"],
        reason="reviewed data and code",
    )
    resp = c.post(DRAFT, json=body)
    assert resp.is_success, resp.text
    amendment = resp.json()
    assert c.post(RUN, json=REQUEST).status_code == 409
    assert decision(c, amendment["id"]).status_code == 409
    url = PATH + "/" + amendment["id"] + "/budget-decision"
    assert c.post(
        url,
        json=dict(
            revision=1,
            fingerprint=amendment["budget_review"]["fingerprint"],
            action="approve",
            reason="2 min",
        ),
    ).is_success
    res = decision(c, amendment["id"])
    assert res.is_success, res.text
    return res.json()["current"]


def test_questions_follow_the_decision():
    assert set(
        governance.review(
            dict(
                question="为什么检索失败？",
                governance_mode="copilot",
                criteria="比较失败与成功查询",
            )
        )
    ) == {"data"}
    assert "repo" in governance.review(dict(question="复现公开项目的召回率"))
    assert "environment" not in governance.review(dict(question="提高查询召回"))
    assert "environment" in governance.review(dict(question="降低查询延迟"))
    assert not governance.review(
        dict(
            question="诊断漂移",
            data="日志",
            criteria="对比前后分布",
            governance_mode="copilot",
        )
    )


def test_signed_draft_only_and_no_execution_on_inspection(tmp_path):
    c = start(tmp_path, **TASK)
    marker = tmp_path / "ran"
    source = SOURCE + f"\nopen({str(marker)!r},'w').close()\n"
    draft = preview(c, source=source)
    plan = draft["diff"]["design"]["after"]
    assert not marker.exists() and not c.get(PATH).json()["proposals"]
    assert (
        c.post(
            DRAFT,
            json=dict(
                SPEC,
                source=source,
                gain=0.1,
                fingerprint=draft["fingerprint"],
                reason="changed",
            ),
        ).status_code
        == 409
    )
    assert c.post(PATH, json=proposal(c, design=plan)).status_code == 422
    assert (
        c.post(
            API + "/studies", json=dict(STUDY, id="unchecked", design=plan)
        ).status_code
        == 422
    )
    assert c.post(RUN, json=dict(REQUEST, adapter=design.EXAMPLE)).status_code == 409
    approved = approve(c, source=source)
    assert approved["design"] == plan and approved["revision"] == 2
    assert c.get(PATH).json()["questions"] == {}
    assert (
        c.post(RUN, json=dict(REQUEST, revision=2, adapter=design.EXAMPLE)).status_code
        == 409
    )
    assert not marker.exists()
    changed = c.post(PATH, json=proposal(c, question="另一个问题")).json()
    assert changed["diff"]["design"]["after"] is None


@pytest.mark.parametrize(
    "source,message",
    [
        (
            SOURCE.replace(
                '"metric": "accuracy"', '"device":"gpu","metric":"accuracy"'
            ),
            "GPU",
        ),
        ("import missing_vl_000\n" + SOURCE, "missing_vl_000"),
        (SOURCE.replace('"value": 9', '"value":5'), "DESIGN"),
        ("DESIGN = build_design()", "DESIGN"),
    ],
)
def test_resource_and_invalid_space(tmp_path, source, message):
    c = start(tmp_path)
    res = c.post(DRAFT, json=dict(SPEC, source=source))
    assert res.status_code == 422 and message in res.json()["detail"]
    assert c.post(DRAFT, json=dict(SPEC, minutes=60)).status_code == 422
    assert not c.get(PATH).json()["proposals"]


def test_rule_conflicts_before_approval(tmp_path):
    c = start(
        tmp_path,
        rules=[
            dict(name="accuracy", direction="low", unit="pp"),
            dict(name="latency", direction="cap", max=1),
        ],
    )
    res = c.post(DRAFT, json=SPEC)
    assert res.status_code == 422
    assert all(x in res.json()["detail"] for x in ("单位冲突", "方向冲突", "latency"))


def test_real_wine_pivot_and_verification(tmp_path):
    c = start(tmp_path, **TASK)
    approved = approve(c)
    assert (
        c.post(
            RUN, json=dict(REQUEST, adapter=design.EXAMPLE, revision=2, max_trials=3)
        ).status_code
        == 409
    )
    launch = dict(REQUEST, adapter=design.EXAMPLE, revision=2, max_trials=2)
    assert c.post(RUN, json=launch).is_success
    job = wait(c, 2, pending=True)
    assert job["review"]["candidate"] == "h3"
    assert job["review"]["samples"] == 36
    assert [k for k, _ in job["review"]["scores"]] == ["base", "h1", "h3"]
    url = RUN + "/" + job["id"] + "/decision"
    assert c.post(
        url,
        json=dict(
            revision=2,
            fingerprint=job["review"]["fingerprint"],
            action="approve",
            reason="frozen",
        ),
    ).is_success
    done = wait(c, 2)
    assert done["status"] == "completed", done
    trace = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=2").json()
    assert trace["contract"]["design"] == approved["design"]
    assert "出现退步" in trace["rounds"][2]["note"]
    assert trace["stop_reason"] == "confirmed"
    assert all(r["evidence"]["accuracy_recomputed"] for r in trace["rounds"])
    assert (
        trace["rounds"][-1]["metrics"]["accuracy"]
        - trace["rounds"][-2]["metrics"]["accuracy"]
        >= SPEC["gain"]
    )
    assert c.post(RUN, json=launch).json()["id"] == job["id"]


def test_no_held_evaluation_when_out_of_trials(tmp_path):
    c = start(tmp_path, **TASK)
    approve(c, trials=1)
    assert c.post(
        RUN, json=dict(REQUEST, revision=2, adapter=design.EXAMPLE)
    ).is_success
    job = wait(c, 2)
    assert job["status"] == "completed" and "review" not in job
    trace = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=2").json()
    assert trace["stop_reason"] == "trial_limit" and not trace["outcome"]
    assert len(trace["rounds"]) == 2


def protocol(trials=3):
    plan = design.compile_design(
        design.Draft(**dict(SPEC, trials=trials)),
        {},
        dict(local_mac_max_minutes=5, local_mac_max_trials=4),
    )
    manifest = Manifest(**{k: Partition(ids=[k]) for k in ("train", "dev", "held")})
    contract = p.Contract(
        project="science",
        revision=1,
        metric="accuracy",
        direction="max",
        tolerance=0,
        max_trials=trials,
        manifest=manifest,
        design=plan,
        adapter_sha256=plan.adapter_sha256,
    )
    return contract, *plan.variants()


def experiment(initial, second, final, *, trials=3):
    c, base, variants = protocol(trials)
    lines = []
    seen = []

    def measure(v, split, emit):
        score = (
            0.6
            if v.key == "base"
            else final
            if split == "held"
            else initial
            if v.key == "h1"
            else second
        )
        seen.append((v.key, split))
        return Measurement(metrics={"accuracy": score}, evidence=Evidence(ids=[split]))

    t = p.drive(c, base, variants, measure, lines.append, splits=("dev", "held"))
    assert p.parse("".join(lines)) == t
    return t, seen, lines


def test_feedback_changes_action_and_holdout_cannot_select():
    failed, first, lines = experiment(0.50, 0.7, 0.62)
    passed, second, _ = experiment(0.61, 0.7, 0.7)
    assert first == [
        ("base", "dev"),
        ("h1", "dev"),
        ("h3", "dev"),
        ("base", "held"),
        ("h3", "held"),
    ]
    assert second[2] == ("h2", "dev") and second[-1] == ("h2", "held")
    assert failed["stop_reason"] == "falsified" and passed["stop_reason"] == "confirmed"
    assert "事前设计" in p.report(failed) and "封存反例" in p.report(failed)
    candidate = json.loads(lines[4])
    candidate["variant"]["config"]["neighbors"] = 123.0
    lines[4] = json.dumps(candidate) + "\n"
    with pytest.raises(ValueError, match="反馈路径"):
        p.parse("".join(lines))


def test_budget_falsification_and_interruption_are_distinct():
    exhausted, _, _ = experiment(0.61, 0.61, 0, trials=1)
    negative, seen, _ = experiment(0.61, 0.61, 0)
    assert exhausted["stop_reason"] == "trial_limit"
    assert negative["stop_reason"] == "falsified"
    assert not any(split == "held" for _, split in seen)
    c, base, variants = protocol()
    assert all(
        sum(v.config[k] != x for k, x in base.config.items()) == 1 and v.reject_if
        for v in variants
    )
    lines = []

    def broken(*args):
        raise ValueError("adapter failure")

    with pytest.raises(ValueError, match="adapter failure"):
        p.drive(c, base, variants, broken, lines.append, splits=("dev", "held"))
    assert p.parse("".join(lines))["stop_reason"] == "insufficient_evidence"


def test_declared_resources_and_guardrail_detour(tmp_path):
    c = start(tmp_path, rules=[dict(name="accuracy", direction="high", each=True)])
    res = c.post(DRAFT, json=SPEC)
    assert res.status_code == 422 and "逐种子" in res.json()["detail"]
    plan = design.compile_design(
        design.Draft(
            **SPEC,
            source=SOURCE.replace(
                '"unit": "比例"', '"unit": "比例", "guards":["latency"]'
            ).replace(
                '"responds_to": "shortfall"',
                '"responds_to": "shortfall", "targets":["latency"]',
            ),
        ),
        {},
        dict(local_mac_max_trials=3, local_mac_max_minutes=5),
    )
    trial = dict(
        variant=dict(key="h1"),
        comparison=dict(delta=0.1, safe=False, violations=[dict(metric="latency")]),
    )
    next_variant, reason = plan.choice([trial])
    assert next_variant.key == "h2" and "latency" in reason


def test_timeout_is_distinct_from_a_counterexample():
    _, _, lines = experiment(0.5, 0.8, 0.9)
    event = json.loads(lines[2])
    end = p.Event(
        seq=3,
        run=event["run"],
        phase="error",
        kind="end",
        at=event["at"],
        timed_out=True,
    )
    trace = p.parse("".join(lines[:2]) + end.model_dump_json())
    assert trace["stop_reason"] == "time_limit" and not trace["outcome"]


def test_signed_custom_adapter_detects_code_change_and_partition_leak(tmp_path):
    source = SOURCE.replace(
        "held=held",
        "held=dev",
    )
    path = tmp_path / "custom.py"
    path.write_text(source + "\n# changed")
    c = start(tmp_path, **TASK)
    approve(c, source=source)
    req = dict(REQUEST, revision=2, adapter=str(path))
    assert c.post(RUN, json=req).status_code == 409
    path.write_text(source)
    assert c.post(RUN, json=req).is_success
    stopped = wait(c, 2)
    assert stopped["status"] == "failed" and not stopped["trace_id"]
    assert stopped["probe"]["kind"] == "overlap"
    assert c.get(PATH).json()["proposals"][0]["source"] == "probe"


def test_minimization_does_not_use_maximization_direction():
    plan = design.compile_design(
        design.Draft(
            **SPEC,
            source=SOURCE.replace('"accuracy"', '"loss"').replace('"max"', '"min"'),
        ),
        {},
        dict(local_mac_max_trials=3, local_mac_max_minutes=5),
    )
    c, _, _ = protocol()
    contract = p.Contract.model_validate(
        dict(
            c.model_dump(),
            metric="loss",
            direction="min",
            design=plan,
            adapter_sha256=plan.adapter_sha256,
            max_trials=2,
        )
    )

    def measure(v, split, emit):
        return Measurement(
            metrics={"loss": 0.15 if v.key == "base" else 0.10},
            evidence=Evidence(ids=[split]),
        )

    trace = p.drive(
        contract, *plan.variants(), measure, lambda line: None, splits=("dev", "held")
    )
    assert trace["stop_reason"] == "confirmed"
    assert len(trace["rounds"]) == 4


def test_import_cannot_claim_an_unsigned_design(tmp_path):
    c = start(tmp_path, **TASK)
    _, _, lines = experiment(0.5, 0.7, 0.7)
    first = json.loads(lines[0])
    first["contract"]["project"] = STUDY["id"]
    lines[0] = json.dumps(first) + "\n"
    assert (
        c.post(
            STUDIO + "/trace", json=dict(revision=1, text="".join(lines))
        ).status_code
        == 409
    )
