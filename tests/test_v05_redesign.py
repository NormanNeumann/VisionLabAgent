"""Tests for execution policy switches, unified k-token quotas, audited failure retry,
unified chat context, URL normalization, templates, deletion, and favicon."""

import json
import re
import time
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from visionlab import grounding as g, pipeline as p
from visionlab.api import create_app
from visionlab.credentials import Secrets
from visionlab.store import connect

API = "/api/research"
STUDY = dict(
    id="cvstudy",
    name="低对比度分类研究",
    question="如何提高低对比度样本召回？",
    criteria="低对比度类召回提升 >= 10 pp",
    token_budget_k=20,
)
DOCS = [
    dict(name="README.md", text="Low contrast classification benchmark. train recall eval"),
    dict(
        name="config.json",
        text=json.dumps({"epochs": 25, "lr": 0.05, "contrast_norm": False}),
    ),
    dict(
        name="train.py",
        text=(
            "def extract_features(imgs, contrast_norm=False):\n"
            "    # percentile contrast normalization\n"
            "    return imgs\n\n"
            "def train_and_eval(seed=0, lr=0.05):\n"
            "    loss = 0.5\n"
            "    val_acc = 0.8\n"
            "    return loss, val_acc\n"
        ),
    ),
]
STAGE = dict(
    action="固定切分并对比基线与对比度归一化",
    expected="低对比度类召回提升",
    reject_if="其他类召回降幅超限",
    evidence=["S1"],
)
VALID_PLAN = dict(reproduce=STAGE, experiment=STAGE, verify=STAGE, gaps=["待核实真实分布"])


def approve_verification(client, endpoint, job, revision=1):
    if job.get("review", {}).get("state") == "pending":
        response = client.post(
            endpoint + "/" + job["id"] + "/decision",
            json=dict(action="approve", reason="checked development evidence",
                      revision=revision, fingerprint=job["review"]["fingerprint"]),
        )
        assert response.is_success, response.text


def make_client(tmp_path, handler=None):
    db_path = tmp_path / "app.db"
    engine = connect("sqlite:///" + str(db_path))

    def default_handler(_):
        raise AssertionError("unexpected outbound model request")

    client = TestClient(
        create_app(
            engine,
            model_transport=httpx.MockTransport(handler or default_handler),
            secret_store=Secrets(None),
        )
    )
    client.headers["X-VisionLab"] = re.search("token='([^']+)'", client.get("/").text)[1]
    return client, engine


def setup_model(client):
    res = client.post(
        API + "/models",
        json=dict(
            name="mock-model",
            protocol="chat",
            url="https://example.invalid/v1/chat/completions",
            model="mock-v1",
            storage="session",
        ),
        headers={"X-Model-Key": "sk-mock-secret-key"},
    )
    assert res.is_success, res.text
    return res.json()


