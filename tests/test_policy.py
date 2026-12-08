from concurrent.futures import ThreadPoolExecutor
import pytest
from visionlab.policy import Spec, confirm, GPU, skill
from visionlab.store import connect, import_history
from visionlab.harness import execute


def setup(tmp_path, limit=3):
    e = connect("sqlite:///" + str(tmp_path / "test.db"))
    import_history(e)
    s = Spec(request="冻结编码器", max_drop_pp=2, max_actions=limit)
    confirm(e, "a", s)
    return e, s


def test_guard(tmp_path):
    e, s = setup(tmp_path)
    with pytest.raises(PermissionError):
        execute(e, "a", 1, "train_encoder")
    with pytest.raises(PermissionError):
        execute(e, "a", 1, "compare", "review")
    assert execute(e, "a", 1, "compare") == execute(e, "a", 1, "compare")
    assert execute(e, "a", 1, "verify")["result"]["consistent"]
    with e.connect() as db:
        assert skill(db, "a")["remaining"] == 1
    confirm(e, "a", s, 1)
    with pytest.raises(PermissionError):
        execute(e, "a", 1, "compare")
    with pytest.raises(ValueError):
        confirm(e, "a", s, 1)


def test_budget(tmp_path):
    e, _ = setup(tmp_path, 1)

    def attempt(a):
        try:
            execute(e, "a", 1, a)
            return True
        except RuntimeError:
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, ["compare", "factorial"])) == 1


def test_cost():
    assert GPU(mode="fixed", rate=50).ledger([60, 60]) == dict(
        minutes=120, fixed=50, incremental=0
    )
    assert GPU(mode="metered", rate=3).ledger([30, 60])["incremental"] == 4.5
    assert GPU().ledger([100])["incremental"] == 0
    with pytest.raises(ValueError):
        GPU(mode="metered")
