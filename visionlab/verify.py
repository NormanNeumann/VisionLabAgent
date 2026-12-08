"""Independent raw CSV check. Does not import the planner or its cached calculations."""

import csv, json
from decimal import Decimal
from pathlib import Path


def verify():
    with (Path(__file__).resolve().parents[1] / "data/evaluation.csv").open() as f:
        rows = [
            r
            for r in csv.DictReader(f)
            if (r["role"], r["arm"]) == ("confirmation", "multi")
        ]
    d = {(int(r["seed"]), r["config"]): r for r in rows}
    if len(rows) != 6 or len(d) != 6:
        raise ValueError("duplicate/missing")

    def read(s, c, k):
        row = d[s, c]
        if k == "miou":
            return (
                sum(
                    Decimal(row[key]) for key in ("building", "sky", "window", "stairs")
                )
                / 4
            )
        return Decimal(row[k])

    paired = {
        k: [float(read(s, "selected", k) - read(s, "baseline", k)) for s in (0, 1, 42)]
        for k in ("sky", "building", "miou")
    }
    return dict(paired=paired, delta={k: sum(v) / 3 for k, v in paired.items()})


if __name__ == "__main__":
    print(json.dumps(verify(), allow_nan=False))