def test_execution_policy_hard_constraints_mac_colab_gcp(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    c, engine = make_client(tmp_path)
    assert c.post(API + "/studies", json=STUDY).is_success

    # Default policy: everything locked by default
    pol = c.get(API + "/execution-policy").json()
    assert pol["allow_local_mac"] is False
    assert pol["colab_enabled"] is False
    assert pol["colab_gpu"] == "T4"
    assert pol["gcp_enabled"] is False

    # Write a tiny valid local adapter
    adapter = tmp_path / "tiny_adapter.py"
    adapter.write_text(
        "from visionlab.pipeline import Contract, Variant\n"
        "def setup(project, revision):\n"
        "    return Contract(project=project, revision=revision, metric='acc', direction='max', tolerance=0.01, max_trials=2), "
        "Variant(key='base', change='base', hypothesis='h'), "
        "[Variant(key='cand', change='cand', hypothesis='h2')], ('dev', 'held')\n"
        "def evaluate(v, split, emit):\n"
        "    emit(1, 1, {'acc': 0.8 if v.key == 'base' else 0.9})\n"
        "    return {'acc': 0.8 if v.key == 'base' else 0.9}\n",
        encoding="utf-8",
    )

    # On darwin, local Mac execution is hard-blocked until explicitly enabled
    monkeypatch.setattr("visionlab.studio.sys.platform", "darwin")
    monkeypatch.setattr(p.sys, "platform", "darwin")
    assert (
        c.post(
            API + "/items/cvstudy/studio/run-local",
            json=dict(revision=1, adapter=str(adapter), authorize_local=True),
        ).status_code
        == 403
    )

    # Enabling Mac local lightweight switch + Colab A100 + keeping GCP paused
    saved = c.post(
        API + "/execution-policy",
        json=dict(
            allow_local_mac=True,
            local_mac_max_minutes=10,
            local_mac_max_trials=3,
            colab_enabled=True,
            colab_gpu="A100",
            gcp_enabled=False,
        ),
    ).json()
    assert saved["allow_local_mac"] is True and saved["colab_gpu"] == "A100"

    # GCP endpoints must now be hard-blocked with 403 while gcp_enabled=False
    assert c.post(API + "/gce/quota", json={}).status_code == 403
    assert c.post(API + "/runtime/instances", json={}).status_code == 403
    assert (
        c.post(
            API + "/items/cvstudy/run",
            json=dict(revision=1, mode="zxing", vm="v1", project="p", authorize_upload=True),
        ).status_code
        == 403
    )

    # Colab handoff must include A100 hard assertion and repo notebooks
    colab = c.get(API + "/items/cvstudy/studio/colab?revision=1").json()
    assert colab["enabled"] is True and colab["gpu"] == "A100"
    assert 'TARGET_GPU = "A100"' in colab["cell"]
    assert any(n["file"] == "VisionLab-PaDiM-Screw.ipynb" for n in colab["notebooks"])
    assert c.get(API + "/notebooks/VisionLab-PaDiM-Screw.ipynb").status_code == 200
    assert c.get(API + "/notebooks/not-allowed.ipynb").status_code == 404

    # Mac local run requires authorize_local=True, then executes and populates trace!
    assert (
        c.post(
            API + "/items/cvstudy/studio/run-local",
            json=dict(revision=1, adapter=str(adapter), authorize_local=False),
        ).status_code
        == 403
    )
    job = c.post(
        API + "/items/cvstudy/studio/run-local",
        json=dict(revision=1, adapter=str(adapter), authorize_local=True),
    )
    assert job.status_code == 202, job.text
    for _ in range(200):
        st = c.get(API + "/items/cvstudy/studio/run-local/status?revision=1").json()
        approve_verification(c, API + "/items/cvstudy/studio/run-local", st)
        if st["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert st["status"] == "completed" and st["trace_id"]
    trace = c.get(
        API + f"/items/cvstudy/studio/trace/{st['trace_id']}?revision=1"
    ).json()
    assert trace["status"] == "已复验" and trace["outcome"]["better"] is True
    engine.dispose()


def test_unified_k_token_limits_and_stage_presets(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    sent_payloads = []

    def handle(req):
        body = json.loads(req.content)
        sent_payloads.append(body)
        is_plan = "reproduce" in str(body)
        reply = json.dumps(VALID_PLAN) if is_plan else "简短澄清回复"
        return httpx.Response(
            200,
            json=dict(
                model="mock-v1",
                choices=[dict(message=dict(content=reply))],
                usage=dict(input_tokens=100, output_tokens=50, total_tokens=150),
            ),
        )

    c, engine = make_client(tmp_path, handle)
    assert c.post(API + "/studies", json=STUDY).is_success
    state = setup_model(c)
    assert state["recommended_limits_k"]["plan"] == 8
    assert state["recommended_limits_k"]["clarify"] == 2
    assert state["stage_kinds"]["plan"] == "长文本推理"
    assert state["stage_kinds"]["clarify"] == "短对话输出"

    # Reject invalid k-token limits (<1 or >32)
    assert (
        c.post(
            API + "/models/routes",
            json=dict(default=state["default"], stages={}, limits_k={"plan": 0}),
        ).status_code
        == 422
    )
    assert (
        c.post(
            API + "/models/routes",
            json=dict(default=state["default"], stages={}, limits_k={"clarify": 33}),
        ).status_code
        == 422
    )

    # Save custom k-token limits
    updated = c.post(
        API + "/models/routes",
        json=dict(
            default=state["default"],
            stages={},
            limits_k={"plan": 10, "clarify": 1},
        ),
    ).json()
    assert updated["limits_k"]["plan"] == 10 and updated["limits_k"]["clarify"] == 1

    # Plan call uses configured 10k = 10000
    ctx = c.post(
        API + "/items/cvstudy/studio/retrieve", json=dict(revision=1, docs=DOCS)
    ).json()
    res = c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(
            revision=1,
            packet=ctx["id"],
            route=updated["routes"]["main"],
            share=True,
        ),
    )
    assert res.is_success, res.text
    assert sent_payloads[-1]["max_tokens"] == 10000

    # Dialogue call uses clarify=1k=1000, and per-request override=7k=7000
    r1 = c.post(
        API + "/items/cvstudy/messages",
        json=dict(
            id="m1",
            stage="clarify",
            revision=1,
            text="需要哪些输入？",
            route=updated["routes"]["clarify"],
        ),
    )
    assert r1.is_success and sent_payloads[-1]["max_tokens"] == 1000

    r2 = c.post(
        API + "/items/cvstudy/messages",
        json=dict(
            id="m2",
            stage="clarify",
            revision=1,
            text="展开说明",
            route=updated["routes"]["clarify"],
            max_output_k_tokens=7,
        ),
    )
    assert r2.is_success and sent_payloads[-1]["max_tokens"] == 7000
    engine.dispose()


def test_audited_secondary_confirmation_retry_and_quota_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    calls_made = []

    def handle(req):
        body = json.loads(req.content)
        calls_made.append(body)
        # First call simulates hitting the 2k output cap with empty content (provider bills 2200 tokens)
        if len(calls_made) == 1:
            return httpx.Response(
                200,
                json=dict(
                    model="mock-reasoning",
                    choices=[dict(message=dict(content=""))],
                    usage=dict(input_tokens=200, output_tokens=2000, total_tokens=2200),
                ),
            )
        return httpx.Response(
            200,
            json=dict(
                model="mock-reasoning",
                choices=[dict(message=dict(content=json.dumps(VALID_PLAN)))],
                usage=dict(input_tokens=300, output_tokens=400, total_tokens=700),
            ),
        )

    c, engine = make_client(tmp_path, handle)
    assert c.post(API + "/studies", json=STUDY).is_success
    assert c.post(API + "/studies", json=dict(STUDY, id="other")).is_success
    state = setup_model(c)
    route = state["routes"]["main"]

    ctx = c.post(
        API + "/items/cvstudy/studio/retrieve", json=dict(revision=1, docs=DOCS)
    ).json()

    # 1. First plan call fails with output_limit_reached
    first = c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(revision=1, packet=ctx["id"], route=route, share=True, limit_k=2),
    )
    assert first.status_code == 502

    # 2. Unconfirmed duplicate call still returns 409 (no silent retry!)
    dup = c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(revision=1, packet=ctx["id"], route=route, share=True, limit_k=2),
    )
    assert dup.status_code == 409

    # 3. No room to reserve a 20k ordinary call after the failed request.
    over_budget_chat = c.post(
        API + "/items/cvstudy/messages",
        json=dict(id="chat_blocked", max_output_k_tokens=20, stage="clarify", revision=1, text="hello", route=state["routes"]["clarify"]),
    )
    assert over_budget_chat.status_code == 409

    # 4. Studio history exposes the failed plan call with verified error reason
    hist = c.get(API + "/items/cvstudy/studio?revision=1").json()
    assert len(hist["failed_plans"]) == 1
    failed = hist["failed_plans"][0]
    assert failed["error_code"] == "output_limit_reached"
    assert failed["resolved"] is False
    recorded_reason = failed["error"]

    # 5. Permission isolation checks on retry:
    # (a) Missing overage risk ack -> 403
    assert (
        c.post(
            API + "/items/cvstudy/studio/plan",
            json=dict(
                revision=1,
                packet=ctx["id"],
                route=route,
                share=True,
                retry=dict(
                    failed_call_id=failed["id"],
                    confirmed_reason=recorded_reason,
                    ack_overage_risk=False,
                    override_limit_k=8,
                ),
            ),
        ).status_code
        == 403
    )
    # (b) Unconfirmed / wrong failure reason -> 422
    assert (
        c.post(
            API + "/items/cvstudy/studio/plan",
            json=dict(
                revision=1,
                packet=ctx["id"],
                route=route,
                share=True,
                retry=dict(
                    failed_call_id=failed["id"],
                    confirmed_reason="随便填的原因",
                    ack_overage_risk=True,
                    override_limit_k=8,
                ),
            ),
        ).status_code
        == 422
    )
    # (c) Cross-study retry attempt -> 404 (isolated!)
    other_ctx = c.post(
        API + "/items/other/studio/retrieve", json=dict(revision=1, docs=DOCS)
    ).json()
    assert (
        c.post(
            API + "/items/other/studio/plan",
            json=dict(
                revision=1,
                packet=other_ctx["id"],
                route=route,
                share=True,
                retry=dict(
                    failed_call_id=failed["id"],
                    confirmed_reason=recorded_reason,
                    ack_overage_risk=True,
                    override_limit_k=8,
                ),
            ),
        ).status_code
        == 404
    )

    # 6. Valid audited secondary-confirmation retry SUCCEEDS with an independent retry ledger entry.
    retried = c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(
            revision=1,
            packet=ctx["id"],
            route=route,
            share=True,
            retry=dict(
                failed_call_id=failed["id"],
                confirmed_reason=recorded_reason,
                ack_overage_risk=True,
                override_limit_k=8,
            ),
        ),
    )
    assert retried.is_success, retried.text
    assert retried.json()["is_retry"] is True
    assert retried.json()["limit_k"] == 8
    assert calls_made[-1]["max_tokens"] == 8000

    # Ledger records separate entry with excluded_from_quota=True and retry_of=failed["id"]
    mon = c.get(API + "/items/cvstudy/monitor?revision=1").json()
    assert len(mon["calls"]) == 2
    retry_row = next(x for x in mon["calls"] if x.get("is_retry"))
    assert retry_row["retry_of"] == failed["id"]
    assert retry_row["excluded_from_quota"] is True
    assert retry_row["status"] == "完成"

    # Retrying an already resolved failure returns existing plan or 409 (never sends a 3rd model call)
    before = len(calls_made)
    c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(
            revision=1,
            packet=ctx["id"],
            route=route,
            share=True,
            retry=dict(
                failed_call_id=failed["id"],
                confirmed_reason=recorded_reason,
                ack_overage_risk=True,
                override_limit_k=8,
            ),
        ),
    )
    assert len(calls_made) == before
    engine.dispose()


