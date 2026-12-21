"""Control-plane tests only. No training, paid calls or GCP connection."""

import json
import re
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from visionlab import grounding as g, pipeline as p, research
from visionlab.api import create_app
from visionlab.credentials import Secrets
from visionlab.store import connect, digest
from scripts.run_study import selector, verify_packet
from validation.digits import materials, setup

API = "/api/research"
ROOT = API + "/items/video/studio"
STUDY = dict(
    id="video",
    name="雨夜检索",
    question="如何提高雨夜视频文本检索的 recall？",
    repo="do-not-send/repo",
    data="/private/frames",
)
DOCS = [
    dict(
        name="README.md", text="Video text retrieval. train benchmark recall 雨夜视频"
    ),
    dict(
        name="evaluation.md",
        text="dataset split by scene, train validation test. Evaluate recall and latency.",
    ),
    dict(name="other.py", text="not_related_keyword"),
]
S = dict(
    action="按场景隔离划分",
    expected="不重复",
    reject_if="有交集则停止",
    evidence=["S1"],
)
PLAN = dict(reproduce=S, experiment=S, verify=S, gaps=["原始配置待核实"])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    engine = connect("sqlite:///" + str(tmp_path / "temp.db"))
    sent = []
    response = deepcopy(PLAN)

    def handle(req):
        sent.append(req.content.decode())
        return httpx.Response(
            200,
            json=dict(
                model="example",
                choices=[dict(message=dict(content=json.dumps(response)))],
                usage=dict(total_tokens=42),
            ),
        )

    client = TestClient(
        create_app(
            engine,
            model_transport=httpx.MockTransport(handle),
            secret_store=Secrets(None),
        )
    )
    client.headers["X-VisionLab"] = re.search("token='([^']+)'", client.get("/").text)[
        1
    ]
    assert client.post(API + "/studies", json=STUDY).is_success
    assert client.post(API + "/studies", json=dict(STUDY, id="other")).is_success
    routes = client.post(
        API + "/models",
        json=dict(
            name="mock",
            protocol="chat",
            url="https://example.invalid/chat",
            model="mock",
            storage="session",
        ),
        headers={"X-Model-Key": "mock-credential"},
    ).json()["routes"]
    yield client, engine, sent, response, routes["main"]
    engine.dispose()


def context(client):
    x = client.post(ROOT + "/retrieve", json=dict(docs=DOCS, revision=1))
    assert x.is_success, x.text
    return x.json()


def test_plan_citations_scope_idempotence(studio):
    c, db, sent, reply, route = studio
    ctx = context(c)
    assert ctx["queries"]["问题"] and not sent
    assert {v["name"] for v in ctx["excerpts"]} == {"README.md", "evaluation.md"}
    assert ctx == context(c)
    args = dict(revision=1, packet=ctx["id"], route=route, share=True)
    assert c.post(ROOT + "/plan", json=dict(args, share=False)).status_code == 403
    assert (
        c.post(ROOT.replace("video", "other") + "/plan", json=args).status_code == 422
    )
    assert c.post(ROOT + "/plan", json=dict(args, route="different")).status_code == 409
    assert not sent
    result = c.post(ROOT + "/plan", json=args)
    assert result.is_success, result.text
    assert c.post(ROOT + "/plan", json=args).json() == result.json()
    assert len(sent) == 1 and not any(
        x in sent[0] for x in ("private/frames", "do-not-send", "not_related_keyword")
    )
    assert c.get(ROOT + "?revision=1").json()["plan"] == [result.json()]
    with db.connect() as conn:
        assert (
            conn.scalar(select(research.ledger.c.payload))["usage"]["total_tokens"]
            == 42
        )
    assert c.post(API + "/studies", json=dict(STUDY, revision=1)).is_success
    assert c.get(ROOT + "?revision=1").status_code == 409
    assert c.get(ROOT + "?revision=2").json()["plan"] == []
    assert (
        c.get(ROOT + "?revision=2", headers={"X-VisionLab": "bad"}).status_code == 403
    )


def test_abstains_on_unseen_source(studio):
    c, db, sent, reply, route = studio
    reply["experiment"]["evidence"] = ["S100"]
    args = dict(revision=1, packet=context(c)["id"], route=route, share=True)
    assert c.post(ROOT + "/plan", json=args).status_code == 422
    assert c.post(ROOT + "/plan", json=args).status_code == 409
    assert len(sent) == 1 and c.get(ROOT + "?revision=1").json()["plan"] == []
    with db.connect() as conn:
        assert conn.scalar(select(research.ledger.c.payload))["status"] == "失败"


