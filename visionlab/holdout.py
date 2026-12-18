"""One study's local run history, including earlier charter versions."""

import json
from itertools import chain

from sqlalchemy import select

from .probes import Blocked, IDENTIFIERS, overlap
from .research import local_runs, study_artifacts
from .store import digest


def check_history(db, item, trace_id, manifest):
    """Compare declarations before evaluating the baseline. Never infer missing IDs."""

    def require(key, evidence):
        if not manifest or not manifest["held"].get(key):
            raise Blocked(
                f"本研究已登记{IDENTIFIERS[key]}，后续清单不能省略该字段。",
                kind="missing",
                field=key,
                previous_evidence=evidence,
                manifest_hash=digest(manifest),
            )

    jobs = {}
    for job in db.scalars(
        select(local_runs.c.payload).where(local_runs.c.item == item)
    ):
        # A failed setup has no trace. Dropping the offending column is not a fix.
        finding = job.get("probe", {})
        if finding.get("kind") == "overlap":
            require(finding["field"], job["id"])
        if job["trace_id"]:
            jobs[job["trace_id"]] = job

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
        # Approval consumes the holdout even if the process died before its next event.
        consumed = job.get("review", {}).get("state") == "approved" or any(
            json.loads(line)["phase"] == "verify_base" for line in lines
        )
        for key in IDENTIFIERS:
            old_held = set(previous["held"].get(key, []))
            if not old_held:
                continue
            require(key, row["id"])
            current = chain.from_iterable(
                manifest[s][key] for s in ("train", "dev", "held")
            )
            if consumed and (matches := old_held.intersection(current)):
                raise overlap(
                    key, matches, "本次清单", "历史已用封存集", manifest, row["id"]
                )
            used = chain(previous["train"][key], previous["dev"][key])
            if matches := set(manifest["held"][key]).intersection(used):
                raise overlap(
                    key, matches, "本次封存集", "历史训练或开发集", manifest, row["id"]
                )
