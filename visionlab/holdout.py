"""One study's local run history, including earlier charter versions."""

import json
from itertools import chain

from sqlalchemy import select

from .research import local_runs, study_artifacts


def check_history(db, item, trace_id, manifest):
    """Compare declarations before evaluating the baseline. Never infer missing IDs."""
    # Approval consumes the holdout even if the process died before its next event.
    jobs = {
        job["trace_id"]: job
        for job in db.scalars(
            select(local_runs.c.payload).where(local_runs.c.item == item)
        )
    }
    rows = db.scalars(
        select(study_artifacts.c.payload).where(
            study_artifacts.c.item == item,
            study_artifacts.c.kind == "trace",
            study_artifacts.c.id != trace_id,
        )
    )
    for row in rows:
        job = jobs.get(row["id"], {})
        if row.get("origin") != "本机运行" or job.get("history_blocked"):
            continue
        lines = row["text"].splitlines()
        previous = json.loads(lines[0])["contract"].get("manifest")
        if not previous:
            continue
        consumed = job.get("review", {}).get("state") == "approved" or any(
            json.loads(line)["phase"] == "verify_base" for line in lines
        )
        if not manifest:
            raise ValueError("本研究已有分区清单，后续本机运行不能省略清单。")
        for key, label in (("ids", "样本"), ("sources", "源图"), ("batches", "批次")):
            old_held = set(previous["held"].get(key, []))
            new_held = set(manifest["held"].get(key, []))
            if old_held and not new_held:
                raise ValueError(f"本研究已登记{label}，后续清单不能省略该字段。")
            if consumed and old_held.intersection(
                chain.from_iterable(
                    manifest[s].get(key, []) for s in ("train", "dev", "held")
                )
            ):
                raise ValueError(
                    f"当前{label}与本研究已使用的封存集重叠，请重新划分数据。"
                )
            if new_held.intersection(
                chain.from_iterable(previous[s].get(key, []) for s in ("train", "dev"))
            ):
                raise ValueError(
                    f"封存{label}已用于本研究的训练或开发，请重新划分数据。"
                )
