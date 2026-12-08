"""Offline acceptance probes. No paid calls, user study or cross-model performance claims."""

from time import perf_counter
import json
from visionlab.store import connect, import_history
from visionlab.policy import confirm, Spec
from visionlab.agent import run


def main():
    engine = connect("sqlite://")
    import_history(engine)
    cases = [
        ("guard", "replay", 2, "mean", 3, "hold"),
        ("mean", "replay", 10, "mean", 2, "candidate"),
        ("each", "replay", 10, "each", 3, "hold"),
        ("budget", "replay", 2, "mean", 1, "paused"),
        ("reverse", "fixture", 2, "mean", 3, "confirmed"),
    ]
    rows = []
    for name, mode, drop, judge, budget, expected in cases:
        t = perf_counter()
        confirm(
            engine,
            name,
            Spec(
                request=name,
                mode=mode,
                max_drop_pp=drop,
                criterion=judge,
                max_actions=budget,
            ),
        )
        view = run(engine, name)
        rows.append(
            dict(
                case=name,
                state=view["state"],
                passed=view["state"] == expected,
                actions=len(view["timeline"]),
                elapsed_ms=round((perf_counter() - t) * 1000, 2),
            )
        )
    print(json.dumps(rows, indent=2))
    if not all(row["passed"] for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