def test_unified_dialogue_context_and_dialogue_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    sent_prompts = []

    def handle(req):
        body = json.loads(req.content)
        text = body["messages"][-1]["content"]
        sent_prompts.append(text)
        if "plan_marker" in text or "reproduce" in body["messages"][0]["content"]:
            return httpx.Response(
                200,
                json=dict(
                    model="mock-v1",
                    choices=[dict(message=dict(content=json.dumps(VALID_PLAN)))],
                    usage=dict(total_tokens=50),
                ),
            )
        if len(sent_prompts) == 2:
            return httpx.Response(
                200,
                json=dict(
                    model="mock-v1",
                    choices=[dict(message=dict(content=""))],
                    usage=dict(input_tokens=50, output_tokens=1000, total_tokens=1050),
                ),
            )
        return httpx.Response(
            200,
            json=dict(
                model="mock-v1",
                choices=[dict(message=dict(content="### 分析结论\n已结合代码证据与三阶段计划完成分析。"))],
                usage=dict(input_tokens=120, output_tokens=80, total_tokens=200),
            ),
        )

    c, engine = make_client(tmp_path, handle)
    assert c.post(API + "/studies", json=dict(STUDY, token_budget_k=None)).is_success
    state = setup_model(c)

    # Retrieve evidence, generate plan, and ingest sample JSONL trace
    ctx = c.post(API + "/items/cvstudy/studio/retrieve", json=dict(revision=1, docs=DOCS)).json()
    assert any("extract_features" in e["text"] or "train_and_eval" in e["text"] for e in ctx["excerpts"])
    assert c.post(
        API + "/items/cvstudy/studio/plan",
        json=dict(revision=1, packet=ctx["id"], route=state["routes"]["main"], share=True),
    ).is_success
    sample_jsonl = c.get(API + "/items/cvstudy/studio/templates/jsonl?revision=1").text
    assert c.post(
        API + "/items/cvstudy/studio/trace",
        json=dict(revision=1, text=sample_jsonl),
    ).is_success

    # First dialogue fails -> then secondary-confirmation retry succeeds WITH unified studio context!
    r_fail = c.post(
        API + "/items/cvstudy/messages",
        json=dict(
            id="chat1",
            stage="clarify",
            revision=1,
            text="请结合代码和计划诊断",
            route=state["routes"]["clarify"],
            max_output_k_tokens=1,
            include_studio_evidence=True,
            include_studio_plan=True,
            include_studio_trace=True,
        ),
    )
    assert r_fail.status_code == 502
    mon = c.get(API + "/items/cvstudy/monitor?revision=1").json()
    failed_chat = next(x for x in mon["calls"] if x["status"] == "失败")

    r_ok = c.post(
        API + "/items/cvstudy/messages",
        json=dict(
            id="chat1_retry",
            stage="clarify",
            revision=1,
            text="请结合代码和计划诊断",
            route=state["routes"]["clarify"],
            include_studio_evidence=True,
            include_studio_plan=True,
            include_studio_trace=True,
            retry=dict(
                failed_call_id=failed_chat["id"],
                confirmed_reason=failed_chat["error"],
                ack_overage_risk=True,
                override_limit_k=4,
            ),
        ),
    )
    assert r_ok.is_success, r_ok.text
    assert r_ok.json()["is_retry"] is True
    last_prompt = sent_prompts[-1]
    assert "项目代码与文档证据" in last_prompt
    assert "已生成的三阶段计划" in last_prompt
    assert "最近实验运行与轮后摘要" in last_prompt
    engine.dispose()


