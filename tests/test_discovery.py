"""B-04/05/06/08/09. Simulated provider, real signed CPU runs and paired receipts."""

import json

import httpx
import pytest

from test_charter import PATH, REQUEST, RUN
from test_p0 import STUDIO, BASE, reply
from test_holdout import wait
from test_v05_redesign import API, STUDY, make_client, setup_model
from visionlab import discovery, pipeline
from visionlab.store import ROOT

URL = STUDIO + "/hypotheses"
SUBMIT = PATH + "/hypotheses"
FIRST = dict(
    mechanism="中心灰度集中，训练均值能抑制局部噪声",
    evidence=["S1"],
    rationale="先排查先验收缩",
    confound="保持同一训练集与遮挡位置",
    parameter="prior",
    value=0.7,
    gain=0.1,
)
SECOND = dict(
    FIRST, mechanism="邻域整体偏暗，灰度补偿能纠偏", parameter="offset", value=1.0
)
IDEA = dict(
    mechanism="笔画方向影响空间插值误差",
    evidence=["S1"],
    rationale="对称邻域可能丢失方向",
    confound="固定遮挡坐标",
    baseline="开发集左右均值",
    intervention="改为沿笔画插值",
    prediction="RMSE 降低 0.3",
    reject_if="下降小于 0.3",
    requires="方向估计器",
)
SOURCE = (ROOT / discovery.EXAMPLE).read_text()


def create(tmp_path, monkeypatch, budget=100):
    sent, replies = [], []

    def handler(request):
        sent.append(json.loads(request.content))
        result = replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return reply(json.dumps(result, ensure_ascii=False))

    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    c, engine = make_client(tmp_path, handler)
    task = dict(
        STUDY,
        token_budget_k=budget,
        question="如何降低中心像素重建误差，同时限制偏差？",
        criteria="控制 MAE 与灰度偏差",
        rules=[
            dict(name="rmse", direction="low", unit="灰度级"),
            dict(name="mae", direction="low", max=4.5),
            dict(name="bias", direction="range", min=-1.0, max=1.0),
        ],
    )
    assert c.post(API + "/studies", json=task).is_success
    assert c.post(API + "/execution-policy", json={"allow_local_mac": True}).is_success
    route = setup_model(c)["routes"]["main"]
    return (
        c,
        sent,
        replies,
        dict(
            revision=1,
            packet=packet(c, 1),
            mode="builtin",
            route=route,
            limit_k=3,
            gain=0.05,
            trials=2,
            minutes=2,
        ),
    )


def packet(c, revision, extra=""):
    doc = dict(
        name="README.md",
        text="Digits data: 中心遮挡，左右与上下灰度不对称，训练均值可作先验。" + extra,
    )
    return c.post(
        STUDIO + "/retrieve", json=dict(revision=revision, docs=[doc])
    ).json()["id"]


def authorize(c, body):
    preview = c.post(URL, json=body)
    assert preview.is_success, preview.text
    return dict(body, share=True, fingerprint=preview.json()["fingerprint"])


def generate(c, body):
    res = c.post(URL, json=authorize(c, body))
    assert res.is_success, res.text
    return res.json()


def submit(c, result):
    revision = result["revision"]
    request = dict(revision=revision, reason="核对实验依据", evidence_id=result["id"])
    resp = c.post(SUBMIT, json=request)
    assert resp.status_code == 201, resp.text
    proposal = resp.json()
    assert c.post(SUBMIT, json=request).status_code == 409
    path = PATH + "/" + proposal["id"]
    vote = dict(revision=revision, reason="reviewed", action="approve")
    assert c.post(path + "/decision", json=vote).status_code == 409
    assert c.post(
        path + "/budget-decision",
        json=dict(vote, fingerprint=proposal["budget_review"]["fingerprint"]),
    ).is_success
    assert c.post(path + "/decision", json=vote).is_success


