import pytest, shutil
from visionlab import tracker
from visionlab.store import connect, import_history, import_monitor, ROOT, history
from visionlab.metrics import compare, factorial, pair


def test_import(tmp_path):
    e = connect("sqlite://")
    assert import_history(e) == 138 and import_history(e) == 0
    with e.connect() as db:
        assert [
            len(history(db, k)) for k in ("training", "selection", "evaluation")
        ] == [24, 90, 24]
        assert compare(db)["metrics"]["sky"]["delta"] == pytest.approx(-0.09958658)
        assert factorial(db)["metrics"]["miou"]["sign_change"]
    with pytest.raises(ValueError):
        pair([])
    shutil.copytree(ROOT / "data", tmp_path / "raw")
    f = tmp_path / "raw/training.csv"
    f.write_text(f.read_text().replace("0.1963685303926468", "0.17"))
    with pytest.raises(ValueError):
        import_history(e, tmp_path / "raw")


def test_capture(tmp_path, monkeypatch):
    file = tmp_path / "logs.sqlite"
    monkeypatch.setenv("VL_DB", str(file))
    tracker.log_epoch("seg", 5, 10, 0.2)
    e = connect("sqlite://")
    assert import_monitor(e, file, "colab") == 1
    assert import_monitor(e, file, "colab") == 0


def test_mysql_precision():
    from sqlalchemy.dialects import mysql
    from visionlab.store import EvidenceJSON

    value = {"mean_l1": 0.23636120557785034, "role": "多图"}
    codec = EvidenceJSON()
    dialect = mysql.dialect()
    serialized = codec.process_bind_param(value, dialect)
    assert codec.process_result_value(serialized, dialect) == value
