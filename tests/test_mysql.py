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


@pytest.fixture
def isolated_execution_policy(engine):
    """Restore the dedicated schema's policy even when a checkpoint assertion fails."""
    from sqlalchemy import select
    from visionlab.research import settings
    from visionlab.store import meta

    meta.create_all(engine)

    policy = settings.c.id == "execution_policy"
    with engine.begin() as db:
        original = db.execute(select(settings).where(policy)).mappings().first()
        db.execute(settings.delete().where(policy))
    try:
        yield
    finally:
        with engine.begin() as db:
            db.execute(settings.delete().where(policy))
            if original is not None:
                db.execute(settings.insert().values(**original))


def test_loop_checkpoint_mysql(engine, monkeypatch, tmp_path, isolated_execution_policy):
    """Dry planning on the dedicated test schema. Never contacts Compute Engine."""
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from visionlab import research, loop, gce, loop_transport

    def unexpected_transport(*args, **kwargs):
        pytest.fail("dry checkpoint test attempted cloud transport")

    monkeypatch.setattr(loop_transport, "perform", unexpected_transport)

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
        assert c.post(base, json=spec).status_code == 403
        with engine.begin() as db:
            db.execute(research.settings.insert().values(
                id="execution_policy",
                payload=research.ExecutionPolicy(gcp_enabled=True).model_dump(),
            ))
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


def test_mysql_model_lease_and_settlement(engine):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException
    from visionlab import quota
    from visionlab.research import items, leases
    from visionlab.store import meta

    meta.create_all(engine)
    item, call = uuid.uuid4().hex, uuid.uuid4().hex
    entry = dict(id=call, message="job", role="main", status="调用中", limit_k=1, started=1)
    with engine.begin() as db:
        db.execute(items.insert().values(id=item, revision=1, payload=dict(id=item, revision=1)))
        owner = quota.register(db, item, 1, entry, "test", "")
    with engine.begin() as db:
        assert owner.live(db) and not quota.pending_review(db, call, entry)
        db.execute(leases.update().where(leases.c.id == owner.key).values(expires=0))
    spec = quota.Reconciliation(
        revision=1, call_revision=1, fingerprint=quota.fingerprint(item, 1, call, entry),
        confirmed_stopped=True, reason="receipt", tokens=321,
    )

    def settle(_):
        try:
            with engine.begin() as db:
                quota.reconcile(db, item, call, spec)
                return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(settle, range(2))) == [200, 409]
    with engine.begin() as db:
        assert not owner.release(db)
        assert quota.totals(db, item)["used"] == 321
