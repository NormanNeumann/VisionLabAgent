import pytest

from visionlab.acceptance import Evidence, Manifest, Measurement, Partition
from visionlab.preflight import inspect_source, smoke
from test_charter import contract, variant


def test_dependency_check_does_not_import_adapter_or_package(tmp_path):
    package = tmp_path / "example_train"
    package.mkdir()
    marker = tmp_path / "imported"
    package.joinpath("__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
    )
    result = inspect_source(
        """
import sys, example_train.model
from vl_missing_12345.data import X
def setup(project, revision): pass
def evaluate(v, split, emit): pass
def smoke_test(v): pass
""",
        tmp_path,
    )
    assert result["unresolved"] == ["vl_missing_12345"]
    assert result["issues"] == ["smoke_test 参数不符合协议"]
    assert not marker.exists()


@pytest.mark.parametrize("fault", ["labels", "accuracy", "split", "seeds", None])
def test_smoke_enforces_receipt_on_dev_subset(fault):
    manifest = Manifest(
        train=Partition(ids=["t"]),
        dev=Partition(ids=["a", "b"]),
        held=Partition(ids=["h"]),
    )
    c = contract(metric="accuracy", manifest=manifest, checks=[])

    def sample(v, split, limit):
        assert split == "dev" and limit == 16
        error = fault if v.key == "trial" else None
        label = int(error == "labels")
        return Measurement(
            metrics={"accuracy": float(error != "accuracy")},
            evidence=Evidence(
                ids=["h" if error == "split" else "a"],
                labels=[label],
                predictions=[label],
                seeds={"1" if error == "seeds" else "0": {"accuracy": 1.0}},
            ),
        )

    args = (
        {"smoke_test": sample},
        c,
        variant("base"),
        [variant("trial")],
        ("dev", "held"),
    )
    if fault:
        with pytest.raises(ValueError):
            smoke(*args)
    else:
        assert smoke(*args)["samples"] == 1
