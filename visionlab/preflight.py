"""Static hints and an explicit development-only probe for reviewed adapters."""

import ast
from importlib.machinery import PathFinder
import re
import sys
from . import pipeline
from .acceptance import Measurement, validate_result


def draft(study, context):
    # Render untrusted names only as quoted literals. Never paste source lines.
    hints = []
    for fragment in context["excerpts"]:
        if not fragment["name"].endswith(".py"):
            continue
        for symbol in re.findall(
            r"(?m)^\s*(?:async\s+)?(?:def|class)\s+([a-zA-Z_]\w*)", fragment["text"]
        ):
            hints.append(
                (
                    fragment["id"],
                    fragment["name"],
                    fragment["start"],
                    fragment["end"],
                    symbol,
                )
            )
    rules = [r for r in study["rules"] if r["direction"] != "observe"]
    metric = rules[0]["name"] if rules else "REVIEW_METRIC"
    direction = "min" if rules and rules[0]["direction"] in ("low", "cap") else "max"
    return f'''"""Draft only. Review the first metric, units, split IDs and implementation before use."""
from visionlab.pipeline import Contract, Variant
from visionlab.acceptance import compile_rules

PACKET = {context["id"]!r}
SYMBOLS = {hints[:24]!r}
RULES = {rules!r}


def setup(project, revision):
    if (project, revision) != ({study["id"]!r}, {study["revision"]}):
        raise ValueError("review the current study version")
    c = Contract(project=project, revision=revision, metric={metric!r},
                 direction={direction!r}, tolerance=0, max_trials=1)
    c = Contract.model_validate(dict(c.model_dump(), checks=compile_rules(RULES,c)))
    base = Variant(key="baseline", change="original configuration", hypothesis="reproduce the reference")
    trial = Variant(key="trial", change="one controlled change", hypothesis="improve the primary metric",
                    reject_if="no improvement or a failed guardrail")
    return c, base, [trial], ("development", "sealed")


def smoke_test(variant, split, limit):
    # Use at most limit development samples. Never access the sealed split here.
    raise NotImplementedError("implement a development-only smoke test")


def evaluate(variant, split, emit):
    raise NotImplementedError("implement the reviewed experiment")
'''


def inspect_source(source, directory=None):
    tree = ast.parse(source)
    functions = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef)}
    issues = []
    signatures = {"setup": 2, "evaluate": 3}
    if "smoke_test" in functions:
        signatures["smoke_test"] = 3
    for name, n in signatures.items():
        fn = functions.get(name)
        if (
            not fn
            or len(fn.args.args) + len(fn.args.posonlyargs) != n
            or any(v is None for v in fn.args.kw_defaults)
        ):
            issues.append(name + " 参数不符合协议")
    for name in ("evaluate", "smoke_test"):
        if name in functions and any(
            isinstance(node, ast.Raise)
            and isinstance(node.exc, ast.Call)
            and isinstance(node.exc.func, ast.Name)
            and node.exc.func.id == "NotImplementedError"
            for node in ast.walk(functions[name])
        ):
            issues.append(name + " 尚未实现")
    imports = {
        a.name.split(".")[0]
        for f in ast.walk(tree)
        if isinstance(f, ast.Import)
        for a in f.names
    }
    imports.update(
        f.module.split(".")[0]
        for f in ast.walk(tree)
        if isinstance(f, ast.ImportFrom) and f.module and not f.level
    )
    # Search only top-level module specs. Importing a package to inspect a
    # submodule would run its __init__.py before the user reviews the code.
    paths = [*sys.path, *([str(directory)] if directory is not None else [])]
    unresolved = sorted(
        name
        for name in imports
        if name not in sys.builtin_module_names
        and PathFinder.find_spec(name, paths) is None
    )
    return dict(
        issues=issues,
        imports=sorted(imports),
        unresolved=unresolved,
        supports_smoke="smoke_test" in functions,
    )


def smoke(module, c, baseline, candidates, splits):
    if not candidates or len(splits) != 2 or not all(splits) or splits[0] == splits[1]:
        raise ValueError("需预登记对照、候选与分区")
    if not isinstance(baseline, pipeline.Variant) or any(
        not isinstance(x, pipeline.Variant) for x in candidates
    ):
        raise ValueError("候选结构不符合协议")
    if len({x.key for x in [baseline, *candidates]}) != len(candidates) + 1:
        raise ValueError("重复配置")
    reference = None
    for variant in (baseline, candidates[0]):
        result = module["smoke_test"](variant.model_copy(deep=True), splits[0], 16)
        result = (
            result
            if isinstance(result, Measurement)
            else Measurement.model_validate(result)
        )
        ids = result.evidence.ids
        if (
            not 1 <= len(ids) <= 16
            or len(set(ids)) != len(ids)
            or (c.manifest and not set(ids).issubset(c.manifest.dev.ids))
        ):
            raise ValueError("试跑须返回开发样本 ID，最多 16 个")
        pipeline.value(result.metrics, c)
        event = pipeline.Event(
            run="0" * 32,
            seq=1 if reference is None else 2,
            at=0.0,
            kind="result",
            phase="baseline" if reference is None else "trial",
            metrics=result.metrics,
            evidence=result.evidence,
        )
        # Membership in dev was checked above. Full-run validation otherwise
        # expects the whole partition, so omit just that size constraint here.
        validate_result(c.model_copy(update={"manifest": None}), event, reference)
        if reference is None:
            reference = event
        else:
            pipeline.compare(
                reference.metrics, event.metrics, c, reference.evidence, event.evidence
            )
    return dict(
        status="smoke_only",
        samples=len(reference.evidence.ids),
        adapter=c.adapter_sha256,
        environment=c.environment_sha256,
        metric=c.metric,
        simulated=c.simulated,
    )
