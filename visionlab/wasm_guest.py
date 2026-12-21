"""Isolated entrypoint for Wasmtime. No application imports, WASI, or host functions."""

import json
import math
import resource
import sys


def execute(request):
    import wasmtime as w

    config = w.Config()
    config.consume_fuel = True
    config.parallel_compilation = False
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_multi_memory = False
    config.memory_reservation = 65536
    config.memory_reservation_for_growth = 0
    config.max_wasm_stack = 128 * 1024
    engine = w.Engine(config)
    code = w.wat2wasm(request["wat"])
    if len(code) > 65536:
        raise ValueError("oversize")
    module = w.Module(engine, code)
    if module.imports:
        raise ValueError("imports")
    exports = module.exports
    if len(exports) != 1 or exports[0].name != "predict":
        raise ValueError("abi")
    fn = exports[0].type
    if (
        not isinstance(fn, w.FuncType)
        or list(map(str, fn.params)) != ["f64"] * 6
        or list(map(str, fn.results)) != ["f64"]
    ):
        raise ValueError("abi")

    def call(row):
        # Store and instance state cannot cross samples, variants or partitions.
        with w.Store(engine) as store:
            store.set_limits(
                memory_size=65536, memories=1, instances=1, tables=0, table_elements=0
            )
            store.set_fuel(20000)
            instance = w.Instance(store, module, [])
            value = instance.exports(store)["predict"](store, *row)
            if not math.isfinite(value) or not 0 <= value <= 16:
                raise ValueError("prediction")
            return value

    return [call(row) for row in request["rows"]]


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    try:
        request = json.loads(sys.stdin.buffer.read(256001))
        values = execute(request)
        result = {"values": values}
    except Exception as exc:
        code = str(exc)
        result = {
            "error": code
            if code in ("abi", "imports", "oversize", "prediction")
            else "trap"
        }
    print(json.dumps(result, allow_nan=False))