@pytest.mark.parametrize(
    "spec",
    [
        dict(github="x/repo"),
        dict(github="https://localhost/", allow_public_read=True),
        dict(github="../repo", allow_public_read=True),
        dict(docs=DOCS + DOCS),
        dict(docs=[dict(name="a.txt", text="api_key=example_secret")]),
        dict(docs=[]),
    ],
)
def test_invalid_sources(spec):
    with pytest.raises(ValidationError):
        g.Search(revision=1, **spec)


def test_pinned_github_ignores_binary_and_nonregular_sources():
    urls = []

    def handler(req):
        urls.append(str(req.url))
        assert "authorization" not in req.headers
        if "commits" in req.url.path:
            return httpx.Response(
                200, json={"sha": "a" * 40, "commit": {"tree": {"sha": "b" * 40}}}
            )
        if "trees" in req.url.path:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        dict(mode="100644", size=400, path="README.md"),
                        dict(mode="120000", size=90, path="secret.py"),
                        dict(mode="100644", size=4, path=".env"),
                        dict(mode="100644", size=2, path="weights.bin"),
                    ]
                },
            )
        return httpx.Response(200, text="training and dataset split. benchmark recall")

    out = g.retrieve(
        dict(STUDY, revision=1),
        g.Search(revision=1, github="foo/bar", allow_public_read=True),
        httpx.MockTransport(handler),
    )
    assert (
        len(urls) == 3
        and urls[-1]
        == "https://raw.githubusercontent.com/foo/bar/" + "a" * 40 + "/README.md"
    )
    assert out["commit"] == "a" * 40 and len(out["excerpts"]) == 1


def spec():
    return p.Contract(
        project="video",
        revision=1,
        metric="recall",
        direction="max",
        tolerance=0.01,
        reference=0.9,
        reference_source="README",
        cost="latency",
        guardrails={"fp": 1},
    )


def variant(key):
    return p.Variant(key=key, change=key, hypothesis="验证对照")


def drive(pick=None, fail=False):
    seq = []

    def fake(v, split, emit):
        if fail and v.key == "a":
            raise RuntimeError("do not persist")
        emit(1, 2, {"loss": 0.5, "throughput": 10})
        emit(2, 2, {"loss": 0.4, "throughput": 20})
        return dict(
            recall=0.9 if v.key != "a" else 0.2, latency=4 if v.key == "b" else 8, fp=0
        )

    t = p.drive(
        spec(),
        variant("base"),
        [variant("a"), variant("b")],
        fake,
        seq.append,
        splits=("dev", "held"),
        select=pick,
    )
    return seq, t


def test_automatic_selection_and_frozen_holdout():
    seen = []

    def pick(review, candidates):
        assert "held" not in str(review)
        seen.append([r["metrics"] for r in review["rounds"]])
        return candidates[0]["key"], "验证当前假设"

    lines, t = drive(pick)
    assert len(seen) == 2 and seen[1][1]["recall"] == 0.2
    assert t == p.parse("".join(lines))
    assert t["outcome"]["cheaper"] and t["outcome"]["reference_met"]
    assert t["rounds"][-1]["variant"] == t["rounds"][-3]["variant"]
    assert p.parse("".join(lines[:-1]))["status"] == "进行中"
    with pytest.raises(ValueError):
        drive(lambda *_: ("not-permitted", "bad"))


def test_trace_persistence_and_isolation(studio):
    c = studio[0]
    lines, t = drive()

    def send(rows, root=ROOT):
        return c.post(root + "/trace", json=dict(revision=1, text="".join(rows)))

    assert send(lines[:2]).json()["status"] == "进行中"
    trace = send(lines).json()
    assert send(lines).json() == trace
    assert send(lines[:-1]).status_code == 409
    path = "/trace/" + trace["id"] + "?revision=1"
    assert c.get(ROOT + path).json() == trace
    other = ROOT.replace("video", "other")
    assert (
        c.get(other + path).status_code == 404 and send(lines, other).status_code == 409
    )
    assert c.get(ROOT + "?revision=1").json()["trace"][0]["status"] == "已复验"


