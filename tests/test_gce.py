import hashlib
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from visionlab import gce
from visionlab.api import create_app
from visionlab.store import connect


@pytest.mark.parametrize(
    "global_limit,used,l4_used,expected",
    [(0, 0, 0, None), (1, 1, 0, None), (1, 0, 0, "T4"), (1, 0, 1, "T4")],
)
def test_quota(monkeypatch, global_limit, used, l4_used, expected):
    def cloud(*args, read):
        assert read and args[1] == "describe"
        return {
            "quotas": [
                dict(metric=m, limit=l, usage=u)
                for m, l, u in [
                    ("GPUS_ALL_REGIONS", global_limit, used),
                    ("NVIDIA_L4_GPUS", 1, l4_used),
                    ("NVIDIA_T4_GPUS", 1, 0),
                ]
            ]
        }

    monkeypatch.setattr(gce, "gcloud", cloud)
    assert gce.quota_status()["preferred"] == expected


def test_gce_web(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        gce, "quota_status", lambda: calls.append(True) or {"preferred": "T4"}
    )
    with TestClient(
        create_app(connect("sqlite:///" + str(tmp_path / "gce.db")))
    ) as client:
        page = client.get("/").text
        assert 'id="gce-check"' in page
        path = "/api/research/gce/quota"
        assert client.post(path).status_code == 403 and not calls
        token = re.search("token='([^']+)'", page)[1]
        client.headers["X-VisionLab"] = token
        assert client.post(path).status_code == 403 and not calls
        assert client.post("/api/research/execution-policy", json={"gcp_enabled": True}).is_success
        assert client.post(path).json() == {
            "preferred": "T4"
        }
        assert len(calls) == 1


def test_offline_bundle(tmp_path, monkeypatch):
    src = tmp_path.resolve() / "screw"
    for folder, n in [("train/good", 320), ("test/good", 41)] + [
        ("test/" + d, 23 if i == 0 else 24) for i, d in enumerate(gce.DEFECTS)
    ]:
        (src / folder).mkdir(parents=True)
        for i in range(n):
            (src / folder / f"{i:03}.png").write_bytes(b"image")
            if not folder.endswith("good"):
                mask = src / "ground_truth" / Path(folder).name / f"{i:03}_mask.png"
                mask.parent.mkdir(parents=True, exist_ok=True)
                mask.write_bytes(b"mask")
    (src / ".env").write_text("private")
    digest = hashlib.sha256(b"test").hexdigest()[:8]
    name = f"model-{digest}.pth"
    monkeypatch.setattr(gce, "WEIGHTS", (name,))
    (tmp_path / name).write_bytes(b"test")
    dest = tmp_path / "bundle"
    gce.prepare(dest, src, tmp_path)
    assert not (dest / "screw/.env").exists()
    assert all(p.stat().st_size for p in (dest / "screw/train/good").glob("*.png"))
    for folder in (dest / "screw/test").iterdir():
        files = sorted(
            folder.glob("*.png"),
            key=lambda p: hashlib.sha256(
                json.dumps([42, p.relative_to(dest / "screw").as_posix()]).encode()
            ).hexdigest(),
        )
        for i, file in enumerate(files):
            assert bool(file.stat().st_size) == (i < len(files) // 2)
            if folder.name != "good":
                mask = (
                    dest
                    / "screw/ground_truth"
                    / folder.name
                    / (file.stem + "_mask.png")
                )
                assert bool(mask.stat().st_size) == bool(file.stat().st_size)
    assert 'PADIM_ZIP = "padim_dev.zip"' in (dest / "patchcore.py").read_text()
    for i in range(3):
        assert "RUN_FINAL = AUTO_DOWNLOAD = False" in gce.script(i)
    (tmp_path / name).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="校验失败"):
        gce.prepare(tmp_path / "bad", src, tmp_path)


