"""Host-controlled Digits task. Only the prediction kernel runs in WebAssembly."""

import hashlib
from importlib import metadata
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from .store import ROOT, digest

EXAMPLE = "validation/pixel.wat"
RUNNER = Path(__file__).with_name("wasm_guest.py")
MAX_SOURCE = 16384
VERSION = "51.0.0"


def runtime_id():
    try:
        version = metadata.version("wasmtime")
    except metadata.PackageNotFoundError:
        raise ValueError("缺少 Wasmtime，请更新项目依赖。") from None
    if version != VERSION:
        raise ValueError("Wasmtime 版本与已验证版本不一致。")
    return digest(
        [
            version,
            *[
                hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (Path(__file__), RUNNER, ROOT / "validation/restoration.py")
            ],
        ]
    )


def invoke(source, rows):
    if len(source) > MAX_SOURCE or len(rows) > 512:
        raise ValueError("沙箱输入过大")
    payload = json.dumps(
        dict(wat=source.decode("utf-8"), rows=rows), allow_nan=False
    ).encode()
    if len(payload) > 256000:
        raise ValueError("沙箱输入过大")
    with tempfile.TemporaryDirectory(prefix="vl-wasm-") as tmp:
        try:
            p = subprocess.run(
                [sys.executable, "-I", "-B", str(RUNNER)],
                cwd=tmp,
                env=dict(HOME=tmp, TMPDIR=tmp, PATH=os.defpath, LANG="C"),
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=True,
                close_fds=True,
            )
            data = json.loads(p.stdout)
        except (subprocess.SubprocessError, OSError, ValueError):
            raise ValueError(
                "WebAssembly 工作进程不可用或超时，未切换到 Python 适配器。"
            ) from None
    if data.get("error"):
        messages = dict(
            imports="沙箱禁止全部导入，包括文件、网络和系统接口。",
            abi="入口须仅导出 predict，六个 f64 参数、一个 f64 结果。",
            prediction="沙箱返回的预测超出有效灰度范围。",
            oversize="沙箱模块过大。",
        )
        raise ValueError(
            messages.get(data["error"], "WebAssembly 编译失败、资源超限或执行陷阱。")
        )
    values = data["values"]
    if len(values) != len(rows) or any(
        type(x) != float or not math.isfinite(x) or not 0 <= x <= 16 for x in values
    ):
        raise ValueError("沙箱回执无效")
    return values


def compile_design(spec, row, policy):
    from . import design, review
    from .grounding import SECRET
    from validation.restoration import CAPABILITIES

    source = (
        (ROOT / EXAMPLE).read_bytes() if spec.source is None else spec.source.encode()
    )
    if SECRET.search(source.decode()):
        raise ValueError("请先移除疑似凭据")
    fields = {k: v for k, v in CAPABILITIES.items() if k != "domains"}
    if spec.source is not None:
        fields["baseline"] = "自定义预测核按原始参数运行，须人工核对其实现与假设"
    space = design.Space(
        **fields,
        factors=[
            dict(parameter="prior", value=0.7, mechanism="训练均值可抑制局部噪声"),
            dict(
                parameter="vertical",
                value=0.5,
                mechanism="上下邻域可补偿横向插值偏差",
                responds_to="regression",
            ),
        ],
    )
    review.enforce(row, space=space, spec=spec, policy=policy)
    runtime = runtime_id()
    # Compile and check imports and signature only, never instantiate.
    invoke(source, [])
    return design.Design(
        space=space,
        example=spec.source is None,
        adapter_sha256=hashlib.sha256(source).hexdigest(),
        wasm_runtime=runtime,
        gain=spec.gain,
        trials=spec.trials,
        minutes=spec.minutes,
    )


def adapter(source, plan):
    from validation import restoration

    if (
        plan.wasm_runtime != runtime_id()
        or hashlib.sha256(source).hexdigest() != plan.adapter_sha256
    ):
        raise ValueError("沙箱模块或运行环境已变更")

    def evaluate(variant, split, emit):
        import numpy as np

        if plan.wasm_runtime != runtime_id():
            raise ValueError("沙箱运行环境已变化，停止后续评估")
        cfg = variant.config
        ids = restoration.partitions[split]
        rows = []
        for key in ids:
            x = restoration.images[key]
            rows.append(
                [
                    float((x[3, 2] + x[3, 4]) / 2),
                    float((x[2, 3] + x[4, 3]) / 2),
                    float(restoration.prior),
                    cfg["vertical"],
                    cfg["prior"],
                    cfg["offset"],
                ]
            )
        predictions = invoke(source, rows)
        truth = np.array([restoration.images[k][3, 3] for k in ids])
        errors = np.array(predictions) - truth
        from .acceptance import Measurement, Evidence

        return Measurement(
            metrics=dict(
                rmse=float(np.sqrt(np.mean(errors**2))),
                mae=float(np.mean(abs(errors))),
                bias=float(np.mean(errors)),
            ),
            evidence=Evidence(ids=ids, targets=truth.tolist(), estimates=predictions),
        )

    return {"setup": restoration.setup, "evaluate": evaluate}
