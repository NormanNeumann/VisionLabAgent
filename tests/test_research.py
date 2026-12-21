"""End-to-end loopback requests with isolated storage and no paid model calls."""

import json
import re

import httpx
import pytest

from fastapi.testclient import TestClient

from visionlab.api import create_app
from visionlab.credentials import Secrets
from visionlab.store import connect


class TestVault:
    """A deterministic stand-in for the system keychain, shared across app restarts."""

    def set_password(self, service, account, password):
        self.values[service, account] = password

    def get_password(self, service, account):
        return self.values.get((service, account))

    def delete_password(self, service, account):
        del self.values[service, account]


@pytest.fixture
def app(tmp_path):
    vault = TestVault()
    vault.values = {}
    path = tmp_path / "app.db"

    def start(handler=None, backend=vault):
        def unexpected(_):
            raise AssertionError("unexpected HTTP request")

        client = TestClient(
            create_app(
                connect("sqlite:///" + str(path)),
                model_transport=httpx.MockTransport(handler or unexpected),
                secret_store=Secrets(backend),
            )
        )
        client.headers["X-VisionLab"] = re.search(
            "token='([^']+)'", client.get("/").text
        )[1]
        return client

    return start, vault, path


ROOT = "/api/research"
MODEL = ROOT + "/models"
STUDY = {
    "id": "study",
    "name": "查询延迟",
    "question": "怎样减少订单系统高峰期的请求等待时间？",
    "repo": "private/repo",
    "data": "private/dump",
}
PROFILE = dict(
    name="testing",
    protocol="chat",
    model="first",
    url="https://example.invalid/v1/chat/completions",
    storage="keychain",
)
KEY = "sk-test-example-credentials-a"
KEY2 = "sk-test-example-credentials-b"
CSV = "\ufeffbatch,版本,延迟,速率,备注\r\n1,旧,100,5,sensitive_raw\r\n2,新,109,12,B\r\n1,新,88,10,C\r\n2,旧,105,11,D\r\n"
EXP = dict(
    id="exp",
    name="试运行",
    source="csv",
    csv=CSV,
    project="study",
    setup=dict(group="版本", baseline="旧", candidate="新", pair="batch"),
    rules=[
        dict(name="延迟", unit="ms", direction="low", max=100),
        dict(name="速率", unit="r/s", direction="gain", min=2, each=True),
    ],
)


def post(client, url, data, key=None, status=200):
    res = client.post(url, json=data, headers={"X-Model-Key": key} if key else {})
    assert res.status_code == status, res.text
    assert KEY not in res.text and KEY2 not in res.text
    return res.json()


def test_records_versions_and_raw_evidence(app):
    start, _, _ = app
    c = start()
    assert c.get(ROOT, headers={"X-VisionLab": "bad"}).status_code == 403
    record = post(c, ROOT + "/studies", STUDY)
    assert not record["rules"] and "IoU" not in str(record)
    result = post(c, ROOT + "/experiments", EXP)
    assert result["project_revision"] == 1 and "csv" not in result
    a, b = result["result"]["metrics"]
    assert a == dict(base=102.5, value=98.5, delta=-4, passed=True, failures=0)
    assert b == dict(base=8, value=11, delta=3, passed=False, failures=1)
    updated = dict(
        EXP,
        revision=1,
        setup=None,
        rules=[dict(name="延迟", direction="range", min=99, max=101)],
    )
    result = post(c, ROOT + "/experiments", updated)["result"]["metrics"][0]
    assert result["passed"] and result["base"] is None
    post(c, ROOT + "/experiments", updated, status=409)
    c = start()
    assert [
        v["revision"] for v in c.get(ROOT + "/items/exp/history").json()["versions"]
    ] == [2, 1]
    assert c.get(ROOT + "/items/exp/1/source").content == CSV.encode()
    assert len(c.get(ROOT).json()) == 2


