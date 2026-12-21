"""B-16/23/26/28/36. Actual Wasmtime, synthetic probes and an offline CPU task."""

import pytest
from test_charter import start, RUN, REQUEST
from test_design import DRAFT, SPEC, approve
from test_holdout import wait
from test_p0 import STUDIO
from visionlab import wasm, pipeline

REQ = dict(
    metric="rmse",
    direction="min",
    unit="灰度级",
    gain=0.2,
    trials=2,
    minutes=2,
    isolation="sandbox",
)
WAT = (wasm.ROOT / wasm.EXAMPLE).read_bytes()
INPUT = [4.0, 6.0, 0.0, 0.5, 0.0, 0.0]
SIGN = '(func (export "predict") (param f64 f64 f64 f64 f64 f64) (result f64) '


def module(body, prefix=""):
    return ("(module " + prefix + SIGN + body + "))").encode()


@pytest.mark.parametrize(
    "interface", ["path_open", "sock_connect", "environ_get", "proc_exit"]
)
def test_no_host_imports(interface):
    raw = module(
        "f64.const 0", f'(import "wasi_snapshot_preview1" "{interface}" (func))'
    )
    with pytest.raises(ValueError, match="禁止全部导入"):
        wasm.invoke(raw, [])


@pytest.mark.parametrize(
    "bad",
    [
        module("f64.const nan"),
        module("f64.const 17"),
        module("unreachable"),
        module("(loop $forever br $forever) f64.const 1"),
        module("f64.const 0", "(memory 2)"),
        b'(module (func (export "predict") (result i32) i32.const 0))',
        b'(module (memory (export "memory") 1))',
    ],
)
def test_limits_fail_closed(bad):
    with pytest.raises(ValueError):
        wasm.invoke(bad, [INPUT])


def test_no_state_between_samples_or_partitions():
    raw = module(
        "global.get $n f64.const 1 f64.add global.set $n global.get $n",
        "(global $n (mut f64) (f64.const 0))",
    )
    assert wasm.invoke(raw, [INPUT, INPUT]) == [1.0, 1.0]
    assert wasm.invoke(raw, [INPUT]) == [1.0]
    trap = module("f64.const 0", "(func $start unreachable) (start $start)")
    assert wasm.invoke(trap, []) == []  # Preview cannot run a start function.
    with pytest.raises(ValueError):
        wasm.invoke(trap, [INPUT])


def test_no_fallback_or_changed_source(tmp_path, monkeypatch):
    c = start(tmp_path, requirements=REQ)
    assert c.post(DRAFT, json=dict(SPEC, gain=0.2)).status_code == 422
    assert c.post(RUN, json=REQUEST).status_code == 409
    approve(c, backend="wasm", gain=0.2, source=WAT.decode())
    request = dict(REQUEST, revision=2, max_trials=2)
    assert c.post(RUN, json=request).status_code == 422
    file = tmp_path / "edited.wat"
    file.write_bytes(WAT + b"\n")
    assert c.post(RUN, json=dict(request, adapter=str(file))).status_code == 409
    monkeypatch.setattr(wasm, "runtime_id", lambda: "0" * 64)
    assert c.post(RUN, json=dict(request, adapter=wasm.EXAMPLE)).status_code == 409


def test_guest_receives_no_ids_or_targets(monkeypatch):
    from visionlab import design

    spec = design.Draft(**dict(SPEC, backend="wasm", gain=0.2))
    plan = design.compile_design(
        spec,
        dict(requirements=REQ),
        dict(local_mac_max_trials=2, local_mac_max_minutes=2),
    )
    runner = wasm.adapter(WAT, plan)
    c, b, _, _ = runner["setup"]("sample", 1)
    received = []

    def inspect(source, rows):
        assert source == WAT and len(rows) == len(c.manifest.dev.ids)
        assert all(len(r) == 6 and all(type(x) == float for x in r) for r in rows)
        received.extend(rows)
        return [0.0] * len(rows)

    monkeypatch.setattr(wasm, "invoke", inspect)
    actual = runner["evaluate"](b, "dev", None)
    assert received and actual.metrics["rmse"] > 0
    assert actual.evidence.ids == c.manifest.dev.ids
    assert not set(actual.evidence.ids).intersection(c.manifest.held.ids)


