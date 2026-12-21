import re
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from visionlab.api import create_app
from visionlab.store import connect


def test_workbench(tmp_path):
    client = TestClient(create_app(connect("sqlite:///" + str(tmp_path / "test.db"))))
    token = re.search("token='([^']+)'", client.get("/").text)[1]
    headers = {"X-VisionLab": token}
    spec = dict(request="回放", max_drop_pp=2, max_actions=3)
    assert client.post("/api/tasks", json=spec).status_code == 403
    view = client.post("/api/tasks", headers=headers, json=spec).json()
    resource = "/api/tasks/" + view["skill"]["task"]
    assert not client.get(resource + "/events").text
    for _ in range(3):
        view = client.post(resource + "/advance", headers=headers).json()
    assert view["state"] == "hold"
    assert client.get(resource + "/events").text.count("data: ") == 3


def test_product_workflow(tmp_path):
    from visionlab.store import ROOT

    url = "sqlite:///" + str(tmp_path / "product.db")
    client = TestClient(create_app(connect(url)))
    headers = {"X-VisionLab": re.search("token='([^']+)'", client.get("/").text)[1]}
    source = client.get("/api/paired-template.csv").content
    assert source == (ROOT / "data/paired-template.csv").read_bytes()
    source = b"\xef\xbb\xbf" + source.replace(b"\n", b"\r\n")
    spec = dict(
        request="独立项目",
        mode="paired",
        max_drop_pp=2,
        max_actions=2,
        source_csv=source.decode("utf-8"),
    )
    invalid = client.post(
        "/api/tasks", json=dict(spec, source_csv="x"), headers=headers
    )
    assert invalid.status_code == 422 and client.get("/api/tasks").json()["items"] == []
    view = client.post("/api/tasks", json=spec, headers=headers).json()
    task = view["skill"]["task"]
    path = "/api/tasks/" + task
    checkpoint = {"version": 1, "completed": 0}
    assert (
        client.post(path + "/advance", json=checkpoint, headers=headers).status_code
        == 200
    )
    assert (
        client.post(path + "/advance", json=checkpoint, headers=headers).status_code
        == 409
    )
    assert client.get(path).json()["skill"]["remaining"] == 1
    client = TestClient(create_app(connect(url)))
    headers = {"X-VisionLab": re.search("token='([^']+)'", client.get("/").text)[1]}
    assert client.get("/api/tasks").json()["items"][0]["task"] == task
    assert client.get(path + "/source.csv?version=1").content == source
    assert client.get(path + "/report?completed=2").status_code == 409
    result = client.post(
        path + "/advance", json={"version": 1, "completed": 1}, headers=headers
    )
    assert result.json()["state"] == "candidate"
    assert "独立进程复算" in client.get(path + "/report?version=1&completed=2").text
    legacy = client.post(path + "/advance", json={}, headers=headers)
    assert legacy.status_code == 200 and len(legacy.json()["timeline"]) == 2


def test_create_retry_with_frozen_input(tmp_path):
    import uuid

    client = TestClient(create_app(connect("sqlite:///" + str(tmp_path / "retry.db"))))
    headers = {
        "X-VisionLab": re.search("token='([^']+)'", client.get("/").text)[1],
        "Idempotency-Key": str(uuid.uuid4()),
    }
    spec = dict(
        request="比较",
        mode="paired",
        max_drop_pp=2,
        max_actions=2,
        source_csv=client.get("/api/paired-template.csv").text,
    )
    a = client.post("/api/tasks", headers=headers, json=spec)
    b = client.post("/api/tasks", headers=headers, json=spec)
    assert a.status_code == b.status_code == 200 and a.json() == b.json()
    assert len(client.get("/api/tasks").json()["items"]) == 1
    assert (
        client.post(
            "/api/tasks", headers=headers, json=dict(spec, max_drop_pp=10)
        ).status_code
        == 409
    )