def test_iap_only(tmp_path, monkeypatch):
    calls = []
    (tmp_path / ("vl" + "a" * 32)).mkdir()
    vm = dict(
        guestAccelerators=[dict(acceleratorCount=1, acceleratorType="nvidia-tesla-t4")],
        status="RUNNING",
        labels=dict(visionlab="industrial-dev"),
        networkInterfaces=[dict(accessConfigs=[{"type": "ONE_TO_ONE_NAT"}])],
    )

    def cloud(*args, read=False):
        calls.append(args)
        if args[0] == "scp" and ":" in args[1]:
            Path(args[2]).touch()
        return vm

    monkeypatch.setattr(gce, "gcloud", cloud)
    with pytest.raises(ValueError):
        gce.remote_run("vl-test", gce.ZONES[0], tmp_path / ("vl" + "a" * 32))
    assert len(calls) == 1
    vm["networkInterfaces"] = [{}]
    gce.remote_run("vl-test", gce.ZONES[0], tmp_path / ("vl" + "a" * 32))
    assert [args[0] for args in calls[2:]] == ["scp", "ssh", "scp", "scp"]
    assert all("--tunnel-through-iap" in args for args in calls[2:])


def test_cloud_inventory(monkeypatch):
    base = dict(name="cpu", status="RUNNING", labels={"visionlab": "industrial-dev"},
                zone="zones/" + gce.ZONES[0], networkInterfaces=[{}])
    def inventory(*args, read=False):
        assert args == ("instances", "list") and read
        return [
            base, dict(base, status="TERMINATED"), dict(base, labels={}),
            dict(base, networkInterfaces=[dict(ipv6AccessConfigs=[{"type": "public"}])]),
            dict(base, zone="other"), dict(base, name="t4", guestAccelerators=[
                dict(acceleratorType="types/nvidia-tesla-t4", acceleratorCount=1)
            ]),
        ]
    monkeypatch.setattr(gce, "gcloud", inventory)
    assert [x["device"] for x in gce.instances()["instances"]] == ["CPU", "T4"]
    with pytest.raises(ValueError):
        gce.machine(base, False)
    with pytest.raises(ValueError):
        gce.machine(dict(base, guestAccelerators=[
            dict(acceleratorType="types/nvidia-l4", acceleratorCount=1)
        ]), False)


def test_no_local_fallback(tmp_path, monkeypatch):
    from argparse import Namespace
    monkeypatch.setattr(gce, "ROOT", tmp_path)
    monkeypatch.setattr(gce, "gcloud", lambda *a, **kw: pytest.fail("unexpected call"))
    args = Namespace(prepare=False, zxing=True, run_on=None, run_id=None)
    with pytest.raises(ValueError, match="仅允许云端"):
        gce.command(args)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("zxing", [True, False])
def test_remote_scripts(tmp_path, zxing):
    import subprocess
    if not zxing:
        for i, name in enumerate(gce.kinds(False)):
            (tmp_path / (name + ".py")).write_text(gce.script(i))
    gce.package_worker(tmp_path, zxing=zxing, optimize=True)
    worker = (tmp_path / "run.sh").read_text()
    subprocess.run(["bash", "-n"], input=worker, text=True, check=True)
    assert "Google Compute Engine" in worker
    assert ("CUDA_VISIBLE_DEVICES=\"\"" in worker) == zxing
    assert ("CUDA T4 required" in worker) != zxing
    for name in gce.kinds(zxing):
        assert f"{name}_dev.zip" in worker
        assert f"{name}.py" in worker
    assert sorted(p.name for p in (tmp_path / "visionlab").iterdir()) == [
        "__init__.py", "optimization.py", "recheck.py", "tracker.py"
    ]


