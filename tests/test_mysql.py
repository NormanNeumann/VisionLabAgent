import os, uuid
import pytest
from visionlab.policy import Spec, confirm
from visionlab.store import connect, import_history
from visionlab.agent import run


@pytest.fixture
def engine(monkeypatch):
    instance = os.getenv("VL_CLOUD_SQL_TEST_INSTANCE")
    if instance:
        monkeypatch.setenv("VL_CLOUD_SQL_INSTANCE", instance)
        monkeypatch.setenv("VL_CLOUD_SQL_DB", "visionlab_test")
        monkeypatch.setenv("VL_CLOUD_SQL_USER", "visionlab_ci")
        monkeypatch.delenv("VL_CLOUD_SQL_PASSWORD", raising=False)
        db = connect()
    elif os.getenv("VL_TEST_MYSQL"):
        db = connect(os.environ["VL_TEST_MYSQL"])
    else:
        pytest.skip("requires a dedicated MySQL test schema")
    try:
        yield db
    finally:
        db.dispose()


def test_mysql(engine):
    assert engine.dialect.name == "mysql"
    import_history(engine)
    assert import_history(engine) == 0
    name = uuid.uuid4().hex
    confirm(engine, name, Spec(request="replay", max_drop_pp=2, max_actions=3))
    assert run(engine, name)["state"] == "hold"


def test_two_workers_share_last_action(engine):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from visionlab.harness import execute
    from visionlab.agent import snapshot

    import_history(engine)
    task = uuid.uuid4().hex
    confirm(engine, task, Spec(request="budget", max_drop_pp=2, max_actions=1))
    start = Barrier(2)

    def worker(action):
        start.wait(timeout=10)
        try:
            execute(engine, task, 1, action)
            return True
        except RuntimeError as error:
            assert str(error) == "budget exhausted"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(worker, ["compare", "factorial"])) == 1
    view = snapshot(engine, task)
    assert view["skill"]["remaining"] == 0 and len(view["timeline"]) == 1


def test_study_monitor_mysql(engine, monkeypatch, tmp_path):
    import re
    from fastapi.testclient import TestClient
    from visionlab.api import create_app
    from visionlab import tracker
    from visionlab.store import meta

    meta.create_all(engine)
    monkeypatch.setenv("VL_DB", str(tmp_path / "readings.db"))
    run = uuid.uuid4().hex
    tracker.log_epoch(run, 1, 2, 0.23, 0.34)
    with TestClient(create_app(engine)) as c:
        c.headers["X-VisionLab"] = re.search("token='([^']+)'", c.get("/").text)[1]
        assert c.post(
            "/api/research/studies",
            json=dict(id=run, name="monitor", question="is it linked?"),
        ).is_success
        url = "/api/research/items/" + run + "/monitor"
        assert c.post(url, json=dict(revision=1, run=run, source="local")).is_success
        assert c.get(url + "?revision=1").json()["best"] == [1, 0.34]


def test_loop_checkpoint_mysql(engine, monkeypatch, tmp_path):
    """Dry planning on the dedicated test schema. Never contacts Compute Engine."""
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from visionlab import research, loop, gce

    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.sqlite"))
    item = uuid.uuid4().hex
    research.save(engine, research.Study(id=item, name="云端读码", question="是否减少拒读？"))
    api = FastAPI()
    api.include_router(loop.router(engine))
    base = "/items/" + item + "/loops"
    spec = dict(
        id=uuid.uuid4().hex, revision=1, project=gce.PROJECT, zone=gce.ZONES[0],
        vm="vl-test", authorize_upload=True, mode="step",
    )
    with TestClient(api) as c:
        assert c.post(base, json=spec).status_code == 202
        path = base + "/vl" + spec["id"]
        run = c.get(path).json()
        assert run["status"] == "waiting" and run["question"] == "是否减少拒读？"
        other = dict(spec, id=uuid.uuid4().hex)
        assert c.post(base, json=other).status_code == 409
        assert c.post(path + "/control", json=dict(action="cancel", seq=run["seq"])).json()["status"] == "cancelled"
        assert c.post(base, json=other).status_code == 202
        path = base + "/vl" + other["id"]
        seq = c.get(path).json()["seq"]
        assert c.post(path + "/control", json=dict(action="cancel", seq=seq)).is_success
