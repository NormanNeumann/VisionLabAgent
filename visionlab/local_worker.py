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
from .probes import Blocked


def _child():
    import resource
    from . import pipeline

    spec = json.loads(sys.stdin.readline())
    resource.setrlimit(resource.RLIMIT_CPU, (spec["seconds"], spec["seconds"] + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))
    path = Path(spec["path"])
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != spec["sha"]:
        raise ValueError("adapter changed after approval")
    from .design import Design

    plan = Design.model_validate(spec["design"]) if spec.get("design") else None
    if plan and plan.wasm_runtime:
        from . import wasm

        module = wasm.adapter(source, plan)
    else:
        if path.suffix != ".py":
            raise ValueError("Python 执行器仅接受已审阅的 .py 文件")
        module = {"__name__": "__visionlab_adapter__", "__file__": str(path)}
        sys.path.append(str(path.parent))
        exec(compile(source, str(path), "exec"), module)
    from pydantic import ValidationError

    try:
        contract, baseline, candidates, splits = module["setup"](
            spec["item"], spec["revision"]
        )
    except ValidationError as exc:
        # Invalid partitions fail before a contract or trace can be published.
        for issue in exc.errors(include_input=False):
            error = issue.get("ctx", {}).get("error")
            if isinstance(error, Blocked):
                Path(spec["log"]).with_suffix(".probe").write_text(
                    json.dumps(error.finding), encoding="utf-8"
                )
                break
        raise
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
    if plan:
        if contract.max_trials < plan.trials or baseline.config != plan.space.config:
            raise ValueError("基线或可用轮数与签发设计不一致")
        baseline, candidates = plan.variants()
    contract = pipeline.Contract.model_validate(
        {
            **contract.model_dump(),
            "design": plan,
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
    def checkpoint(stage, candidate=None):
        # Publish the complete request only after the trace prefix has been flushed.
        stream.flush()
        marker = Path(spec["log"]).with_suffix("." + stage)
        tmp = marker.with_suffix(".tmp")
        tmp.write_text(json.dumps(candidate.key if candidate else ""), encoding="utf-8")
        tmp.replace(marker)
        if sys.stdin.readline() != stage + "\n":
            raise RuntimeError("未获得阶段授权")

    def send(line):
        stream.write(line)
        if spec["gated"] and json.loads(line)["seq"] == 1:
            checkpoint("baseline")

    with open(spec["log"], "x", encoding="utf-8", buffering=1) as stream:
        pipeline.drive(
            contract,
            baseline,
            candidates,
            module["evaluate"],
            send,
            splits=splits,
            before_verify=(lambda v: checkpoint("verify", v)) if spec["gated"] else None,
        )


def run(spec, publish, *, checkpoint=None):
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

        stopped = False

        def stop_group():
            nonlocal stopped
            if stopped:
                return
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stopped = True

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
            pending = ["baseline", "verify"] if checkpoint else []
            request = dict(spec, log=str(log), gated=bool(checkpoint))
            proc.stdin.write(json.dumps(request).encode() + b"\n")
            proc.stdin.flush()
            while proc.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("本机轻量实验达到时限，已停止进程组")
                try:
                    proc.wait(timeout=min(0.1 if pending else 0.4, remaining))
                except subprocess.TimeoutExpired:
                    if pending and (marker := log.with_suffix("." + pending[0])).is_file():
                        flush()
                        stage = pending.pop(0)
                        checkpoint(stage, json.loads(marker.read_text()), deadline)
                        if expired.is_set() or time.monotonic() >= deadline:
                            raise TimeoutError("本机实验审批已超时")
                        proc.stdin.write((stage + "\n").encode())
                        proc.stdin.flush()
                    else:
                        flush()
        finally:
            alarm.cancel()
            # A deadline callback already in flight may have killed the group.
            alarm.join()
            stop_group()
            proc.wait()
            proc.stdin.close()
            flush()
        if expired.is_set():
            raise TimeoutError("本机轻量实验达到时限，已停止进程组")
        probe = log.with_suffix(".probe")
        if proc.returncode and not last and probe.is_file() and probe.stat().st_size < 4096:
            raise Blocked(**json.loads(probe.read_text(encoding="utf-8")))
        if proc.returncode or not last:
            raise ValueError(
                "实验中断，请检查脚本指纹、依赖、setup/evaluate 和运行日志"
            )
