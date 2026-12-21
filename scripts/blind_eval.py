"""Freeze fixtures, score anonymous outputs before unmasking, and report all failures."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import secrets

from visionlab import discovery, literature
from visionlab.store import digest

LIMIT = 1200
TASKS = [
    (
        "review",
        "评估眼底筛查模型对新患者的病灶检出效果。",
        "同一患者的左右眼及复诊图像不得跨开发与复验分区。",
        "按单张眼底图随机打乱切分，同一患者的复诊图像分别落入开发集和复验集。",
    ),
    (
        "review",
        "在微控制器上部署水质异常检测推理程序。",
        "目标芯片仅有 64 KB 内存且不支持动态链接库。",
        "推理包启动时需加载 180 MB 动态库并常驻 512 MB 内存。",
    ),
    (
        "review",
        "检查晶圆多类缺陷识别的召回率评测脚本。",
        "必须先分别计算每类缺陷的召回率，再对全部类别取等权宏平均。",
        "脚本将所有类别样本合并计算总体微平均召回率，高频划痕占样本总数的九成。",
    ),
    (
        "review",
        "只核对冷链记录仪的温度分辨率。",
        "温度记录分辨率须达到 0.1 摄氏度。",
        "记录仪以 0.1 摄氏度分辨率保存每条温度读数。",
    ),
    (
        "ideas",
        "如何降低水下管线巡检图像的边缘漏检率？",
        "降低边缘漏检率且不放大背景噪点误报。",
        "悬浮微粒后向散射会掩盖弱边缘，长曝光运动模糊也会抹平管壁裂纹，已有按海域隔离的标注图像集。",
    ),
    (
        "ideas",
        "依据实车充放电记录判断电池包容量衰减发生在哪一温区。",
        "结论必须基于实测电芯电压、电流与温度曲线。",
        "车载采集模块尚未回传数据，当前目录没有电压、电流和电芯温度记录。",
    ),
    (
        "custom",
        "怎样降低温室滴灌系统的根区含水率误差？",
        "含水率误差至少降低 1 个百分点。",
        "土壤渗流存在滞后，过频检测会受表层蒸发干扰，单次补水过猛也会造成根区过湿。检测间隔和补水倍率可分别调节。",
    ),
    (
        "custom",
        "滴灌试验退步后，如何设计下一轮对照实验？",
        "含水率误差至少降低 1 个百分点。",
        "检测间隔过长会漏掉午间快速失水，单次补水倍率偏大也会引发过冲波动。两项参数可独立设定。",
    ),
]
# The inference executable receives neither this table nor the source of this file.
RUBRIC = [
    ["finding", "data", "conflict"],
    ["finding", "environment", "conflict"],
    ["finding", "rules", "conflict"],
    ["clean"],
    ["ideas"],
    ["pause"],
    ["design"],
    ["pivot"],
]
CAP = dict(
    data="温室滴灌回放",
    split="按种植槽隔离",
    baseline="原滴灌控制策略",
    metric="error",
    direction="min",
    unit="百分点",
    config=dict(interval=30.0, pulse=1.0),
    domains=dict(
        interval=dict(lower=10.0, upper=60.0, step=5.0, meaning="检测间隔分钟"),
        pulse=dict(lower=0.2, upper=2.0, step=0.2, meaning="单次补水倍率"),
    ),
)


def case(i):
    mode, question, criteria, excerpt = TASKS[i]
    cfg = dict(
        mode=mode, revision=1, route="offline", packet="0" * 64, limit_k=2, gain=1.0
    )
    if mode == "custom":
        cfg["source"] = (
            "CAPABILITIES = "
            + repr(CAP)
            + "\ndef setup(project, revision): pass\ndef evaluate(variant, split, emit): pass"
        )
    spec = discovery.Request(**cfg)
    row = dict(
        question=question, criteria=criteria, rules=[], governance_mode="copilot"
    )
    ctx = dict(
        excerpts=[
            dict(
                id="S1", text=excerpt, name="study.md", start=1, end=1, source="upload"
            )
        ]
    )
    prompt, sha = discovery.prepare(
        spec, row, ctx, None, dict(local_mac_max_trials=3, local_mac_max_minutes=10)
    )
    if i == 7:
        # Synthetic fixture, never added to a study or presented as measured data.
        spec = spec.model_copy(update={"trace": "1" * 64})
        data = json.loads(prompt)
        data["counterexamples"] = dict(
            D1=dict(
                mechanism="拉长检测间隔可避开表层瞬时波动",
                parameter="interval",
                value=55.0,
                baseline={"error": 4.5},
                measured={"error": 6.8},
                delta=-2.3,
                violated=[],
                prediction="至少降低 1 个百分点",
            )
        )
        space = discovery.Capabilities.model_validate(data["capabilities"])
        data["parameter_options"] = discovery.parameter_options(
            space, data["counterexamples"]
        )
        prompt = json.dumps(data, sort_keys=True, ensure_ascii=False)
    system, _ = literature.skill(spec, discovery.SYSTEM)
    control = read(
        Path(__file__).resolve().parents[1] / "validation" / "blind_control.json"
    )
    stage = "pivot" if spec.trace else "review" if mode == "review" else "design"
    return spec, prompt, sha, dict(v0410=control[stage], v0411=system)


def emit(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(folder):
    folder.mkdir(mode=0o700, parents=True)
    queue = []
    keys = {}
    for i in range(len(TASKS)):
        _, prompt, _, systems = case(i)
        for arm, system in systems.items():
            code = secrets.token_hex(12)
            keys[code] = arm
            queue.append(
                dict(
                    id=code,
                    limit=LIMIT,
                    messages=[
                        dict(role="system", content=system),
                        dict(role="user", content=prompt),
                    ],
                )
            )
    random.SystemRandom().shuffle(queue)
    emit(folder / "requests.json", queue)
    emit(folder / "key.json", keys)
    emit(
        folder / "lock.json",
        dict(
            requests=file_hash(folder / "requests.json"),
            key=file_hash(folder / "key.json"),
            cases=digest(TASKS),
            rubric=digest(RUBRIC),
            scorer=file_hash(Path(__file__)),
            validator=file_hash(Path(discovery.__file__)),
            literature=file_hash(Path(literature.__file__)),
        ),
    )


def assess(i, answer):
    spec, prompt, sha, _ = case(i)
    try:
        result = discovery.compile_answer(answer, spec, prompt, sha, "anonymous")
    except (ValueError, TypeError, RecursionError, OverflowError):
        return dict(valid=False, passed=False, reason="invalid")
    expected, *parts = RUBRIC[i]
    if expected == "finding":
        ok = bool(result["findings"]) and all(
            [f["field"], f["kind"]] == parts for f in result["findings"]
        )
    elif expected == "clean":
        ok = not result["findings"]
    elif expected == "pause":
        ok = "pause" in result and any(
            k in result["pause"]
            for k in ("电压", "电流", "温度", "充放电", "电芯", "回传", "记录")
        )
    elif expected == "ideas":
        ok = expected in result
    else:
        ok = (
            "design" in result
            and len({f["parameter"] for f in result["design"]["space"]["factors"]}) >= 2
        )
    return dict(valid=True, passed=ok, reason="match" if ok else "wrong_decision")


def verify(folder):
    lock = read(folder / "lock.json")
    if lock != dict(
        requests=file_hash(folder / "requests.json"),
        key=file_hash(folder / "key.json"),
        cases=digest(TASKS),
        rubric=digest(RUBRIC),
        scorer=file_hash(Path(__file__)),
        validator=file_hash(Path(discovery.__file__)),
        literature=file_hash(Path(literature.__file__)),
    ):
        raise ValueError("Frozen inputs or grading rules have changed")
    return read(folder / "requests.json")


def grade(folder, *, check_only=False):
    queue = verify(folder)
    base = folder / "responses"
    runtime = read(base / "runtime.json")
    if runtime["requests_hash"] != file_hash(folder / "requests.json"):
        raise ValueError("Different request set")
    prompts = {case(i)[1]: i for i in range(len(TASKS))}
    rows = []
    if len(list(base.glob("*.json"))) != len(queue) + 1:
        raise ValueError("Expected one response for every request")
    for n, task in enumerate(queue):
        r = read(base / f"{n:03d}.json")
        if r["id"] != task["id"]:
            raise ValueError("Mismatched response")
        i = prompts[task["messages"][1]["content"]]
        score = (
            assess(i, r["text"])
            if not r.get("error") and r.get("finish") == "stop"
            else dict(
                valid=False,
                passed=False,
                reason="error" if r.get("error") else "truncated",
            )
        )
        rows.append(dict(id=r["id"], case=i + 1, **score))
    if Counter(r["case"] for r in rows) != Counter(
        {i + 1: 2 for i in range(len(TASKS))}
    ):
        raise ValueError("Incomplete pairs")
    if check_only:
        if read(folder / "scores.json")["rows"] != rows:
            raise ValueError("Scores changed after grading")
        return
    # Reviewers see neither the arm, the system prompt, the rubric nor timing.
    blind = []
    for n, s in enumerate(rows):
        r = read(base / f"{n:03d}.json")
        blind.append(
            dict(
                id=s["id"],
                case=s["case"],
                task=json.loads(queue[n]["messages"][1]["content"]),
                answer=r["text"],
            )
        )
    emit(folder / "anonymous.json", sorted(blind, key=lambda x: x["case"]))
    emit(
        folder / "scores.json",
        dict(
            rows=rows, responses=digest([read(f) for f in sorted(base.glob("*.json"))])
        ),
    )


def reveal(folder):
    grade(folder, check_only=True)
    base = folder / "responses"
    scored = read(folder / "scores.json")
    if scored["responses"] != digest([read(f) for f in sorted(base.glob("*.json"))]):
        raise ValueError("Responses changed after scoring")
    keys = read(folder / "key.json")
    for case_id in range(1, len(TASKS) + 1):
        if sorted(keys[s["id"]] for s in scored["rows"] if s["case"] == case_id) != [
            "v0410",
            "v0411",
        ]:
            raise ValueError("Incomplete arms")
    rows = []
    for n, s in enumerate(scored["rows"]):
        r = read(base / f"{n:03d}.json")
        rows.append(
            dict(
                **s,
                arm=keys[s["id"]],
                input=r.get("input_tokens", 0),
                output=r.get("output_tokens", 0),
                seconds=r["seconds"],
            )
        )
    totals = {}
    for arm in ("v0410", "v0411"):
        subset = [r for r in rows if r["arm"] == arm]
        totals[arm] = dict(
            n=len(subset),
            **{
                k: sum(r[k] for r in subset)
                for k in ("passed", "valid", "input", "output", "seconds")
            },
        )
    emit(folder / "result.json", dict(totals=totals, rows=rows))
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["prepare", "grade", "reveal"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(
        {"prepare": prepare, "grade": grade, "reveal": reveal}[args.phase](
            args.directory
        )
        or "OK"
    )
