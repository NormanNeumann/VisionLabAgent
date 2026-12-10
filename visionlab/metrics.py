from statistics import mean
from .store import history, digest, METRICS

SEEDS = (0, 1, 42)
CELLS = ((4, 4), (8, 4), (4, 8), (8, 8))


def pair(rows, seeds=SEEDS, candidate="selected", metrics=METRICS):
    keys = [(r["seed"], r["config"]) for r in rows]
    if len(set(keys)) != len(keys) or set(keys) != {
        (s, c) for s in seeds for c in ("baseline", candidate)
    }:
        raise ValueError("Missing or duplicate paired seed")
    lookup = dict(zip(keys, rows))
    out = {}
    for k in metrics:
        a, b = [[lookup[s, c][k] for s in seeds] for c in ("baseline", candidate)]
        delta = [y - x for x, y in zip(a, b)]
        out[k] = dict(
            baseline=mean(a), candidate=mean(b), delta=mean(delta), by_seed=delta
        )
    return out


def compare(db):
    rows = [
        r
        for r in history(db, "evaluation")
        if r["role"] == "confirmation" and r["arm"] == "multi"
    ]
    return dict(
        metrics=pair(rows),
        seeds=list(SEEDS),
        evidence=digest(rows),
        split="historical confirmation",
    )


def factorial(db):
    rows = [
        r for r in history(db, "selection") if (r["appearance"], r["region"]) in CELLS
    ]
    lookup = {(r["seed"], r["appearance"], r["region"]): r for r in rows}
    if len(lookup) != len(rows) or set(lookup) != {
        (s, *c) for s in SEEDS for c in CELLS
    }:
        raise ValueError("incomplete factorial")
    result = {}
    for k in METRICS:
        cols = [[lookup[s, *c][k] for s in SEEDS] for c in CELLS]
        effects = [ab - a - b + base for base, a, b, ab in zip(*cols)]
        result[k] = dict(
            means=list(map(mean, cols)),
            interaction=mean(effects),
            by_seed=effects,
            sign_change=min(effects) < 0 < max(effects),
        )
    return dict(
        metrics=result, evidence=digest(rows), seeds=list(SEEDS), split="selection"
    )