def test_github_url_normalization_templates_delete_and_favicon(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "mon.db"))
    s = g.Search(
        revision=1,
        github="https://github.com/pytorch/examples/tree/main/super_resolution/",
        allow_public_read=True,
    )
    assert s.github == "pytorch/examples/super_resolution"
    assert ".json" in g.SUFFIX

    c, engine = make_client(tmp_path)
    fav = c.get("/favicon.ico")
    assert fav.status_code == 200 and "svg" in fav.headers["content-type"]

    assert c.post(API + "/studies", json=STUDY).is_success
    assert c.post(
        API + "/experiments",
        json=dict(id="exp1", name="子实验", project="cvstudy", source="manual", observation="obs"),
    ).is_success

    # Adapter template & JSONL error line number
    ad = c.get(API + "/items/cvstudy/studio/templates/adapter?revision=1")
    assert ad.status_code == 200 and "def setup(" in ad.text and "def evaluate(" in ad.text
    bad = c.post(
        API + "/items/cvstudy/studio/trace",
        json=dict(revision=1, text='{"epoch": 1, "loss": 0.5}\n'),
    )
    assert bad.status_code == 422 and "第 1 行" in bad.json()["detail"]

    # Deleting study removes it cleanly and detaches child experiment
    del_res = c.delete(API + "/items/cvstudy")
    assert del_res.status_code == 200 and del_res.json()["deleted"] == "cvstudy"
    catalog = c.get(API).json()
    assert len(catalog) == 1 and catalog[0]["id"] == "exp1" and catalog[0]["project"] == ""
    engine.dispose()
