"""v0.4.10: local preflight, mock semantic review and bounded evidence flow."""

import json

import pytest

from test_charter import PATH, RUN, REQUEST, start, proposal, decision
from test_design import DRAFT, SPEC, TASK, approve
from test_discovery import (
    URL,
    FIRST,
    SECOND,
    SUBMIT,
    create,
    generate,
    authorize,
    packet,
    submit,
)
from test_holdout import wait
from test_p0 import STUDIO
from test_v05_redesign import API
from visionlab import discovery, review

LIMITS = dict(
    metric="accuracy", direction="max", unit="比例", gain=0.05, minutes=2, trials=2
)
PAPER = dict(
    revision=1,
    title="方向插值研究",
    reference="本地教学材料",
    locator="方法 §2",
    excerpt="Horizontal and vertical estimates are averaged under a fixed mask.",
)
FINDING = dict(
    field="data",
    kind="missing",
    source="P1",
    quote="under a fixed mask",
    question="遮挡位置与论文一致吗？",
    impact="决定采用哪种遮挡分区。",
)


def paper(c, **kw):
    result = c.post(STUDIO + "/papers", json=dict(PAPER, **kw))
    assert result.is_success, result.text
    return result.json()["id"]


def test_b01_b03_retrieval_and_forecast():
    task = dict(
        question="如何提高检索召回，同时保持接口延迟？",
        data="已知查询集",
        requirements=dict(LIMITS, metric="recall"),
        rules=[dict(name="recall", direction="high")],
    )
    gap = review.assess(task)
    assert set(gap["questions"]) == {"rules"} and gap["status"] == "clarify"
    task["rules"].append(dict(name="latency_ms", direction="low", max=30))
    assert review.assess(task)["status"] == "ready"
    forecast = dict(
        question="复现负荷预测结果",
        rules=[dict(name="mae", direction="high", unit="kW")],
        requirements=dict(LIMITS, metric="mae", direction="min", unit="MW"),
    )
    result = review.assess(forecast)
    assert set(result["questions"]) == {"repo", "data"}
    assert {c["code"] for c in result["conflicts"]} == {"unit", "direction"}
    assert result["status"] == "blocked"


def test_b02_review_is_not_approval(tmp_path):
    c = start(tmp_path, **TASK)
    checked = c.post(
        PATH + "/review", json=dict(revision=1, requirements=LIMITS)
    ).json()
    assert "requirements" in checked["diff"] and not c.get(PATH).json()["proposals"]
    change = c.post(PATH, json=proposal(c, requirements=LIMITS)).json()
    assert decision(c, change["id"]).status_code == 409
    assert c.post(
        PATH + "/" + change["id"] + "/budget-decision",
        json=dict(
            revision=1,
            action="approve",
            reason="confirmed",
            fingerprint=change["budget_review"]["fingerprint"],
        ),
    ).is_success
    assert decision(c, change["id"]).is_success
    assert (
        c.post(PATH + "/review", json=dict(revision=1, requirements=LIMITS)).status_code
        == 409
    )
    assert c.post(RUN, json=dict(REQUEST, revision=2)).status_code == 409
    assert c.post(DRAFT, json=dict(SPEC, revision=2)).is_success
    for update in (dict(gain=0.01), dict(trials=3), dict(minutes=3)):
        assert c.post(DRAFT, json=dict(SPEC, revision=2, **update)).status_code == 422


@pytest.mark.parametrize(
    "limits,code",
    [
        (dict(isolation="sandbox"), "sandbox_unavailable"),
        (dict(device="gpu"), "device_unavailable"),
        (dict(trials=5), "policy_trials"),
        (dict(gain=1.2), "invalid_ratio"),
    ],
)
def test_b03_hard_conflicts_block_design(tmp_path, limits, code):
    c = start(tmp_path, requirements=dict(LIMITS, **limits))
    assert code in {e["code"] for e in c.get(PATH).json()["assessment"]["conflicts"]}
    assert c.post(DRAFT, json=SPEC).status_code == 422
    assert c.post(RUN, json=REQUEST).status_code == 409


def test_b03_sources_required_before_baseline(tmp_path):
    c = start(tmp_path, **TASK, requirements=dict(LIMITS, partition="sources"))
    approve(c)
    assert c.post(
        RUN, json=dict(REQUEST, revision=2, adapter="validation/wine.py")
    ).is_success
    job = wait(c, 2)
    assert job["status"] == "failed" and "sources" in job["error"]
    trace = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=2").json()
    assert not any(r["metrics"] for r in trace["rounds"])


