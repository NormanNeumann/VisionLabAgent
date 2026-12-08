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
