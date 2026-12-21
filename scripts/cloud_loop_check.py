"""Development-only acceptance inside Google Cloud. No IAP, no model, no VM provisioning."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
from visionlab import loop, research, loop_transport, gce
from visionlab.loop_worker import require_cloud
from visionlab.store import connect


def main():
    require_cloud()
    root = Path.cwd() / ("acceptance-" + uuid.uuid4().hex[:10])
    root.mkdir()
    print("VL_ROOT", root.name, flush=True)
    os.environ.update(
        VL_DB=str(root / "monitor.sqlite3"),
        MPLBACKEND="Agg",
        CUDA_VISIBLE_DEVICES="",
        PIP_NO_INDEX="1",
    )
    engine = connect("sqlite:///" + str(root / "app.sqlite3"))
    research.save(
        engine,
        research.Study(
            id="dm",
            name="Data Matrix",
            question="能否在误读和新增失败均为零的约束下减少拒读？",
        ),
    )
    app = FastAPI()
    app.include_router(loop.router(engine))
    c = TestClient(app)
    path = "/items/dm/loops"

    def execute(r):
        job = root / r["id"]
        if not job.exists():
            if loop_transport.package(job, r["seed"]) != r["bundle"]:
                raise ValueError("Worker version mismatch")
        req = loop_transport.request_for(r)
        step = "step-" + str(req["ordinal"])
        (job / (step + ".in")).write_text(json.dumps(req))
        print("VL_STEP", req["action"], req["recipe"], flush=True)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "visionlab.loop_worker",
                step + ".in",
                step + ".json",
            ],
            cwd=job,
            check=True,
            timeout=max(1, int(r["deadline"] - time.time())),
        )
        raw = json.loads((job / (step + ".json")).read_text())
        print(
            "VL_SCORE",
            raw.get("fresh_base", raw["reference"])["correct"],
            {
                k: v
                for k, v in raw["score"].items()
                if k not in {"prediction_hash", "recovered", "regressed"}
            },
            raw.get("consistent"),
            flush=True,
        )
        return raw

    loop_transport.perform = execute
    spec = dict(
        id=uuid.uuid4().hex,
        revision=1,
        project=gce.PROJECT,
        vm="cloud-shell-check",
        zone=gce.ZONES[0],
        authorize_upload=True,
        gain=1,
        minutes=8,
        max_steps=8,
        patience=6,
    )
    response = c.post(path, json=spec)
    response.raise_for_status()
    url = path + "/" + response.json()["id"]
    run = c.get(url).json()
    run["validation_transport"] = "GCP subprocess, no IAP"
    (root / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=2))
    (root / "report.md").write_text(loop.brief(run))
    print(
        "VL_DECISION",
        run["status"],
        run["message"],
        len(run["steps"]),
        run["seed"],
        run["bundle"],
        flush=True,
    )
    if run["status"] not in {"hold", "candidate"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