def test_b01_model_critique_is_advisory_and_scoped(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    key = paper(c)
    assert key == paper(c)
    paper(c, excerpt="Do not send this private unselected abstract.")
    body = dict(body, mode="review", paper_ids=[key])
    draft = c.post(URL, json=body).json()
    assert draft["skill"]["stages"] == ["review", "papers"]
    assert "private unselected" not in draft["prompt"] and not sent
    assert c.post(URL, json=dict(body, paper_ids=[body["packet"]])).status_code == 422
    assert c.post(URL, json=dict(body, paper_ids=[key, key])).status_code == 422
    assert c.post(STUDIO + "/papers", json=dict(PAPER, revision=2)).status_code == 409
    assert (
        c.post(
            STUDIO + "/papers", json=dict(PAPER, excerpt="token=private-secret")
        ).status_code
        == 422
    )
    payload = authorize(c, body)
    assert c.post(URL, json=dict(payload, paper_ids=[])).status_code == 409
    replies.append(dict(findings=[FINDING]))
    result = generate(c, body)
    assert result["findings"] == [FINDING] and len(sent) == 1
    assert not c.get(PATH).json()["proposals"]
    assert (
        c.post(
            SUBMIT, json=dict(revision=1, evidence_id=result["id"], reason="not a plan")
        ).status_code
        == 409
    )
    assert generate(c, body) == result and len(sent) == 1
    assert "private unselected" not in json.dumps(sent)


def test_b01_reject_invented_evidence(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    replies.append(dict(findings=[dict(FINDING, quote="invented wording")]))
    body = dict(body, mode="review", paper_ids=[paper(c)])
    req = authorize(c, body)
    assert c.post(URL, json=req).status_code == 422
    assert c.post(URL, json=req).status_code == 409
    assert len(sent) == 1 and not c.get(STUDIO + "?revision=1").json()["hypothesis"]


def test_b04_paper_scope_and_b07_ablation(tmp_path, monkeypatch):
    c, _, replies, body = create(tmp_path, monkeypatch)
    body = dict(body, paper_ids=[paper(c)])
    results = [dict(p, evidence=["S1", "P1"]) for p in (FIRST, SECOND)]
    links = [
        dict(
            candidate=i,
            source="P1",
            quote="under a fixed mask",
            limit="仅适用于固定遮挡",
        )
        for i in [1, 2]
    ]
    answer = dict(
        experiments=results,
        paper_links=links,
        interaction=dict(first=1, second=2, reason="核查先验与偏移相互作用"),
    )
    draft = c.post(URL, json=body).json()
    for bad in [
        dict(answer, paper_links=links[:1]),
        dict(answer, paper_links=[dict(links[0], quote="fake quote"), links[1]]),
        dict(answer, interaction=dict(first=2, second=2, reason="重复因素")),
        dict(answer, experiments=[FIRST, SECOND]),
    ]:
        with pytest.raises(ValueError):
            discovery.compile_answer(
                json.dumps(bad),
                discovery.Request(**body),
                draft["prompt"],
                draft["adapter_sha256"],
                "mock",
            )
    replies.append(answer)
    result = generate(c, body)
    controls = result["ablation"]["controls"]
    assert controls["A"] == dict(controls["base"], prior=0.7)
    assert controls["B"] == dict(controls["base"], offset=1)
    assert controls["AB"] == dict(controls["A"], offset=1)
    assert len(result["design"]["space"]["factors"]) == 2
    assert result["design"]["discovery"]["evidence_digest"]
    assert result["skill"]["stages"] == ["design", "papers"]
    assert not c.get(PATH).json()["proposals"]
    submit(c, result)
    basis = c.get(PATH).json()["proposals"][0]["review_basis"]
    assert basis["papers"]["P1"]["title"] == PAPER["title"]
    assert basis["links"] == links and "excerpt" not in basis["papers"]["P1"]


def test_b06_b08_chain_rejects_grandparent(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    for rev, experiments in [
        (1, [FIRST, SECOND]),
        (
            2,
            [
                dict(FIRST, mechanism="不同的解释 A", value=0.9, evidence=["S1", "D1"]),
                dict(SECOND, mechanism="不同的解释 B", value=2, evidence=["S1", "D2"]),
            ],
        ),
    ]:
        replies.append(dict(experiments=experiments))
        submit(c, generate(c, body))
        launch = dict(
            REQUEST, revision=rev + 1, adapter=discovery.EXAMPLE, max_trials=2
        )
        assert c.post(RUN, json=launch).is_success
        done = wait(c, rev + 1)
        assert done["status"] == "completed", done
        body = dict(
            body, revision=rev + 1, packet=packet(c, rev + 1), trace=done["trace_id"]
        )
    draft = c.post(URL, json=body).json()
    prior = json.loads(draft["prompt"])["previous_rejections"]
    assert len(prior) == 2 and set(prior[0]) == {
        "revision",
        "parameter",
        "value",
        "mechanism",
    }
    assert draft["skill"]["stages"] == ["design", "pivot"]
    replies.append(
        dict(
            experiments=[
                dict(FIRST, mechanism="改名重复祖先配置", evidence=["S1", "D1"]),
                dict(SECOND, value=3, mechanism="新解释", evidence=["S1", "D2"]),
            ]
        )
    )
    assert c.post(URL, json=authorize(c, body)).status_code == 422
    assert len(sent) == 3


@pytest.mark.parametrize(
    "statement, expected",
    [
        ("cv = ts.TimeSeriesSplit(\n    gap=48, n_splits=3\n)", "gap=48"),
        ("ir = InformationRetrievalEvaluator(q, c, y)", "相关性标注"),
        ("splitter = GroupKFold(n_splits=3)", "批次"),
    ],
)
def test_evidence_local_questions(tmp_path, statement, expected):
    c = start(tmp_path)
    packet_data = c.post(
        STUDIO + "/retrieve",
        json=dict(
            revision=1,
            docs=[
                dict(name="experiment.py", text="# model data evaluation\n" + statement)
            ],
        ),
    ).json()
    info = c.get(STUDIO + "?revision=1").json()["context"][0]
    question = info["review_questions"][0]
    assert expected in question["question"] and question["source"] in [
        s["id"] for s in packet_data["excerpts"]
    ]
    assert not review.evidence_questions({"data": "指定按主体切分"}, info)
    only_comment = {
        "excerpts": [dict(name="entry.py", id="S1", text="# cv=GroupKFold(5)")]
    }
    assert not review.evidence_questions({}, only_comment)


def test_review_fields_are_explicit_and_preview_bound(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    body = dict(body, mode="review")
    preview = c.post(URL, json=body).json()
    assert json.loads(preview["prompt"])["selected_fields"] == {}
    assert (
        c.post(
            URL,
            json=dict(
                body,
                share=True,
                fingerprint=preview["fingerprint"],
                review_fields=["data"],
            ),
        ).status_code
        == 409
    )
    assert c.post(URL, json=dict(body, review_fields=["design"])).status_code == 422
    assert not sent


def test_policy_change_before_signing(tmp_path):
    c = start(tmp_path, **TASK)
    draft = c.post(DRAFT, json=SPEC).json()
    amend = c.post(
        DRAFT, json=dict(SPEC, fingerprint=draft["fingerprint"], reason="verified")
    ).json()
    vote = dict(
        revision=1,
        action="approve",
        reason="confirmed",
        fingerprint=amend["budget_review"]["fingerprint"],
    )
    assert c.post(PATH + "/" + amend["id"] + "/budget-decision", json=vote).is_success
    assert c.post(
        API + "/execution-policy",
        json=dict(allow_local_mac=True, local_mac_max_trials=1),
    ).is_success
    assert decision(c, amend["id"]).status_code == 409
    assert c.get(PATH).json()["revision"] == 1


def test_instruction_change_requires_new_preview(tmp_path, monkeypatch):
    from visionlab import literature

    c, sent, _, body = create(tmp_path, monkeypatch)
    payload = authorize(c, body)
    original = literature.skill

    def modified(spec, protocol):
        return original(spec, protocol + "请区分训练和开发数据。")

    monkeypatch.setattr(literature, "skill", modified)
    assert c.post(URL, json=payload).status_code == 409
    assert not sent


def test_semantic_review_binds_fields_and_evidence(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    key = paper(c)
    replies.append(dict(findings=[FINDING]))
    result = generate(c, dict(body, mode="review", paper_ids=[key]))
    draft = c.post(
        PATH,
        json=dict(
            proposal(c, data="相同遮挡位置，按来源隔离"), evidence_id=result["id"]
        ),
    ).json()
    assert draft["state"] == "pending" and draft["review_basis"]["findings"] == [
        FINDING
    ]
    assert c.get(PATH).json()["revision"] == 1
    assert decision(c, draft["id"]).is_success
    assert (
        c.post(
            URL,
            json=dict(
                body, mode="review", revision=2, packet=packet(c, 2), paper_ids=[key]
            ),
        ).status_code
        == 422
    )
    assert len(sent) == 1