def test_real_rejection_pivot_freeze(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    replies.append(dict(experiments=[FIRST, SECOND]))
    launch = dict(REQUEST, adapter=discovery.EXAMPLE, max_trials=2)
    assert c.post(RUN, json=launch).status_code == 409
    result = generate(c, body)
    assert not c.get(PATH).json()["proposals"]
    assert generate(c, body) == result and len(sent) == 1
    assert c.get(STUDIO + "?revision=1").json()["hypothesis"] == [result]
    submit(c, result)
    assert c.post(URL, json=body).status_code == 409
    assert c.post(RUN, json=dict(launch, revision=2)).is_success
    job = wait(c, 2)
    assert job["status"] == "completed", job
    path = STUDIO + "/trace/" + job["trace_id"] + "?revision=2"
    trace = c.get(path).json()
    assert c.get(STUDIO + "?revision=2").json()["trace"][0]["can_pivot"] is True
    assert trace["stop_reason"] == "falsified" and not trace["outcome"]
    body = dict(body, revision=2, packet=packet(c, 2), trace=job["trace_id"])
    preview = c.post(URL, json=body).json()
    prompt_payload = json.loads(preview["prompt"])
    evidence = prompt_payload["counterexamples"]
    assert evidence["D1"]["violated"] and evidence["D2"]["delta"] < 0
    prior_opts = prompt_payload["parameter_options"]["prior"]
    assert 0.1 in prior_opts["forbidden_values"] and 0.7 in prior_opts["forbidden_values"]
    assert 0.7 not in prior_opts["increase_candidates"]
    assert 0.0 in prior_opts["decrease_candidates"]
    assert all(
        x not in preview["prompt"]
        for x in ("manifest", "held", "estimates", "def setup")
    )
    third = dict(
        FIRST,
        mechanism="左右邻域的误差可被垂直信息抵消",
        parameter="vertical",
        value=0.5,
        gain=0.2,
        evidence=["S1", "D1"],
        targets=["bias"],
        rationale="强先验导致退步，优先保留局部结构",
    )
    fourth = dict(
        SECOND,
        mechanism="先验冲淡局部结构",
        parameter="prior",
        value=0,
        gain=0.1,
        evidence=["S1", "D2"],
    )
    replies.append(dict(experiments=[third, fourth]))
    pivot = generate(c, body)
    for bad in [
        dict(third, value=0.7, parameter="prior"),
        dict(third, mechanism=FIRST["mechanism"]),
        dict(third, evidence=["S1"]),
    ]:
        with pytest.raises(ValueError):
            discovery.compile_answer(
                json.dumps(dict(experiments=[bad, fourth])),
                discovery.Request(**body),
                preview["prompt"],
                preview["adapter_sha256"],
                "mock",
            )
    submit(c, pivot)
    assert c.post(RUN, json=dict(launch, revision=3)).is_success
    job = wait(c, 3, pending=True)
    assert job["review"]["candidate"] == "h1"
    vote = dict(
        action="approve",
        reason="freeze",
        revision=3,
        fingerprint=job["review"]["fingerprint"],
    )
    assert c.post(RUN + "/" + job["id"] + "/decision", json=vote).is_success
    done = wait(c, 3)
    assert done["status"] == "completed", done
    trace = c.get(STUDIO + "/trace/" + done["trace_id"] + "?revision=3").json()
    assert trace["stop_reason"] == "confirmed"
    assert all(r["evidence"]["regression_recomputed"] for r in trace["rounds"])
    assert (
        c.post(
            URL,
            json=dict(body, revision=3, packet=packet(c, 3), trace=done["trace_id"]),
        ).status_code
        == 422
    )
    assert "强先验导致退步" in pipeline.report(trace)
    assert c.get(STUDIO + "?revision=3").json()["trace"][0]["can_pivot"] is False


def test_open_ideas_and_evidence_pause(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    body = dict(body, mode="ideas")
    replies.extend(
        [
            dict(pause="请补充不同笔画方向的开发误差分布，以区分偏差与方差"),
            dict(
                ideas=[
                    IDEA,
                    dict(
                        IDEA,
                        mechanism="背景像素拉低整体估计",
                        intervention="分层估计背景",
                    ),
                ]
            ),
        ]
    )
    pause = generate(c, body)
    assert "pause" in pause
    result = generate(
        c, dict(body, packet=packet(c, 1, "开发误差按方向分层后差异明显"))
    )
    assert result["ideas"][0] == IDEA and "design" not in result
    for r in [pause, result]:
        assert (
            c.post(
                SUBMIT, json=dict(revision=1, evidence_id=r["id"], reason="review")
            ).status_code
            == 409
        )
    assert not c.get(PATH).json()["proposals"]


@pytest.mark.parametrize(
    "bad",
    [
        dict(evidence=["S99"]),
        dict(value=0.712),
        dict(value=0.70000000001),
        dict(value=1.1),
        dict(value=True),
        dict(mechanism=SECOND["mechanism"]),
        dict(parameter="command"),
        dict(value=0.1),
        dict(gain=0.01),
        dict(code="raise SystemExit"),
        dict(targets=["fake"]),
    ],
)
def test_invalid_answer_is_billed_once_and_never_executable(tmp_path, monkeypatch, bad):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    replies.append(dict(experiments=[dict(FIRST, **bad), SECOND]))
    payload = authorize(c, body)
    assert c.post(URL, json=payload).status_code == 422
    assert c.post(URL, json=payload).status_code == 409
    assert len(sent) == 1 and not c.get(STUDIO + "?revision=1").json()["hypothesis"]
    call = c.get(BASE + "/monitor?revision=1").json()["calls"][0]
    assert call["status"] == "失败" and call["usage"]["total_tokens"] == 80


def test_custom_declaration_consent_and_budget(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch, budget=1)
    marker = tmp_path / "ran"
    source = SOURCE + f"\nopen({str(marker)!r},'w').close()\n"
    body = dict(body, mode="custom", source=source)
    assert (
        c.post(
            URL, json=dict(body, source=source.replace('"rmse"', '"accuracy"'))
        ).status_code
        == 422
    )
    approved = authorize(c, body)
    for update in [
        dict(source=source + "\n"),
        dict(limit_k=4),
        dict(gain=1),
        dict(fingerprint=None),
        {},
    ]:
        assert c.post(URL, json=dict(approved, **update)).status_code == 409
    assert not sent and not marker.exists()


def test_ambiguous_provider_does_not_auto_retry(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    replies.append(httpx.ReadTimeout("lost"))
    assert c.post(URL, json=authorize(c, body)).is_error
    assert c.post(URL, json=authorize(c, dict(body, limit_k=5))).status_code == 409
    assert len(sent) == 1
    assert c.get(BASE + "/monitor?revision=1").json()["calls"][0]["status"] == "待核对"


def test_bridge_only_same_open_mechanisms_and_packet(tmp_path, monkeypatch):
    c, sent, replies, body = create(tmp_path, monkeypatch)
    proposals = [dict(IDEA, mechanism=p["mechanism"]) for p in (FIRST, SECOND)]
    replies.append(dict(ideas=proposals))
    origin = generate(c, dict(body, mode="ideas"))
    spec = dict(body, idea_id=origin["id"])
    assert (
        c.post(URL, json=dict(spec, packet=packet(c, 1, "different"))).status_code
        == 422
    )
    assert c.post(URL, json=dict(spec, idea_id=body["packet"])).status_code == 422
    draft = c.post(URL, json=spec).json()
    assert json.loads(draft["prompt"])["ideas"] == proposals
    with pytest.raises(ValueError, match="开放假设"):
        discovery.compile_answer(
            json.dumps(dict(experiments=[FIRST, dict(SECOND, mechanism="替换")])),
            discovery.Request(**spec),
            draft["prompt"],
            draft["adapter_sha256"],
            "mock",
        )
    replies.append(dict(experiments=[FIRST, SECOND]))
    result = generate(c, spec)
    assert result["design"]["discovery"]["idea_id"] == origin["id"]
    assert len(sent) == 2


def test_prediction_thresholds_and_multiple_guards(tmp_path, monkeypatch):
    c, _, replies, body = create(tmp_path, monkeypatch)
    third = dict(
        SECOND,
        mechanism="垂直信息降低偏差",
        parameter="vertical",
        value=0.5,
        targets=["mae", "bias"],
        gain=0.25,
    )
    replies.append(dict(experiments=[FIRST, dict(SECOND, targets=["mae"]), third]))
    design = pipeline.Design.model_validate(generate(c, body)["design"])
    diff = dict(safe=True, delta=0.15, violations=[])
    assert design.passes(diff, "h1") and not design.passes(diff, "h3")
    failed = dict(
        diff, safe=False, violations=[dict(metric=m) for m in ("mae", "bias")]
    )
    chosen, reason = design.choice([dict(variant={"key": "h1"}, comparison=failed)])
    assert chosen.key == "h3" and "bias" in reason and "mae" in reason


def test_recompute_regression_rejects_forged_scores():
    from visionlab.acceptance import Evidence, validate_result
    from types import SimpleNamespace

    contract = pipeline.Contract(
        project="study", revision=1, metric="rmse", direction="min", tolerance=0
    )
    ev = Evidence(ids=["a", "b"], targets=[1, 3], estimates=[2, 2])
    result = SimpleNamespace(
        metrics=dict(rmse=1, mae=1, bias=0), variant=None, evidence=ev
    )
    assert validate_result(contract, result, None)["regression_recomputed"]
    for name in result.metrics:
        bad = SimpleNamespace(
            metrics={**result.metrics, name: 2}, variant=None, evidence=ev
        )
        with pytest.raises(ValueError, match="复算"):
            validate_result(contract, bad, None)
    with pytest.raises(ValueError, match="对照"):
        validate_result(
            contract,
            result,
            SimpleNamespace(evidence=ev.model_copy(update={"targets": [1, 1]})),
        )


def test_mixed_goal_needs_secondary_bounds():
    task = dict(
        question="怎样降低重建误差，同时保持偏差在合理范围？",
        rules=[
            dict(name="rmse", direction="low"),
            dict(name="bias", direction="observe"),
        ],
    )
    assert "绝对上下限" in discovery.design.questions(task)["rules"]
    task["rules"][1].update(direction="range", min=-1, max=1)
    assert "rules" not in discovery.design.questions(task)


def test_concurrent_submission_has_one_charge(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    c, sent, replies, body = create(tmp_path, monkeypatch)
    replies.append(dict(experiments=[FIRST, SECOND]))
    request = authorize(c, body)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: c.post(URL, json=request), range(2)))
    assert sorted(r.status_code for r in responses) in ([200, 200], [200, 409])
    assert (
        len(sent) == 1 and len(c.get(STUDIO + "?revision=1").json()["hypothesis"]) == 1
    )


def test_parameter_options_excludes_baseline_history_and_bounds_large_grids():
    cap = discovery.Capabilities(
        data="合成信号",
        split="按批次隔离",
        baseline="默认滤波",
        metric="rmse",
        direction="min",
        unit="单位",
        config=dict(alpha=0.5, fine=5.0),
        domains=dict(
            alpha=dict(lower=0.0, upper=1.0, step=0.25, meaning="平滑系数"),
            fine=dict(lower=0.0, upper=100.0, step=0.01, meaning="细粒度阈值"),
        ),
    )
    opts = discovery.parameter_options(
        cap,
        counterexamples=dict(D1=dict(parameter="alpha", value=0.75)),
        previous_rejections=[dict(parameter="alpha", value=0.25)],
    )
    assert opts["alpha"]["forbidden_values"] == [0.25, 0.5, 0.75]
    assert opts["alpha"]["decrease_candidates"] == [0.0]
    assert opts["alpha"]["increase_candidates"] == [1.0]
    fine = opts["fine"]
    assert len(fine["decrease_candidates"]) <= 10
    assert len(fine["increase_candidates"]) <= 10
    assert all(
        cap.domains["fine"].contains(v) and v < 5.0 for v in fine["decrease_candidates"]
    )
    assert all(
        cap.domains["fine"].contains(v) and v > 5.0 for v in fine["increase_candidates"]
    )
