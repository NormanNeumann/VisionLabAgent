import os, uuid
import pytest
from visionlab.policy import Spec, confirm
from visionlab.store import connect, import_history
from visionlab.agent import run


@pytest.mark.skipif(
    not os.getenv("VL_TEST_MYSQL"), reason="requires a dedicated MySQL test schema"
)
def test_mysql():
    engine = connect(os.environ["VL_TEST_MYSQL"])
    assert engine.dialect.name == "mysql"
    import_history(engine)
    assert import_history(engine) == 0
    name = uuid.uuid4().hex
    confirm(engine, name, Spec(request="replay", max_drop_pp=2, max_actions=3))
    assert run(engine, name)["state"] == "hold"


@pytest.mark.skipif(
    not os.getenv("VL_TEST_MYSQL"), reason="requires a dedicated MySQL test schema"
)
def test_two_workers_share_last_action():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from visionlab.harness import execute
    from visionlab.agent import snapshot

    engine = connect(os.environ["VL_TEST_MYSQL"])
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
