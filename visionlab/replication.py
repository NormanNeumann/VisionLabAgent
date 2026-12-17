"""Audit a pinned five-seed run without importing any image decoder or running a job."""

from hashlib import sha256
import json

from .loop_contract import Score
from .store import ROOT

ARCHIVE_HASH = "0dfed6799fd863318ff51df7d71927395a057333b10eec44364195112beb7ed3"


def audit(data, original):
    if (
        data["original_worker"] != original["bundle"]
        or data["recipe"] != original["steps"][-1]["plan"]["recipe"]
        or data["seeds"] != [73001, 73002, 73003, 73004, 73005]
        or [r["seed"] for r in data["checks"]] != data["seeds"]
    ):
        raise ValueError("复验协议不匹配")
    codes = set()
    recovered = set()
    rows = []
    for r in data["checks"]:
        group = set(r["codes"])
        if len(group) != 48 or len(r["codes"]) != 48 or group & codes:
            raise ValueError("编码分组不独立")
        codes.update(group)
        b = Score.model_validate(r["reference"])
        s = Score.model_validate(r["score"])
        if (
            b.won
            or b.lost
            or s.correct - b.correct != s.won - s.lost
            or s.won > b.reject
        ):
            raise ValueError("配对数量不一致")
        ok = (
            r["consistent"] is True
            and s.correct > b.correct
            and not s.lost
            and not s.wrong
        )
        if ok != r["passed"]:
            raise ValueError("复验状态不一致")
        recovered.update((r["seed"], name.split("_")[1]) for name in s.recovered)
        rows.append(
            dict(
                seed=r["seed"],
                n=b.n,
                base=b.correct,
                correct=s.correct,
                recovered=s.won,
                lost=s.lost,
                wrong=s.wrong,
                passed=ok,
                reject=s.reject,
                base_reject=b.reject,
                base_p95=b.p95_ms,
                p95=s.p95_ms,
            )
        )
    total = {
        k: sum(r[k] for r in rows)
        for k in (
            "n",
            "base",
            "correct",
            "recovered",
            "lost",
            "wrong",
            "reject",
            "base_reject",
        )
    }
    return dict(
        rows=rows,
        total=total,
        codes=len(codes),
        improved_codes=len(recovered),
        passed=sum(r["passed"] for r in rows),
        recipe=data["recipe"],
        evidence_hash=ARCHIVE_HASH,
    )


def load(original):
    raw = (ROOT / "docs/evidence/vl03-replicates.json").read_bytes()
    if sha256(raw).hexdigest() != ARCHIVE_HASH:
        raise ValueError("复验回执文件已变更")
    return audit(json.loads(raw), original)


def markdown(data):
    v = data["total"]
    lines = [
        "## 冻结配方后的五组复验",
        "",
        f'另取 {data["codes"]} 个编码，每个编码 11 种成像条件，共 {v["n"]} 张图。{data["passed"]}/5 组通过，{data["improved_codes"]} 个编码至少挽回一张。',
        f'读对 {v["base"]} → {v["correct"]}，拒读 {v["base_reject"]} → {v["reject"]}，误读 {v["wrong"]}，新增失败 {v["lost"]}。',
        "",
        "| 种子 | 基线读对 | 候选读对 | 基线 P95（ms） | 候选 P95（ms） |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in data["rows"]:
        lines.append(
            f'| {row["seed"]} | {row["base"]} | {row["correct"]} | {row["base_p95"]:.3f} | {row["p95"]:.3f} |'
        )
    lines.extend(
        [
            "",
            "同一编码的 11 张图相关。P95 为各组观测，未设置延迟验收门槛。",
            "复验回执 SHA-256 · " + data["evidence_hash"],
            "",
        ]
    )
    return lines