@pytest.mark.parametrize(
    "fault", ["missing", "order", "config", "split", "nan", "metric", "trial", "replay"]
)
def test_tampering(fault):
    lines, _ = drive()
    rows = list(map(json.loads, lines))
    if fault == "missing":
        del rows[3]
    if fault == "order":
        rows.reverse()
    if fault == "config":
        rows[-5]["variant"]["key"] = "a"
    if fault == "split":
        rows[-5]["split"] = "dev"
    if fault == "nan":
        rows[-2]["metrics"]["recall"] = float("nan")
    if fault == "metric":
        del rows[-2]["metrics"]["recall"]
    if fault == "trial":
        rows[0]["contract"]["max_trials"] = 1
    if fault == "replay":
        rows.extend(rows)
    with pytest.raises(ValueError):
        p.parse("\n".join(map(json.dumps, rows)))


def test_quality_and_cost_gate():
    a = dict(recall=0.9, latency=8, fp=0)
    assert not p.compare(a, dict(a, latency=1, fp=2), spec())["cheaper"]
    assert not p.compare(a, dict(a, latency=1, recall=0.7), spec())["cheaper"]
    assert p.compare(
        a, dict(a, recall=0.85), spec().model_copy(update={"direction": "min"})
    )["better"]
    assert p.compare(dict(a, latency=0), a, spec())["saving"] is None


def test_failure_keeps_evidence_and_no_false_completion():
    lines = []

    def fail(*args):
        raise RuntimeError("do not persist")

    with pytest.raises(RuntimeError):
        p.drive(
            spec(),
            variant("b"),
            [variant("c")],
            fail,
            lines.append,
            splits=("dev", "held"),
        )
    t = p.parse("".join(lines))
    assert (
        t["status"] == "执行失败"
        and t["outcome"] is None
        and "do not persist" not in str(lines)
    )


def test_mac_never_runs_adapter(monkeypatch, tmp_path):
    monkeypatch.setattr(p.sys, "platform", "darwin")
    with pytest.raises(RuntimeError):
        p.run_experiment(spec(), None, [], None, tmp_path, splits=("a", "b"))
    assert not list(tmp_path.iterdir())


def test_plan_from_unseen_domain_and_feedback(studio):
    c, _, _, _, route = studio
    ctx = context(c)
    plan = c.post(
        ROOT + "/plan", json=dict(revision=1, packet=ctx["id"], route=route, share=True)
    ).json()
    packet = dict(project="video", context=ctx, plan=plan["plan"], hash=plan["hash"])
    assert verify_packet(packet, spec()).plan_hash == plan["hash"]

    def ask(system, body):
        payload = json.loads(body)
        assert "held" not in body
        return json.dumps(
            {"key": payload["candidates"][-1]["key"], "reason": "降低延迟"}
        )

    _, t = drive(selector(packet, ask))
    assert len(t["rounds"]) == 4
    packet["plan"]["experiment"]["action"] = "不同方案"
    with pytest.raises(ValueError):
        verify_packet(packet, spec())


def test_case_is_external_to_core():
    q, criteria, docs = materials()
    spec0, _, pool, splits = setup("digits", 1)
    evidence = g.retrieve(
        dict(question=q, criteria=criteria, revision=1), g.Search(revision=1, docs=docs)
    )
    assert (
        len(splits) == 2
        and len(pool) == 2
        and spec0.reference_source.startswith("https://")
    )
    assert set(evidence["queries"]) == {
        "问题",
        "复现",
        "数据",
        "评测",
        "结构",
        "运行参数",
        "输入",
    }
    assert "digits" not in Path(p.__file__).read_text()


def test_bad_candidate_never_opens_candidate_holdout():
    lines = []
    measured = []

    def run(v, split, emit):
        measured.append((v.key, split))
        return dict(recall=0.9, latency=5, fp=0 if v.key == "base" else 3)

    result = p.drive(
        spec(),
        variant("base"),
        [variant("a")],
        run,
        lines.append,
        splits=("dev", "held"),
    )
    assert measured == [("base", "dev"), ("a", "dev"), ("base", "held")]
    assert (
        result["outcome"]["reference_met"]
        and "没有合格候选" in result["outcome"]["summary"]
    )
    assert p.parse("".join(lines)) == result