def test_custom_wat_runs_with_signed_source(tmp_path):
    c = start(tmp_path, requirements=REQ)
    path = tmp_path / "custom.wat"
    path.write_bytes(module("f64.const 4"))
    signed = approve(c, backend="wasm", gain=0.2, source=path.read_text())
    assert "自定义预测核" in signed["design"]["space"]["baseline"]
    launch = dict(REQUEST, revision=2, adapter=str(path), max_trials=2)
    assert c.post(RUN, json=launch).status_code == 202
    job = wait(c, 2)
    assert job["status"] == "completed" and job["backend"] == "wasmtime"
    trace = c.get(STUDIO + "/trace/" + job["trace_id"] + "?revision=2").json()
    assert [r["phase"] for r in trace["rounds"]] == ["baseline", "trial", "trial"]
    assert len({r["metrics"]["rmse"] for r in trace["rounds"]}) == 1


def test_worker_envelope_and_timeout(monkeypatch):
    import subprocess

    monkeypatch.setenv("VL_DATABASE_URL", "never-forward")

    def timeout(cmd, **options):
        assert "-I" in cmd
        assert "VL_DATABASE_URL" not in options["env"]
        assert options["timeout"] == 10 and options["close_fds"]
        raise subprocess.TimeoutExpired(cmd, 10)

    monkeypatch.setattr(wasm.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="未切换"):
        wasm.invoke(WAT, [INPUT])


def test_runtime_required_and_limits(tmp_path, monkeypatch):
    c = start(tmp_path, requirements=REQ)
    spec = dict(SPEC, backend="wasm", gain=0.2)
    for extra in (
        dict(trials=3),
        dict(source=" " * 16385),
        dict(source="not a module"),
    ):
        assert c.post(DRAFT, json={**spec, **extra}).status_code == 422
    monkeypatch.setattr(wasm.metadata, "version", lambda name: "unknown")
    assert c.post(DRAFT, json=spec).status_code == 422


def test_approved_wasm_runs_and_freezes(tmp_path):
    c = start(tmp_path, requirements=REQ, question="重建中心像素")
    signed = approve(c, backend="wasm", gain=0.2)
    assert signed["design"]["wasm_runtime"] == wasm.runtime_id()
    launch = dict(REQUEST, revision=2, adapter=wasm.EXAMPLE, max_trials=2)
    assert c.post(RUN, json=launch).status_code == 202
    job = wait(c, 2, pending=True)
    assert job["backend"] == "wasmtime" and job["review"]["candidate"] == "h2"
    path = STUDIO + "/trace/" + job["trace_id"] + "?revision=2"
    assert [x["phase"] for x in c.get(path).json()["rounds"]] == [
        "baseline",
        "trial",
        "trial",
    ]
    vote = dict(
        action="approve",
        revision=2,
        reason="frozen",
        fingerprint=job["review"]["fingerprint"],
    )
    assert c.post(RUN + "/" + job["id"] + "/decision", json=vote).is_success
    done = wait(c, 2)
    assert done["status"] == "completed", done
    trace = c.get(path).json()
    assert trace["stop_reason"] == "confirmed"
    assert all(r["evidence"]["regression_recomputed"] for r in trace["rounds"])
    assert "WebAssembly" in pipeline.report(trace)
    assert c.post(RUN, json=launch).json()["id"] == job["id"]
    assert [r["metrics"]["rmse"] for r in trace["rounds"]] == pytest.approx(
        [5.17837, 5.48467, 4.73702, 5.24828, 4.69800], abs=1e-5
    )