def test_manual_and_open_ended(app):
    c = app[0]()
    spec = dict(
        id="ops", name="维修观察", source="manual", observation="振动发生于换班后"
    )
    assert not post(c, ROOT + "/experiments", spec)["result"]["metrics"]
    edit = dict(
        spec,
        revision=1,
        rules=[dict(name="能耗", base=0.3, value=0.2, direction="cap", max=-0.1)],
    )
    assert post(c, ROOT + "/experiments", edit)["result"]["metrics"][0]["passed"]
    post(c, ROOT + "/experiments", dict(spec, id="empty", observation=""), status=422)


@pytest.mark.parametrize(
    "invalid",
    [
        dict(csv=CSV.replace("1,新", "2,新")),
        dict(csv=CSV.replace("1,新", "3,新")),
        dict(csv=CSV.replace(",100,", ",NaN,")),
        dict(csv=CSV.replace(",100,", ",,")),
        dict(csv=CSV.replace("速率", "延迟")),
        dict(csv="name,value\nabc,xx,2"),
        dict(setup=None),  # change rule needs a baseline
        dict(
            setup=dict(group="版本", baseline="旧", candidate="新")
        ),  # per-record change needs pairs
        dict(rules=[dict(name="延迟", value=20)]),
        dict(rules=[dict(name="延迟", direction="range", min=8, max=1)]),
    ],
)
def test_reject_malformed_data(app, invalid):
    c = app[0]()
    post(c, ROOT + "/experiments", dict(EXP, project="", **invalid), status=422)
    assert not c.get(ROOT).json()


def test_key_lifecycle_redaction_and_stage_routing(app):
    start, vault, path = app
    requests = []

    def chat(req):
        requests.append(req)
        return httpx.Response(
            200,
            json={
                "model": "actual",
                "choices": [{"message": {"content": "已分析"}}],
                "usage": {"total_tokens": 43, "other": KEY},
            },
        )

    c = start(chat)
    post(c, ROOT + "/studies", STUDY)
    post(c, ROOT + "/experiments", EXP)
    profile = post(c, MODEL, PROFILE, KEY)
    one = profile["default"]
    post(c, MODEL, dict(PROFILE, id=one, url="https://different.invalid"), status=409)
    profile = post(c, MODEL, dict(PROFILE, name="second"), KEY2)
    two = next(i for i in profile["connections"] if i != one)
    assert len(vault.values) == 2 and not requests
    state = post(
        c,
        MODEL + "/routes",
        dict(default=one, stages={"write": {"connection": two, "model": "override"}}),
    )
    c = start(chat)
    assert c.get(MODEL).json() == state
    post(c, MODEL + "/" + one + "/test", {})
    assert requests[-1].headers["authorization"] == "Bearer " + KEY
    assert "查询延迟" not in requests[-1].content.decode()
    url = ROOT + "/items/study/messages"
    body = dict(
        id="m1",
        stage="write",
        revision=1,
        text="如何验证？",
        route=state["routes"]["write"],
    )
    m = post(c, url, body)
    assert (
        m["reply"] == "已分析"
        and m["model"] == "actual"
        and m["usage"] == dict(total_tokens=43)
    )
    assert post(c, url, body) == m and len(requests) == 2
    req = requests[-1]
    assert req.headers["authorization"] == "Bearer " + KEY2
    payload = json.loads(req.content)
    assert "response_format" not in payload and payload["model"] == "override"
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert "报告撰写" in payload["messages"][0]["content"]
    prompt = payload["messages"][-1]["content"]
    assert (
        STUDY["question"] in prompt
        and "试运行" not in prompt
        and "private/" not in prompt
    )
    post(
        c,
        url,
        dict(
            body, id="m2", text="对照证据", include_evidence=True, include_history=True
        ),
    )
    prompt = json.loads(requests[-1].content)["messages"][-1]["content"]
    assert "试运行" in prompt and "已分析" in prompt and "sensitive_raw" not in prompt
    post(c, url, dict(body, id="m3", route="changed"), status=409)
    post(c, url, dict(body, id="m4", revision=2), status=409)
    assert len(requests) == 3
    assert len(c.get(ROOT + "/items/study/history").json()["messages"]) == 2
    post(c, MODEL, dict(PROFILE, id=one), KEY2)
    assert len(vault.values) == 2 and set(vault.values.values()) == {KEY2}
    post(c, MODEL + "/" + two + "/remove", {})
    assert len(vault.values) == 1
    state = post(c, MODEL, dict(PROFILE, id=one, storage="session"), KEY)
    assert not vault.values and not state["missing"]
    c = start(chat)
    assert c.get(MODEL).json()["missing"] == [one]
    post(c, MODEL + "/" + one + "/test", {}, status=409)
    assert (
        KEY.encode() not in path.read_bytes() and KEY2.encode() not in path.read_bytes()
    )


