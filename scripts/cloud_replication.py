"""Predeclared, fixed-recipe replication. Run only on Google Compute Engine."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from visionlab.loop_worker import require_cloud

SEEDS = (73001, 73002, 73003, 73004, 73005)
# No selection on the five replication sets. The development gate has closed.
RECIPE = "fallback"
BUNDLE = "6e8f78d6ac939bafe95102b43ae2c25e690bfae5691645b1eefb8ef716a1c189"


def one(seed):
    from visionlab.loop_worker import measure, prepare, verify

    result, rows, answers = measure("confirmation", RECIPE)
    result["consistent"] = verify(prepare("confirmation"), RECIPE) == answers
    result["codes"] = sorted(
        {hashlib.sha256(r["expected"].encode()).hexdigest() for r in rows}
    )
    result["seed"] = seed
    print(json.dumps(result))


def main():
    require_cloud()
    if len(sys.argv) > 1:
        seed = int(sys.argv[1])
        if seed not in SEEDS:
            raise ValueError("Unregistered seed")
        one(seed)
        return
    import os
    from visionlab.loop_transport import package

    env = dict(os.environ, PIP_NO_INDEX="1", CUDA_VISIBLE_DEVICES="", MPLBACKEND="Agg")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if package(root / "pinned", 336779651) != BUNDLE:
            raise ValueError("Worker changed since the first independent test")
        seen = set()
        if not os.environ.get("VL_ORIGINAL_CHECK"):
            raise ValueError(
                "Supply the original GCE acceptance folder to check code isolation"
            )
        from visionlab.loop_worker import dataset

        for part in ["confirmation", "development"]:
            rows, _ = dataset(
                Path(os.environ["VL_ORIGINAL_CHECK"]) / part / "zxing_dev.zip"
            )
            seen.update(
                hashlib.sha256(r["expected"].encode()).hexdigest() for r in rows
            )
        if len(seen) != 96:
            raise ValueError("Original holdout overlap")
        out = dict(recipe=RECIPE, original_worker=BUNDLE, seeds=SEEDS, checks=[])
        for seed in SEEDS:
            task = root / str(seed)
            version = package(task, seed)
            response = subprocess.run(
                [sys.executable, "-m", "scripts.cloud_replication", str(seed)],
                cwd=task,
                env=dict(env, PYTHONPATH=str(Path(__file__).resolve().parents[1])),
                check=True,
                stdout=subprocess.PIPE,
                text=True,
                timeout=120,
            )
            result = json.loads(response.stdout)
            if len(result["codes"]) != 48 or seen.intersection(result["codes"]):
                raise ValueError("Replication codes overlap")
            seen.update(result["codes"])
            result["bundle"] = version
            b, s = result["reference"], result["score"]
            result["passed"] = (
                result["consistent"]
                and s["correct"] > b["correct"]
                and not s["lost"]
                and not s["wrong"]
            )
            out["checks"].append(result)
            print(
                "VL_REPEAT",
                seed,
                b["correct"],
                s["correct"],
                s["wrong"],
                s["lost"],
                result["passed"],
                flush=True,
            )
        out["unique_codes_including_original"] = len(seen)
        with Path("vl03-replicates.json").open("x") as stream:
            json.dump(out, stream, indent=2)


if __name__ == "__main__":
    main()
