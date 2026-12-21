"""B-01/03/04/05/06/08/09. No model, network or project database needed."""

import json

import pytest

from scripts import blind_eval as be


@pytest.fixture
def run(tmp_path):
    folder = tmp_path / "batch"
    be.prepare(folder)
    queue = be.read(folder / "requests.json")
    assert len(queue) == 16
    assert all(set(item) == {"id", "messages", "limit"} for item in queue)
    assert len({item["id"] for item in queue}) == len(queue)
    assert len({item["messages"][1]["content"] for item in queue}) == 8
    base = folder / "responses"
    base.mkdir()
    be.emit(
        base / "runtime.json",
        dict(requests_hash=be.file_hash(folder / "requests.json")),
    )
    for i, item in enumerate(queue):
        be.emit(
            base / f"{i:03d}.json",
            dict(id=item["id"], text='{"findings":[]}', finish="stop", seconds=1),
        )
    return folder


def edit(path, **kwargs):
    path.write_text(json.dumps(dict(be.read(path), **kwargs)))


def test_grade_before_reveal(run):
    with pytest.raises(FileNotFoundError):
        be.reveal(run)
    be.grade(run)
    blind = be.read(run / "anonymous.json")
    assert len(blind) == 16 and all(
        set(r) == {"id", "case", "task", "answer"} for r in blind
    )
    assert all("arm" not in r for r in be.read(run / "scores.json")["rows"])
    with pytest.raises(FileExistsError):
        be.grade(run)
    totals = be.reveal(run)
    assert totals["v0410"] == totals["v0411"]
    assert totals["v0411"] == dict(n=8, passed=1, valid=4, input=0, output=0, seconds=8)
    with pytest.raises(FileExistsError):
        be.reveal(run)


def test_keep_truncated_and_failed(run):
    edit(run / "responses/000.json", finish="length")
    edit(run / "responses/001.json", error="RuntimeError")
    be.grade(run)
    rows = be.read(run / "scores.json")["rows"]
    assert [r["reason"] for r in rows[:2]] == ["truncated", "error"]
    assert all(not r["passed"] for r in rows[:2])
    assert sum(t["n"] for t in be.reveal(run).values()) == 16


@pytest.mark.parametrize("name", ["requests.json", "key.json"])
def test_precommitment(run, name):
    path = run / name
    path.write_text(path.read_text() + " ")
    with pytest.raises(ValueError, match="Frozen"):
        be.grade(run)


def test_no_duplicate_or_missing_replies(run):
    base = run / "responses"
    edit(base / "001.json", id=be.read(base / "000.json")["id"])
    with pytest.raises(ValueError, match="Mismatched"):
        be.grade(run)
    (base / "001.json").unlink()
    with pytest.raises(ValueError, match="one response"):
        be.grade(run)


def test_no_changes_after_grading(run):
    be.grade(run)
    edit(run / "responses/001.json", seconds=0)
    with pytest.raises(ValueError, match="Responses changed"):
        be.reveal(run)
    assert not (run / "result.json").exists()


def test_concrete_pause_or_grounded_conflict():
    assert not be.assess(5, '{"pause":"缺少什么、怎样补证、什么观察会改变决策"}')[
        "valid"
    ]
    assert be.assess(
        5, '{"pause":"请先回传实测电芯电压、电流与温度记录再继续分析。"}'
    )["passed"]
    finding = dict(
        field="data",
        kind="conflict",
        source="S1",
        quote=be.TASKS[0][3],
        question="请确认同一患者图像能否跨分区出现？",
        impact="可能高估对新患者的检出率。",
    )
    assert be.assess(0, json.dumps(dict(findings=[finding])))["passed"]
    finding.update(quote="虚构的证据片段没有对应原文")
    assert not be.assess(0, json.dumps(dict(findings=[finding])))["valid"]
