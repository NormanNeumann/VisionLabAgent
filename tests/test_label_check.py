"""External labels bind to one complete, non-simulated trace."""

import pytest
from test_charter import PATH, STUDIO, start, variant
from test_v05_redesign import make_client
from visionlab import pipeline
from visionlab.acceptance import Manifest, Partition, Evidence, Measurement


def sample(c, *, simulated=False, complete=True):
    manifest = Manifest(
        train=Partition(ids=["t"]),
        dev=Partition(ids=["d"]),
        held=Partition(ids=["a", "b", "c"]),
    )
    contract = pipeline.Contract(
        project="cvstudy",
        revision=1,
        metric="accuracy",
        direction="max",
        tolerance=0.0,
        manifest=manifest,
        simulated=simulated,
    )

    def evaluate(v, split, emit):
        dev = split == "dev"
        original = v.key == "base"
        labels = [0] if dev else [0, 0, 1]
        predictions = ([1] if dev else [0, 0, 0]) if original else labels
        return Measurement(
            metrics=dict(accuracy=(0.0 if dev else 2 / 3) if original else 1.0),
            evidence=Evidence(
                ids=getattr(manifest, split).ids, labels=labels, predictions=predictions
            ),
        )

    lines = []
    pipeline.drive(
        contract,
        variant("base"),
        [variant("better")],
        evaluate,
        lines.append,
        splits=("dev", "held"),
    )
    data = dict(revision=1, text="".join(lines if complete else lines[:-1]))
    r = c.post(STUDIO + "/trace", json=data)
    assert r.is_success, r.text
    return STUDIO + "/trace/" + r.json()["id"], dict(
        revision=1, seq=r.json()["seq"], text="id,label\na,0\nb,0\nc,1\n"
    )


def test_external_labels_provenance_and_replay(tmp_path):
    c = start(tmp_path)
    path, payload = sample(c)
    url = path + "/labels"
    assert c.post(url, json=dict(payload, seq=1)).status_code == 409
    assert c.post(url, json=dict(payload, revision=2)).status_code == 409
    for invalid in [
        "a,0\nb,0\n",
        "a,0\nb,0\nc,0\n",
        "a,0\nb,0\nc,1\na,0\n",
        "a,0\nb,0\nc,1\nd,0\n",
        "a,0\nb,0\nc,1.2\n",
    ]:
        assert (
            c.post(url, json=dict(payload, text="id,label\n" + invalid)).status_code
            == 422
        )
    assert "label_check" not in c.get(path + "?revision=1").json()
    proof = c.post(url, json=payload).json()
    baseline, candidate = proof["scores"]
    assert baseline["accuracy"] == 2 / 3 and baseline["macro_recall"] == 0.5
    assert candidate["accuracy"] == candidate["macro_recall"] == 1
    assert proof["classes"] == 2 and proof["samples"] == 3
    c, _ = make_client(tmp_path)
    assert (
        c.post(url, json=dict(payload, text="id,label\nc,1\nb,0\na,0")).json() == proof
    )
    assert len([e for e in c.get(PATH).json()["audit"] if e["action"] == "labels"]) == 1
    trace = c.get(path + "?revision=1").json()
    assert trace["origin"] == "用户导入" and trace["label_check"] == proof
    assert (
        trace["rounds"][-1]["evidence"]["predictions_sha256"]
        == candidate["predictions_sha256"]
    )
    assert trace["rounds"][-1]["evidence"]["labels_sha256"] == proof["labels_sha256"]
    assert len(c.get(STUDIO + "?revision=1").json()["trace"]) == 1


@pytest.mark.parametrize("kwargs", [dict(simulated=True), dict(complete=False)])
def test_no_verification_of_simulation_or_prefix(tmp_path, kwargs):
    c = start(tmp_path)
    path, payload = sample(c, **kwargs)
    assert c.post(path + "/labels", json=payload).status_code == 422