def test_credential_errors_fail_closed(app):
    start, vault, path = app

    def denied(*args):
        raise RuntimeError(KEY)

    vault.set_password = denied
    c = start()
    post(c, MODEL, PROFILE, KEY, status=503)
    assert not c.get(MODEL).json()["connections"]
    assert KEY.encode() not in path.read_bytes()
    for url in (
        "http://example.invalid",
        "https://name@host.invalid",
        "https://example.invalid/?key=b",
    ):
        post(c, MODEL, dict(PROFILE, url=url), KEY, status=422)


def test_provider_errors_do_not_echo_keys(app):
    def error(req):
        return httpx.Response(401, text=KEY)

    c = app[0](error)
    cfg = post(c, MODEL, PROFILE, KEY)
    post(c, MODEL + "/" + cfg["default"] + "/test", {}, status=502)


@pytest.mark.parametrize(
    "protocol,expected,response",
    [
        (
            "responses",
            "authorization",
            {"output": [{"content": [{"type": "output_text", "text": "OK"}]}]},
        ),
        ("anthropic", "x-api-key", {"content": [{"type": "text", "text": "OK"}]}),
        (
            "gemini",
            "x-goog-api-key",
            {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]},
        ),
    ],
)
def test_text_only_providers(app, protocol, expected, response):
    calls = []

    def provider(req):
        calls.append(req)
        return httpx.Response(200, json=response)

    c = app[0](provider)
    cfg = post(c, MODEL, dict(PROFILE, protocol=protocol), KEY)
    post(c, MODEL + "/" + cfg["default"] + "/test", {})
    assert calls[0].headers[expected].endswith(KEY)
    assert (
        b"application/json" not in calls[0].content
        and KEY.encode() not in calls[0].content
    )


def test_main_delegation(app):
    sent = []
    plan = dict(
        action="delegate",
        tasks=[
            dict(stage="strict", prompt="核对样本单位", reason="可能泄漏"),
            dict(stage="verify", prompt="检查验收", reason="独立复查"),
        ],
    )

    def chat(req):
        sent.append(json.loads(req.content))
        result = [json.dumps(plan), "按患者划分", "报告置信区间", "先检查患者交集"][
            len(sent) - 1
        ]
        return httpx.Response(
            200,
            json={
                "model": "actual",
                "choices": [{"message": {"content": result}}],
                "usage": {"total_tokens": 8},
            },
        )

    c = app[0](chat)
    post(c, ROOT + "/studies", STUDY)
    a = post(c, MODEL, PROFILE, KEY)["default"]
    b = next(
        k
        for k in post(c, MODEL, dict(PROFILE, name="two", model="expert"), KEY2)[
            "connections"
        ]
        if k != a
    )
    routes = post(
        c, MODEL + "/routes", dict(default=a, stages={"strict": dict(connection=b)})
    )["routes"]
    payload = dict(
        id="main1",
        stage="main",
        route=routes["main"],
        revision=1,
        text="检查设计",
        share_routes=True,
    )
    url = ROOT + "/items/study/messages"
    ans = post(c, url, payload)
    assert post(c, url, payload) == ans and len(sent) == 4
    assert [x["model"] for x in sent] == ["first", "expert", "first", "first"]
    assert "核对样本单位" in str(sent[1]) and "按患者划分" not in str(sent[2])
    assert "报告置信区间" in str(sent[3]) and "按患者划分" in str(sent[3])
    assert ans["reply"] == "先检查患者交集" and "private/" not in str(sent)
    status = c.get(ROOT + "/items/study/monitor?revision=1").json()
    assert sum(x["usage"]["total_tokens"] for x in status["calls"]) == 32
    for changes in [dict(max_calls=3), dict(share_routes=False)]:
        sent.clear()
        post(
            c,
            url,
            dict(payload, **changes) | {"id": "limit" + str(len(str(changes)))},
            status=422,
        )
        assert len(sent) == 1


