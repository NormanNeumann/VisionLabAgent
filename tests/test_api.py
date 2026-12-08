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
