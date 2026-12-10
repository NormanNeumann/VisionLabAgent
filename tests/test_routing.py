import json, httpx, pytest
from visionlab.routing import (
    Endpoint,
    request,
    planner,
    sources,
    memory,
    resolve,
    draft,
)
from visionlab.policy import Spec, confirm
from visionlab.agent import run
from visionlab.store import connect


def endpoint(name):
    return Endpoint(
        url="https://example.invalid/test",
        key_env="FAKE_VL_KEY",
        model="fake",
        protocol=name,
    )


@pytest.mark.parametrize(
    "name,body",
    [
        ("chat", {"choices": [{"message": {"content": "{}"}}]}),
        (
            "responses",
            {"output": [{"content": [{"type": "output_text", "text": "{}"}]}]},
        ),
        ("anthropic", {"content": [{"type": "text", "text": "{}"}]}),
        ("gemini", {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}),
    ],
)
def test_protocols(monkeypatch, name, body):
    monkeypatch.setenv("FAKE_VL_KEY", "demo")
    mock = httpx.MockTransport(lambda req: httpx.Response(200, json=body))
    assert request(endpoint(name), "{}", mock)[0] == "{}"


def test_origin(monkeypatch):
    monkeypatch.setenv("FAKE_VL_KEY", "demo")
    e = connect("sqlite://")
    confirm(e, "x", Spec(request="test", mode="fixture", max_actions=3, max_drop_pp=2))
    body = {
        "action": "inspect",
        "hypothesis": "swap",
        "prediction": "errors",
        "changes": [{"parameter": "mapping", "value": "identity"}],
    }

    def stub(req):
        return httpx.Response(
            200,
            json={
                "model": "actual-v2",
                "choices": [{"message": {"content": json.dumps(body)}}],
            },
        )

    choose = planner(e, endpoint("chat"), httpx.MockTransport(stub))
    observed = run(e, "x", 1, choose)
    with pytest.raises(PermissionError):
        run(e, "x", 1, choose)
    assert observed["timeline"][0]["hypothesis"] == "swap"
    assert observed["timeline"][0]["prediction"] == "errors"
    src = sources(e, "x")
    assert observed["timeline"][0]["plan"]["call_id"] in {
        r["id"] for r in src["model_calls"]
    }
    assert len(src["model_calls"]) == 2 and len(src["proposals"]) == 1
    assert src["proposals"][0]["payload"]["model"] == "actual-v2"
    assert memory(e, "x", "both")["knowledge"]["status"] == "unavailable"
    assert "knowledge" not in memory(e, "x")
    with pytest.raises(PermissionError):
        resolve(
            {
                "roles": {"strict": "a"},
                "connections": {"a": endpoint("chat").model_dump()},
            },
            "strict",
            "locked",
        )
    body.clear()
    body.update(fields={}, questions=["限降多少？"])
    assert draft(
        endpoint("chat"), "天空不要下降太多", transport=httpx.MockTransport(stub)
    )["questions"]


def test_combination_not_single(monkeypatch):
    from visionlab.routing import adjudicate, breakdown

    monkeypatch.setenv("FAKE_VL_KEY", "fake")
    e = connect("sqlite://")
    confirm(e, "t", Spec(request="test", mode="fixture", max_drop_pp=2, max_actions=3))

    def f(req):
        p = json.loads(json.loads(req.content)["messages"][0]["content"])
        response = dict(
            action=next(iter(p["options"])),
            hypothesis="possible",
            prediction="expected",
            changes=[dict(parameter="mapping", value="swap")],
        )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(response)}}]}
        )

    v = run(e, "t", 1, planner(e, endpoint("chat"), httpx.MockTransport(f)))
    pid = sources(e, "t")["proposals"][0]["id"]
    rid = v["timeline"][0]["id"]
    adjudicate(e, "t", pid, rid, "combination_only", "aggregate:1")
    assert breakdown(e, "t")[0]["hit_rate"] is None
    with pytest.raises(ValueError):
        adjudicate(e, "t", pid, rid, "verified", "aggregate:1")
