"""Atomic, version-bound dispatch of pure registered checks. No arbitrary code."""

from sqlalchemy import select
from .store import tasks, runs, digest, datasets
from .datasets import parse_csv, CLASSES
from .policy import skill
from .diagnosis import screen, explain
from .metrics import compare, factorial, pair
import subprocess, sys, json
from .store import ROOT


def fixture(action):
    # Independent tiny labeled masks; one erroneous remapping swaps sky and building.
    truth = [0, 0, 1, 1, 0, 1, 0, 1]
    prediction = [0, 0, 1, 1, 0, 1, 0, 1]
    mapping = [0, 1] if action == "repair" else [1, 0]
    matrix = [[0, 0], [0, 0]]
    for y, p in zip(truth, prediction):
        matrix[y][mapping[p]] += 1
    return dict(
        confusion=matrix,
        accuracy=sum(matrix[i][i] for i in range(2)) / len(truth),
        mapping=mapping,
        source="synthetic",
    )


class StaleTask(RuntimeError):
    """The visible version or checkpoint no longer matches the stored task."""


def execute(
    engine, task, version, action, role="research", plan=None, expected_completed=None
):
    """All operations are bounded local reads. Crash rolls back claim and result together."""
    with engine.begin() as db:
        if db.dialect.name == "sqlite":
            db.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            db.execute(select(tasks.c.id).where(tasks.c.id == task).with_for_update())
        s = skill(db, task, role)
        if expected_completed is not None and version != s["version"]:
            raise StaleTask("任务版本已更新，请重新打开任务")
        if version != s["version"] or action not in s["allowed"]:
            raise PermissionError("stale version or forbidden tool")
        key = digest([task, version, s["spec_hash"], action, "tools-v1"])
        old = db.execute(select(runs.c.payload).where(runs.c.id == key)).scalar()
        if old is not None:
            return old
        prior = (
            db.execute(
                select(runs.c.payload).where(
                    runs.c.task == task, runs.c.version == version
                )
            )
            .scalars()
            .all()
        )
        if expected_completed is not None and expected_completed != len(prior):
            raise StaleTask("任务进度已更新，请重新打开任务")
        done = {x["action"]: x for x in prior}
        required = {
            "pixels": "screen",
            "verify": "compare",
            "repair": "inspect",
            "reverse": "repair",
        }.get(action)
        if required and required not in done:
            raise ValueError("missing prerequisite")
        result = db.execute(
            tasks.update()
            .where(
                tasks.c.id == task, tasks.c.version == version, tasks.c.remaining > 0
            )
            .values(remaining=tasks.c.remaining - 1)
        )
        if result.rowcount != 1:
            raise RuntimeError("budget exhausted")
        imported = s["limits"]["mode"] == "paired"
        source = None
        if imported:
            source = db.execute(
                select(datasets.c.payload).where(
                    datasets.c.id == digest([task, version])
                )
            ).scalar_one()["csv"]
        if imported and action == "compare":
            rows, seeds, checksum = parse_csv(source)
            if checksum != s["limits"]["source_sha256"]:
                raise ValueError("导入数据与已确认版本不一致")
            out = dict(
                metrics=pair(rows, seeds, "candidate", (*CLASSES, "miou")),
                seeds=seeds,
                evidence=checksum,
                split="user CSV",
            )
        elif action == "screen":
            out = screen()
        elif action == "pixels":
            out = explain(done["screen"]["result"])
        elif action == "compare":
            out = compare(db)
        elif action == "factorial":
            out = factorial(db)
        elif action == "verify":
            # A separate process reads source rows, bypassing the imported evaluation and cache.
            raw = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(ROOT / "visionlab/verify.py"),
                    *(["--stdin"] if imported else []),
                ],
                input=source,
                timeout=15,
                check=True,
                encoding="utf-8",
                capture_output=True,
            )
            out = json.loads(raw.stdout)
            base = done["compare"]["result"]["metrics"]
            out["consistent"] = (
                not imported or out["evidence"] == s["limits"]["source_sha256"]
            ) and all(
                abs(out["delta"][k] - base[k]["delta"]) < 1e-10
                and all(
                    abs(x - y) < 1e-10
                    for x, y in zip(out["paired"][k], base[k]["by_seed"], strict=True)
                )
                for k in (
                    (*CLASSES, "miou") if imported else ("building", "miou", "sky")
                )
            )
        else:
            out = fixture(action)
        payload = dict(
            id=key,
            action=action,
            result=out,
            spec_hash=s["spec_hash"],
            ordinal=len(done) + 1,
            plan=plan,
        )
        db.execute(
            runs.insert().values(
                id=key, task=task, status="done", version=version, payload=payload
            )
        )
        return payload
