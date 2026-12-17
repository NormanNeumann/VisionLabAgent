"""One reviewed adapter per process. This is not a sandbox for hostile code."""

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

from .store import ROOT


def _child():
    import resource
    from . import pipeline

    spec = json.load(sys.stdin)
    resource.setrlimit(resource.RLIMIT_CPU, (spec["seconds"], spec["seconds"] + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))
    path = Path(spec["path"])
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != spec["sha"]:
        raise ValueError("adapter changed after approval")
    module = {"__name__": "__visionlab_adapter__", "__file__": str(path)}
    sys.path.append(str(path.parent))
    exec(compile(source, str(path), "exec"), module)
    contract, baseline, candidates, splits = module["setup"](
        spec["item"], spec["revision"]
    )
    if (contract.project, contract.revision) != (spec["item"], spec["revision"]):
        raise ValueError("project or revision mismatch")
    from .acceptance import compile_rules
    from .store import digest
    import platform
    from importlib.metadata import distributions

    packages = sorted(
        (pkg.metadata.get("Name", ""), pkg.version or "") for pkg in distributions()
    )
    environment = digest(
        [
            sys.version,
            platform.system(),
            platform.machine(),
            platform.release(),
            packages,
        ]
    )
    contract = pipeline.Contract.model_validate(
        {
            **contract.model_dump(),
            "environment_sha256": environment,
            "checks": compile_rules(spec.get("rules", []), contract),
            "human_override": contract.human_override
            or spec.get("human_override", False),
            "adapter_sha256": spec["sha"],
            "max_trials": min(contract.max_trials, spec["trials"]),
            "plan_hash": "" if contract.simulated else spec.get("plan_hash", ""),
        }
    )
    if spec.get("smoke"):
        from .preflight import smoke

        summary = smoke(module, contract, baseline, candidates, splits)
        with open(spec["log"], "x", encoding="utf-8") as stream:
            stream.write(json.dumps(summary) + "\n")
        return
    with open(spec["log"], "x", encoding="utf-8", buffering=1) as stream:
        pipeline.drive(
            contract,
            baseline,
            candidates,
            module["evaluate"],
            stream.write,
            splits=splits,
        )


def run(spec, publish):
    """Watch wall time including import/setup. Capture only complete protocol lines."""
    with tempfile.TemporaryDirectory(prefix="vl-worker-") as folder:
        log = Path(folder) / "trace.jsonl"
        env = dict(
            HOME=folder,
            TMPDIR=folder,
            PATH=os.defpath,
            LANG="en_US.UTF-8",
            CUDA_VISIBLE_DEVICES="",
            OMP_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            VECLIB_MAXIMUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
        )
        bootstrap = "import sys; sys.path.insert(0,sys.argv[1]); from visionlab.local_worker import _child; _child()"
        deadline = time.monotonic() + spec["seconds"]
        proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", bootstrap, str(ROOT)],
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        last = 0
        expired = threading.Event()

        def stop_group():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        def timeout():
            if proc.poll() is None:
                expired.set()
                stop_group()

        # The logger can itself be waiting for SQLite. Keep the deadline independent.
        alarm = threading.Timer(max(0, deadline - time.monotonic()), timeout)
        alarm.daemon = True
        alarm.start()

        def flush():
            nonlocal last
            if not log.exists() or log.stat().st_size == last:
                return
            with log.open("rb") as f:
                raw = f.read(4_000_001)
            if len(raw) > 4_000_000:
                raise ValueError("运行日志超过 4 MB")
            end = raw.rfind(b"\n") + 1
            if end > last:
                publish(raw[:end].decode("utf-8"))
                last = end

        try:
            with proc.stdin:
                proc.stdin.write(json.dumps(dict(spec, log=str(log))).encode())
            while proc.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("本机轻量实验达到时限，已停止进程组")
                try:
                    proc.wait(timeout=min(0.4, remaining))
                except subprocess.TimeoutExpired:
                    flush()
        finally:
            alarm.cancel()
            stop_group()
            proc.wait()
            flush()
        if expired.is_set():
            raise TimeoutError("本机轻量实验达到时限，已停止进程组")
        if proc.returncode or not last:
            raise ValueError(
                "实验中断，请检查脚本指纹、依赖、setup/evaluate 和运行日志"
            )