def test_can_restore_an_earlier_eligible_candidate():
    def run(v, split, emit):
        return dict(recall=0.9 if v.key != "b" else 0.85, latency=10, fp=0)

    result = p.drive(
        spec(),
        variant("base"),
        [variant("a"), variant("b")],
        run,
        lambda _: None,
        splits=("dev", "held"),
    )
    assert result["rounds"][-1]["variant"]["key"] == "a"


def test_metric_in_query_and_disagreeing_example_arguments():
    docs = [
        dict(name="readme.md", text="python demo.py --testBatchSize 100"),
        dict(
            name="test.py",
            text="avg_psnr = 0\npsnr = 10 * log10(1 / mse)\navg_psnr += psnr",
        ),
        dict(name="loader.py", text="testBatchSize default 10"),
    ]
    ctx = g.retrieve(
        dict(question="怎样比较 PSNR？", revision=1), g.Search(revision=1, docs=docs)
    )
    assert ctx["queries"]["评测"]
    assert {x["name"] for x in ctx["excerpts"]} == {x["name"] for x in docs}


@pytest.mark.parametrize(
    "changes,accepted",
    [({"rate": 0.003}, True), ({"rate": 0.8}, False), ({"other": 1}, False)],
)
def test_model_can_only_change_declared_numeric_parameters(changes, accepted):
    v = p.Variant(
        key="x",
        change="调整速率",
        hypothesis="可能降低成本",
        config={"rate": 0.01},
        bounds={"rate": [0.001, 0.1]},
    )
    v_seen = []

    def evaluate(var, split, point):
        if var.key == "x":
            v_seen.append(var.config["rate"])
        return {"recall": 0.9, "fp": 0, "latency": 2}

    def run():
        return p.drive(
            spec(),
            variant("base"),
            [v],
            evaluate,
            lambda _: None,
            splits=("dev", "held"),
            select=lambda *_: ("x", "调整训练流程", changes),
        )

    if accepted:
        r = run()
        assert v_seen == [0.003, 0.003]
        assert "0.003" in p.report(r) and "复现达到约定门槛" in p.report(r)
    else:
        with pytest.raises(ValueError):
            run()
        assert v_seen == []


def test_end_to_end_study_packet_to_trace_and_report(studio):
    c, db, sent, reply, route = studio
    data = context(c)
    plan = c.post(
        ROOT + "/plan",
        json=dict(revision=1, packet=data["id"], route=route, share=True),
    ).json()
    packet = dict(project="video", context=data, plan=plan["plan"], hash=plan["hash"])
    contract = verify_packet(packet, spec())
    actions = []

    def model(system, body):
        request = json.loads(body)
        assert "verify_trial" not in body
        assert request["measured"][0]["metrics"] == {
            "recall": 0.95,
            "latency": 8,
            "fp": 1,
        }
        actions.append("model")
        return json.dumps(
            dict(key="upgrade", reason="预计节省延迟", changes=dict(rate=0.04))
        )

    def observe(v, split, emit):
        actions.append((v.key, split))
        emit(1, 1, {"latency": 4})
        return dict(recall=0.95, latency=8 if v.key == "base" else 4, fp=1)

    lines = []
    change = p.Variant(
        key="upgrade",
        change="调速率",
        hypothesis="改善延迟",
        config=dict(rate=0.03),
        bounds=dict(rate=[0.01, 0.05]),
    )
    result = p.drive(
        contract,
        variant("base"),
        [change],
        observe,
        lines.append,
        splits=("development", "independent"),
        select=selector(packet, model),
    )
    assert actions == [
        ("base", "development"),
        "model",
        ("upgrade", "development"),
        ("base", "independent"),
        ("upgrade", "independent"),
    ]
    for chunk in [lines[:2], lines]:
        returned = c.post(ROOT + "/trace", json=dict(revision=1, text="".join(chunk)))
        assert returned.is_success, returned.text
    trace = returned.json()
    assert trace["contract"]["plan_hash"] == plan["hash"]
    assert trace["outcome"]["reference_met"] and trace["outcome"]["saving"] == 0.5
    assert "50.00%" in p.report(trace)
    assert result["rounds"] == trace["rounds"]
    report = p.report(trace, packet)
    assert STUDY["question"] in report and "有交集则停止" in report
    assert "原始配置待核实" in report and "S1 · " in report
    assert data["excerpts"][0]["text"] not in report
    unrelated = deepcopy(trace)
    unrelated["contract"]["plan_hash"] = "0" * 64
    with pytest.raises(ValueError, match="指纹"):
        p.report(unrelated, packet)
