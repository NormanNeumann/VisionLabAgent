import re
from visionlab import tracker

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from visionlab.api import create_app
from visionlab.store import connect


@pytest.fixture
def workspace(tmp_path):
    client = TestClient(create_app(connect("sqlite:///" + str(tmp_path / "tasks.db"))))
    headers = {"X-VisionLab": re.search("token='([^']+)'", client.get("/").text)[1]}
    return client, headers


def test_reserved_operations(workspace):
    client, headers = workspace
    ports = client.get("/api/workbench/interfaces").json()
    live = {"agent.message", "agent.delegate", "runtime.submit", "costs.ledger"}
    assert {k for k, v in ports.items() if v["available"]} == live
    for key, port in ports.items():
        assert port["method"] == "POST"
        assert client.post(port["url"], headers=headers, json={}).status_code == (
            422 if key in live else 501
        )
    assert client.post(ports["tools.search"]["url"], json={}).status_code == 403
    assert (
        client.post(
            "/api/workbench/operations/unknown", headers=headers, json={}
        ).status_code
        == 404
    )


def test_monitor_isolation_and_cursor(workspace, tmp_path, monkeypatch):
    client, headers = workspace
    monitor = tmp_path / "monitor.db"
    monkeypatch.setenv("VL_DB", str(monitor))
    spec = dict(request="诊断", mode="fixture", max_actions=3, max_drop_pp=2)
    task, other = [
        client.post("/api/tasks", headers=headers, json=spec).json()["skill"]["task"]
        for _ in range(2)
    ]
    path = f"/api/tasks/{task}"
    for t in (other, task):
        assert (
            client.post(f"/api/tasks/{t}/advance", headers=headers).status_code == 200
        )
    events = client.get(path + "/decisions?version=1").json()
    assert [e["phase"] for e in events] == ["decision", "succeeded"]
    assert all(e["task"] == task for e in events)
    assert (
        client.get(path + f"/decisions?version=1&after={events[0]['id']}").json()
        == events[1:]
    )
    assert client.get(path + "/decisions?version=2").status_code == 409
    assert client.get(path + "/visuals?version=1").json() == []
    assert not monitor.exists()
    image = bytes.fromhex("89504e470d0a1a0a") + b"point"
    for t in (task, other):
        tracker.log_epoch(t + ".v1", 1, 1, 0.4, 0.5)
    tracker.log_visual(task + ".v1", "点映射", 1, image)
    tracker.log_visual(other + ".v1", "重建视图", 1, image)
    chart, frame = client.get(path + "/visuals?version=1").json()
    assert chart["rows"] == [[1, 0.4, 0.5]]
    assert frame["title"] == "点映射" and client.get(frame["url"]).content == image
    assert (
        client.get(
            path + "/frame", params=dict(version=1, name="重建视图", step=1)
        ).status_code
        == 404
    )
