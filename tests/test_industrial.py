from pathlib import Path
import csv
import io
import re
import zipfile
import pytest
from fastapi.testclient import TestClient
from visionlab import tracker, gce
from visionlab.api import create_app
from visionlab.store import connect
from visionlab.optimization import optimize


@pytest.mark.parametrize(
    "kind,methods,columns",
    [
        ("padim", ["B0", "R"], ["B0_diag", "R_PaDiM"]),
        ("patchcore", ["PC10", "PC01"], ["PC10", "PC01"]),
    ],
)
def test_score_tuning_isolated(tmp_path, monkeypatch, kind, methods, columns):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    path = tmp_path / (kind + "_dev.zip")

    def table(rows):
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        return buf.getvalue()

    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "calibration.csv",
            table([["sample", *columns]] + [[f"cal{i}", i, i] for i in range(64)]),
        )
        z.writestr(
            "diagnostic_predictions.csv",
            table(
                [["sample", "label", *[m + "_score" for m in methods]]]
                + [[f"diag{i}", i % 2, 1, 62 if i % 2 else 1] for i in range(40)]
            ),
        )
    report = optimize(path, "test")
    assert report["verified"] and len(report["selection"]) == 8
    assert report["params"][0] == methods[1]
    assert report["results"]["选定配置"] == dict(n=20, positive=10, fp=0, miss=0)
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("final_predictions.csv", "sealed")
    with pytest.raises(ValueError, match="拒绝"):
        optimize(path, "test")


def test_runtime_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    c = TestClient(create_app(connect("sqlite:///" + str(tmp_path / "t.db"))))
    c.headers["X-VisionLab"] = re.search("token='([^']+)'", c.get("/").text)[1]
    assert c.post(
        "/api/research/studies", json=dict(id="test", name="t", question="q")
    ).is_success
    path = "/api/research/items/test"
    tasks = []

    def execute(args):
        tasks.append(args)
        tracker.event(args.run_id, "completed")

    monkeypatch.setattr(gce, "command", execute)
    assert c.post(path + "/run", json=dict(mode="screw", revision=1)).status_code == 403
    assert (
        c.post(
            path + "/run", json=dict(mode="screw", revision=1, minutes=181)
        ).status_code
        == 422
    )
    assert c.post(path + "/run", json=dict(mode="zxing", revision=1)).status_code == 403
    inp = dict(mode="zxing", vm="vl-test", project=gce.PROJECT, authorize_upload=True)
    assert c.post(path + "/run", json=dict(inp, revision=1)).status_code == 403
    assert c.post("/api/research/execution-policy", json={"gcp_enabled": True}).is_success
    assert c.post(path + "/run", json=dict(inp, data="/tmp", revision=1)).status_code == 422
    assert c.post(path + "/run", json=dict(inp, revision=2)).status_code == 409
    assert not tasks
    r = c.post(path + "/run", json=dict(inp, revision=1, optimize=True))
    assert r.status_code == 202 and len(tasks) == 1 and tasks[0].optimize
    assert tasks[0].run_on == "vl-test" and tasks[0].zxing
    status = c.get(path + "/monitor?revision=1").json()
    assert (
        r.json()["run"] == status["run"]
        and status["events"][-1]["title"] == "completed"
    )
    assert (
        c.get(
            path + "/monitor/artifact", params=dict(revision=1, artifact="../../foo")
        ).status_code
        == 404
    )


def test_remote_budget_stream(tmp_path, monkeypatch):
    args = []
    events = []

    def fake(*cmd, read=False, stream=None):
        args.append(cmd)
        if cmd[0] == "scp" and ":" in cmd[1]:
            Path(cmd[2]).touch()
        if read:
            return dict(
                status="RUNNING",
                networkInterfaces=[{}],
                labels={"visionlab": "industrial-dev"},
                guestAccelerators=[
                    dict(acceleratorType="nvidia-tesla-t4", acceleratorCount=1)
                ],
            )
        if stream:
            stream("VL_STEP PaDiM-Screw 3/7")
            stream("VL_GPU 82, 2010")
            stream("private data")

    monkeypatch.setattr(gce, "gcloud", fake)
    bundle = tmp_path / ("vl" + "b" * 32)
    bundle.mkdir()
    gce.remote_run(
        "test",
        gce.ZONES[0],
        bundle,
        minutes=8,
        trace=lambda title, **kw: events.append(title),
    )
    assert "8m bash run.sh" in str(args)
    assert len(events) == 4 and "82%" in events[2]
    assert "private" not in str(events)
