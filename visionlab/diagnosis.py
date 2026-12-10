"""Select a counterexample before inspecting pixel evidence."""
import csv
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean

DATA = Path(__file__).resolve().parents[1] / 'data/diagnosis'
SEEDS = (0, 1, 42)

def screen(folder=DATA):
    groups = defaultdict(dict)
    with (folder/'manifest.csv').open() as stream:
        ids = {r['id']: r for r in csv.DictReader(stream) if r['role']=='confirmation'}
    with (folder/'confirmation_images.csv').open() as stream:
        for row in csv.DictReader(stream):
            key, seed = row['id'], int(row['seed'])
            if key not in ids or seed in groups[key]: raise ValueError('unexpected or duplicate image')
            delta = float(row['selected']) - float(row['baseline'])
            if not math.isclose(delta,float(row['change']),abs_tol=1e-12): raise ValueError('score mismatch')
            groups[key][seed] = delta
    if set(groups)!=set(ids) or any(set(g)!=set(SEEDS) for g in groups.values()):
        raise ValueError('missing paired observations')
    misses = sorted((mean(g.values()),key) for key,g in groups.items() if max(g.values())<0)
    result=dict(images=len(groups), negatives=len(misses), positives=sum(min(v.values())>0 for v in groups.values()))
    if misses:
        _,key=misses[0]
        result.update(image=key,sha256=ids[key]['sha256'],scene=ids[key]['scene'],delta=groups[key])
    return result