def test_zxing_remote_and_recovery(tmp_path, monkeypatch):
    from argparse import Namespace
    import subprocess
    import zipfile
    from visionlab import optimization
    notebook = gce.script(2)
    monkeypatch.setattr(gce, "script", lambda index: notebook if index == 2 else pytest.fail())
    monkeypatch.setattr(gce, "ROOT", tmp_path)
    monkeypatch.setenv("VL_DB", str(tmp_path / "monitor.db"))
    monkeypatch.setattr(optimization, "optimize", lambda *a: pytest.fail("local execution"))
    actions = []
    def remote(*args, read=False, stream=None):
        actions.append(args[0])
        if read:
            return dict(status="RUNNING", labels={"visionlab": "industrial-dev"},
                        networkInterfaces=[{}])
        assert "--tunnel-through-iap" in args
        if args[0] == "ssh":
            subprocess.run(["bash", "-n"], input=args[3], text=True, check=True)
            if "nohup" in args[3]:
                assert "timeout" in args[3] and "flock" in args[3]
                stream("VL_STEP ZXing-DataMatrix 1/8")
            else:
                assert "exit.code" in args[3] and "run.sh" not in args[3]
        if args[0] == "scp" and ":" in args[1]:
            target = Path(args[2])
            if "dev.zip" in args[1]:
                with zipfile.ZipFile(target, "w") as z:
                    z.writestr("report.md", "mock")
            else:
                source = target.parent / "zxing_dev.zip"
                target.write_text(json.dumps(dict(
                    kind="zxing", verified=True, params=[2, False],
                    input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    results={"选定配置": {"n": 1, "correct": 1, "reject": 0, "wrong": 0}}
                )))
    monkeypatch.setattr(gce, "gcloud", remote)
    args = Namespace(prepare=False, run_on="vl-test", run_id=None, zone=gce.ZONES[0],
                     minutes=10, zxing=True, optimize=True)
    job = gce.command(args)
    assert actions == ["instances", "scp", "ssh", "scp", "scp"]
    actions.clear()
    info = gce.command(Namespace(collect=job["job"], prepare=False, run_on=None,
                                 zxing=False, optimize=False))
    assert info["action"] == "collected" and info["run"] == job["run"]
    assert actions == ["instances", "ssh", "scp", "scp"]
    archive = Path(info["directory"]) / "zxing_dev.zip"
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="不匹配"):
        gce.publish_result(info["run"], archive)


@pytest.mark.parametrize("mode,limit", [("t4", "30m"), ("cpu", "15m")])
def test_review_only_vm_plan(mode, limit):
    from scripts.gce_plan import plan
    cmd = plan(mode=mode, name="vl-test", zone=gce.ZONES[0],
               image="test-image", subnet="test-subnet")
    assert all(flag in cmd for flag in ("--no-address", "--no-service-account", "--no-scopes"))
    assert "--max-run-duration=" + limit in cmd
    assert "--instance-termination-action=STOP" in cmd
    assert ("--accelerator=type=nvidia-tesla-t4,count=1" in cmd) == (mode == "t4")


def test_no_retry_on_connection_failure(tmp_path, monkeypatch):
    import subprocess
    calls = []
    def fail(*args, **kwargs):
        calls.append(args[0])
        if kwargs.get("read"):
            return dict(status="RUNNING", labels={"visionlab": "industrial-dev"},
                        networkInterfaces=[{}])
        if args[0] == "ssh":
            raise subprocess.CalledProcessError(255, "ssh")
    monkeypatch.setattr(gce, "gcloud", fail)
    bundle = tmp_path / ("vl" + "c" * 32)
    bundle.mkdir()
    with pytest.raises(subprocess.CalledProcessError):
        gce.remote_run("test", gce.ZONES[1], bundle, zxing=True, optimize=True)
    assert calls == ["instances", "scp", "ssh"]
    assert not (bundle.parent / "zxing_dev.zip").exists()


def test_region_selection():
    assert gce.configured_zones("") == ("asia-northeast1-a", "asia-northeast1-c")
    assert gce.configured_zones("asia-northeast3-c")[0] == "asia-northeast3-c"
    assert gce.configured_zones("us-central1-a")[0] == "us-central1-a"
    assert gce.configured_zones("asia-northeast1-c").count("asia-northeast1-c") == 1
    for invalid in ("asia-northeast1", "--other", "us-east1-b --other"):
        with pytest.raises(ValueError):
            gce.configured_zones(invalid)


def test_readonly_trial_inventory(monkeypatch):
    from scripts.gce_trial_status import inventory
    name="vl-t4-trial-1217"
    calls=[]
    def read(group,verb,*args,**opts):
        assert verb=="list" and opts["read"] and len(args)==1
        calls.append(group)
        if group=="instances":
            return [dict(name=name,zone="zones/test",status="STOPPING")]
        if group=="disks":
            return [dict(name=name,zone="zones/test",sizeGb="100"),dict(name=name+"-other")]
        failed=dict(targetLink="/instances/"+name,status="RUNNING",error={"errors":[{"code":"ZONE_RESOURCE_POOL_EXHAUSTED"}]})
        return [failed,dict(failed,targetLink="/instances/"+name+"-other")]
    monkeypatch.setattr(gce,"gcloud",read)
    data=inventory(name)
    assert data["instances"][0]["status"]=="STOPPING" and data["instances"][0]["start"] is None
    assert len(data["disks"])==len(data["operations"])==1
    assert calls==["instances","disks","operations"]
    with pytest.raises(ValueError):
        inventory("--invalid")
