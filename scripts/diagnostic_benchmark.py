"""Compare check ordering on controlled binary segmentation observations.

Both policies see the same anomaly summary and can request the same checks.
Truth is retained only by the scoring loop. All costs are action counts.
"""

import json
from fractions import Fraction


def metrics(ids, labels):
    if len(ids) != len(labels) or not ids:
        raise ValueError("invalid pair")
    return Fraction(sum(p == y for p, y in zip(ids, labels)), len(ids))


def generate():
    # Each stratum has a fixed error rate. A change in mixture can change accuracy.
    strata = ["easy"] * 3 + ["hard"]
    truth = [(0, 1, 0, 1)] * 4
    base = [(0, 1, 0, 1)] * 3 + [(0, 1, 1, 0)]
    for label in ("mapping", "composition", "normal", "insufficient"):
        if label == "composition":
            idx = [0, 3, 3, 3]
        else:
            idx = list(range(4))
        pred = [base[i] for i in idx]
        if label == "mapping":
            pred = [tuple(1 - p for p in row) for row in pred]
        if label == "normal":
            # One borderline pixel changes among the 16 evaluated.
            pred[-1] = (1, 1, 1, 0)
        yield label, dict(
            baseline=base,
            truth=truth,
            baseline_strata=strata,
            predictions=pred,
            strata=[strata[i] for i in idx],
            labels=None if label == "insufficient" else [truth[i] for i in idx],
        )


def diagnose(data, adaptive):
    from statistics import mean
    from collections import Counter

    history = []
    if data["labels"] is None:
        return "insufficient", history
    old = [metrics(p, t) for p, t in zip(data["baseline"], data["truth"])]
    new = [metrics(p, t) for p, t in zip(data["predictions"], data["labels"])]
    delta = mean(new) - mean(old)
    if abs(delta) <= Fraction(1, 16):
        return "normal", history
    shifted = Counter(data["strata"]) != Counter(data["baseline_strata"])
    checks = (
        ["composition", "mapping"]
        if adaptive and shifted
        else ["mapping", "composition"]
    )
    for check in checks:
        history.append(check)
        if check == "composition" and shifted:
            # Reweight the current stratum scores to the original proportions.
            conditional = {
                s: mean(x for x, k in zip(new, data["strata"]) if k == s)
                for s in set(data["strata"])
            }
            if set(conditional) == set(data["baseline_strata"]) and mean(
                conditional[k] for k in data["baseline_strata"]
            ) == mean(old):
                return check, history
        if check == "mapping":
            corrected = [tuple(1 - p for p in row) for row in data["predictions"]]
            if (
                corrected == data["baseline"]
                and data["strata"] == data["baseline_strata"]
            ):
                return check, history
    return "unresolved", history


def main():
    for truth, data in generate():
        for adaptive in (False, True):
            result, checks = diagnose(data, adaptive)
            print(
                json.dumps(
                    dict(
                        truth=truth,
                        policy="adaptive" if adaptive else "fixed",
                        observed=result,
                        checks=checks,
                    )
                )
            )
            if result != truth:
                raise ValueError("incorrect outcome")


if __name__ == "__main__":
    main()
