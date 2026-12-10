import pytest
from visionlab.agent import run
from visionlab.policy import Spec, confirm
from visionlab.store import connect, import_history


@pytest.mark.parametrize(
    "drop,criterion,n,state",
    [
        (2, "mean", 3, "hold"),
        (10, "mean", 2, "candidate"),
        (10, "each", 2, "hold"),
        (2, "mean", 1, "paused"),
    ],
)
def test_resume(tmp_path, drop, criterion, n, state):
    url = "sqlite:///" + str(tmp_path / "test.db")
    e = connect(url)
    import_history(e)
    confirm(
        e,
        "t",
        Spec(request="test", max_drop_pp=drop, criterion=criterion, max_actions=n),
    )
    assert len(run(e, "t", 1)["timeline"]) == 1
    e.dispose()
    v = run(connect(url), "t")
    assert v["state"] == state and len(v["timeline"]) == n


def test_reverse():
    e = connect("sqlite://")
    confirm(e, "t", Spec(request="test", max_drop_pp=2, max_actions=3, mode="fixture"))
    with pytest.raises(PermissionError):
        run(e, "t", planner=lambda v: "reverse")
    v = run(e, "t")
    assert v["state"] == "confirmed"
    assert [r["result"]["accuracy"] for r in v["timeline"]] == [0, 1, 0]


def test_blind_screening_and_evidence(tmp_path):
    from visionlab.diagnosis import screen, explain

    case = screen()
    assert case["images"] == 56 and case["negatives"] == 1 and case["positives"] == 41
    assert not explain(case, tmp_path / "absent.json")["available"]
    e = connect("sqlite://")
    confirm(
        e,
        "d",
        Spec(request="找稳定反例", mode="diagnosis", max_drop_pp=2, max_actions=2),
    )
    v = run(e, "d")
    assert v["timeline"][0]["result"]["image"] == case["image"]
    assert v["state"] == "localized"