def test_legacy_monitor(app, tmp_path, monkeypatch):
    from visionlab import tracker

    old = str(tmp_path / "legacy.db")
    monkeypatch.setenv("VL_DB", old)
    tracker.log_epoch("old", 1, 2, 1.0, 0.6)
    tracker.log_visual("old", "图", 1, bytes.fromhex("89504e470d0a1a0a") + b"frame")
    monkeypatch.setenv("VL_LEGACY_DB", old)
    monkeypatch.setenv("VL_DB", str(tmp_path / "local.db"))
    c = app[0]()
    post(c, ROOT + "/studies", STUDY)
    url = ROOT + "/items/study/monitor"
    assert not c.get(url + "?revision=1").json()["rows"]
    bind = dict(source="legacy", run="old", revision=1)
    post(c, url, bind)
    assert c.get(url + "?revision=1").json()["best"] == [1, 0.6]
    assert c.get(
        url + "/frame", params=dict(**bind, name="图", step=1)
    ).content.endswith(b"frame")
    post(c, ROOT + "/studies", dict(STUDY, revision=1))
    assert c.get(url + "?revision=1").status_code == 409
    assert not c.get(url + "?revision=2").json()["rows"]


def test_main_direct_reply_and_trace(app):
    requests = []

    def chat(req):
        requests.append(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                dict(action="answer", answer="先核对评测目标。")
                            )
                        }
                    }
                ]
            },
        )

    c = app[0](chat)
    post(c, ROOT + "/studies", STUDY)
    state = post(c, MODEL, PROFILE, KEY)
    body = dict(
        item="study",
        id="one",
        stage="main",
        text="第一步是什么？",
        revision=1,
        route=state["routes"]["main"],
    )
    url = "/api/workbench/operations/agent.delegate"
    assert post(c, url, body)["reply"] == "先核对评测目标。"
    assert post(c, url, body)["reply"] == "先核对评测目标。"
    calls = post(
        c, "/api/workbench/operations/costs.ledger", dict(item="study", revision=1)
    )["calls"]
    assert len(calls) == len(requests) == 1 and calls[0]["status"] == "完成"
    assert KEY not in str(calls)


def test_empty_body_keeps_billed_tokens(app):
    def chat(req):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": ""}}],
                "usage": {"total_tokens": 30},
            },
        )

    c = app[0](chat)
    post(c, ROOT + "/studies", STUDY)
    state = post(c, MODEL, PROFILE, KEY)
    body = dict(
        id="empty",
        stage="main",
        text="下一步",
        revision=1,
        route=state["routes"]["main"],
    )
    post(c, ROOT + "/items/study/messages", body, status=502)
    calls = c.get(ROOT + "/items/study/monitor?revision=1").json()["calls"]
    assert (
        len(calls) == 1
        and calls[0]["status"] == "失败"
        and calls[0]["usage"]["total_tokens"] == 30
    )
    post(c, ROOT + "/items/study/messages", body, status=409)
