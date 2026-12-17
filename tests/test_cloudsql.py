from unittest.mock import Mock

import pytest
from sqlalchemy import select

from visionlab import cloudsql, cloud_setup
from visionlab.research import items
from visionlab.store import connect, samples, import_history

INSTANCE = "example:asia-northeast1:vl-test"


def test_opt_in(monkeypatch):
    monkeypatch.delenv("VL_DATABASE_URL", raising=False)
    monkeypatch.setenv("VL_CLOUD_SQL_INSTANCE", "")
    with pytest.raises(ValueError):
        connect()
    monkeypatch.setenv("VL_CLOUD_SQL_INSTANCE", INSTANCE)
    monkeypatch.setenv("VL_DATABASE_URL", "sqlite://")
    with pytest.raises(ValueError):
        connect()
    assert connect("sqlite://").dialect.name == "sqlite"
    monkeypatch.delenv("VL_DATABASE_URL")
    monkeypatch.setenv("VL_CLOUD_SQL_USER", "root")
    with pytest.raises(ValueError):
        connect()


def test_connector_and_cleanup(monkeypatch):
    cfg = cloudsql.Config(INSTANCE)
    connector = Mock()
    monkeypatch.setenv("VL_CLOUD_SQL_PASSWORD", "secret/not-in-url")
    monkeypatch.setattr(cloudsql, "open_connector", lambda config: connector)
    engine = cloudsql.cloud_engine(cfg)
    assert "secret" not in str(engine.url)
    connector.connect.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError, match="offline"):
        engine.connect()
    assert connector.connect.call_args.args == (INSTANCE, "pymysql")
    assert connector.connect.call_args.kwargs["user"] == "visionlab_app"
    engine.dispose()
    connector.close.assert_called_once()


def test_copy_idempotent_and_conflict_rollback(tmp_path):
    path = tmp_path / "vl.sqlite3"
    local = connect(f"sqlite:///{path}")
    import_history(local)
    with local.begin() as db:
        db.execute(
            items.insert().values(id="demo", revision=1, payload={"name": "中文"})
        )
    target = connect("sqlite://")
    counts = cloud_setup.copy_snapshot(path, target)
    assert counts["samples"] == 138 and counts["research_items"] == 1
    assert not any(cloud_setup.copy_snapshot(path, target).values())
    with target.begin() as db:
        db.execute(samples.update().values(kind="changed"))
        db.execute(items.delete())
    with pytest.raises(ValueError, match="回滚"):
        cloud_setup.copy_snapshot(path, target)
    with target.connect() as db:
        assert db.scalar(select(items.c.id)) is None
    with local.connect() as db:
        assert db.scalar(select(items.c.payload)) == {"name": "中文"}


def test_scoped_accounts(monkeypatch):
    from unittest.mock import MagicMock

    connector = MagicMock()
    cursor = connector.connect.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(0,), None, None]
    vault = Mock()
    vault.get_password.return_value = None
    monkeypatch.setattr(cloud_setup, "open_connector", lambda cfg: connector)
    cloud_setup.provision(cloudsql.Config(INSTANCE), vault, "test-admin-password")
    grants = [
        call.args
        for call in cursor.execute.call_args_list
        if call.args[0].startswith("GRANT")
    ]
    assert len(grants) == 2
    assert "ON `visionlab`.*" in grants[0][0] and grants[0][1] == ("visionlab_app",)
    assert r"ON `visionlab\_test`.*" in grants[1][0] and grants[1][1] == (
        "visionlab_ci",
    )
    assert "test-admin-password" not in str(vault.mock_calls)
    assert vault.set_password.call_count == 2
    assert (
        vault.set_password.call_args_list[0].args[2]
        != vault.set_password.call_args_list[1].args[2]
    )
    connector.close.assert_called_once()


def test_existing_user_without_password_is_untouched(monkeypatch):
    from unittest.mock import MagicMock

    connector = MagicMock()
    cursor = connector.connect.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [(1,), (1,)]
    vault = Mock()
    vault.get_password.return_value = None
    monkeypatch.setattr(cloud_setup, "open_connector", lambda cfg: connector)
    with pytest.raises(RuntimeError, match="未改写"):
        cloud_setup.provision(cloudsql.Config(INSTANCE), vault, "test-admin-password")
    assert all(
        call.args[0].startswith("SELECT") for call in cursor.execute.call_args_list
    )
    vault.set_password.assert_not_called()
