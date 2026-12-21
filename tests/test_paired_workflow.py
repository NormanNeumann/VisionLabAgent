import csv
from io import StringIO
from hashlib import sha256

import pytest
from sqlalchemy import func, select

from visionlab.agent import run
from visionlab.policy import Spec, confirm
from visionlab.report import report
from visionlab.store import ROOT, connect, datasets, tasks

TEMPLATE = (ROOT / "data/paired-template.csv").read_text()


@pytest.mark.parametrize("criterion,state", [("mean", "candidate"), ("each", "hold")])
def test_import_restart_and_independent_check(tmp_path, criterion, state):
    url = "sqlite:///" + str(tmp_path / "tasks.db")
    engine = connect(url)
    source = "\ufeff" + TEMPLATE.replace("\n", "\r\n")
    spec = Spec(
        mode="paired",
        request="检查我的实验",
        max_drop_pp=2,
        max_actions=2,
        criterion=criterion,
    )
    confirm(engine, "a", spec, source_csv=source)
    first = run(engine, "a", steps=1)
    assert first["options"] == ["verify"]
    assert first["timeline"][0]["result"]["seeds"] == [7, 9]
    engine.dispose()
    view = run(connect(url), "a")
    assert view["state"] == state
    checksum = sha256(source.encode()).hexdigest()
    assert view["skill"]["limits"]["source_sha256"] == checksum
    verified = view["timeline"][-1]["result"]
    assert verified["consistent"] and verified["evidence"] == checksum
    assert verified["paired"]["sky"] == pytest.approx([-0.03, 0.01])
    assert checksum in report(view) and "7 / +8.00 / -3.00" in report(view)


@pytest.mark.parametrize(
    "source",
    [
        TEMPLATE + TEMPLATE.splitlines()[1] + "\n",
        TEMPLATE.rsplit("9,candidate", 1)[0],
        TEMPLATE.replace("0.60", "90"),
        TEMPLATE.replace("0.60", "nan"),
        TEMPLATE.replace(",window,", ",sky,"),
        TEMPLATE.splitlines()[0],
    ],
)
def test_invalid_import_is_atomic(source):
    engine = connect("sqlite://")
    with pytest.raises(ValueError):
        confirm(
            engine,
            "bad",
            Spec(mode="paired", request="test", max_drop_pp=2, max_actions=2),
            source_csv=source,
        )
    with engine.connect() as conn:
        for table in (tasks, datasets):
            assert conn.scalar(select(func.count()).select_from(table)) == 0


def test_threshold_boundary_and_recorded_source():
    engine = connect("sqlite://")
    source = TEMPLATE.replace("0.77", "0.78")
    spec = Spec(
        mode="paired",
        request="复核边界",
        max_drop_pp=2,
        max_actions=2,
        criterion="each",
    )
    confirm(engine, "boundary", spec, source_csv=source)
    assert run(engine, "boundary")["state"] == "candidate"


def test_imported_historical_results_match_registered_tool():
    from visionlab.store import import_history

    engine = connect("sqlite://")
    import_history(engine)
    fields = ["seed", "config", "building", "sky", "window", "stairs"]
    out = StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    with (ROOT / "data/evaluation.csv").open() as f:
        for r in csv.DictReader(f):
            if r["role"] == "confirmation" and r["arm"] == "multi":
                writer.writerow(
                    dict(r, config=r["config"].replace("selected", "candidate"))
                )
    spec = Spec(request="复核同一批数据", max_drop_pp=2, max_actions=2)
    confirm(engine, "history", spec)
    confirm(
        engine,
        "mine",
        spec.model_copy(update={"mode": "paired"}),
        source_csv=out.getvalue(),
    )
    old, new = [run(engine, name) for name in ("history", "mine")]
    assert old["state"] == new["state"] == "hold"
    for metric in ("sky", "building", "miou"):
        a, b = [v["timeline"][0]["result"]["metrics"][metric] for v in (old, new)]
        assert a["by_seed"] == pytest.approx(b["by_seed"])
