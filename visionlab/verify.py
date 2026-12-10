"""Independently recompute paired metrics with Decimal from the frozen source."""

import csv
import hashlib
import json
import sys
from decimal import Decimal
from io import StringIO
from pathlib import Path


def verify(source=None):
    if source is None:
        with (
            Path(__file__).resolve().parents[1] / "data/evaluation.csv"
        ).open() as file:
            rows = [
                r
                for r in csv.DictReader(file)
                if (r["role"], r["arm"]) == ("confirmation", "multi")
            ]
        candidate, seeds = "selected", [0, 1, 42]
    else:
        rows = list(csv.DictReader(StringIO(source.removeprefix("\ufeff"), newline="")))
        candidate = "candidate"
        seeds = sorted({int(row["seed"]) for row in rows})
    lookup = {(int(row["seed"]), row["config"].strip()): row for row in rows}
    expected = {(seed, config) for seed in seeds for config in ("baseline", candidate)}
    if not seeds or len(lookup) != len(rows) or set(lookup) != expected:
        raise ValueError("duplicate/missing pairs")

    def read(seed, config, key):
        row = lookup[seed, config]
        if key == "miou":
            return (
                sum(Decimal(row[k]) for k in ("building", "sky", "window", "stairs"))
                / 4
            )
        return Decimal(row[key])

    keys = (
        ("sky", "building", "miou")
        if source is None
        else ("building", "sky", "window", "stairs", "miou")
    )
    paired = {
        key: [
            read(seed, candidate, key) - read(seed, "baseline", key) for seed in seeds
        ]
        for key in keys
    }
    result = dict(
        paired={k: list(map(float, v)) for k, v in paired.items()},
        delta={k: float(sum(v) / len(v)) for k, v in paired.items()},
    )
    if source is not None:
        result["evidence"] = hashlib.sha256(source.encode("utf-8")).hexdigest()
    return result


if __name__ == "__main__":
    source = sys.stdin.buffer.read().decode("utf-8") if "--stdin" in sys.argv else None
    print(json.dumps(verify(source), allow_nan=False))
