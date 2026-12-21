"""Confirmed specifications, delegated skills and accounting."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from .store import datasets, digest, tasks, versions
from .datasets import parse_csv


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False
    )


class Spec(Strict):
    request: str = Field(min_length=1, max_length=4000)
    max_drop_pp: float = Field(ge=0, le=100)
    max_actions: int = Field(ge=1, le=50)
    criterion: Literal["mean", "each"] = "mean"
    objective: Literal["building", "miou"] = "building"
    freeze_encoder: Literal[True] = True
    allow_external: Literal[False] = False
    mode: Literal["replay", "fixture", "diagnosis", "paired"] = "replay"
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    seed_ids: tuple[int, ...] = (0, 1, 42)

    @model_validator(mode="after")
    def supported(self):
        if self.mode != "paired" and (
            self.seed_ids != (0, 1, 42) or self.source_sha256 is not None
        ):
            raise ValueError("Built-in scenarios use their registered data")
        if not self.request.strip():
            raise ValueError("Unsupported seed set or empty request")
        return self


class GPU(Strict):
    mode: Literal["excluded", "fixed", "metered"] = "excluded"
    rate: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self):
        if (self.mode == "excluded") != (self.rate == 0):
            raise ValueError(
                "Provide positive contract price or hourly rate only for billed modes"
            )
        return self

    def ledger(self, minutes: list[float]):
        import math

        if not all(math.isfinite(x) and x >= 0 for x in minutes):
            raise ValueError("minutes")
        return dict(
            minutes=sum(minutes),
            fixed=self.rate if self.mode == "fixed" else 0,
            incremental=sum(minutes) * self.rate / 60 if self.mode == "metered" else 0,
        )


def confirmed_payload(spec, source_csv):
    if spec.mode == "paired":
        if source_csv is None:
            raise ValueError("请导入配对结果 CSV")
        _, seeds, checksum = parse_csv(source_csv)
        spec = spec.model_copy(
            update={"seed_ids": tuple(seeds), "source_sha256": checksum}
        )
    elif source_csv is not None:
        raise ValueError("请使用配对结果模式导入 CSV")
    return spec.model_dump(mode="json", exclude_none=True)


def confirm(engine, task, spec, expected=0, *, source_csv=None):
    if not task or len(task) > 64:
        raise ValueError("task id")
    body = confirmed_payload(spec, source_csv)
    with engine.begin() as db:
        item = dict(payload=body, version=expected + 1, remaining=spec.max_actions)
        if expected:
            res = db.execute(
                tasks.update()
                .where(tasks.c.id == task, tasks.c.version == expected)
                .values(**item)
            )
            if res.rowcount != 1:
                raise ValueError("stale spec")
        else:
            db.execute(tasks.insert().values(id=task, **item))
        if source_csv is not None:
            db.execute(
                datasets.insert().values(
                    id=digest([task, expected + 1]), payload={"csv": source_csv}
                )
            )
        db.execute(
            versions.insert().values(
                id=digest([task, expected + 1]), task=task, payload=body
            )
        )
    return expected + 1


def get(db, task):
    row = db.execute(select(tasks).where(tasks.c.id == task)).mappings().one()
    return Spec.model_validate_json(__import__("json").dumps(row["payload"])), row


def skill(db, task, role="research"):
    spec, row = get(db, task)
    allowed = {
        "paired": ["compare", "verify"],
        "replay": ["compare", "factorial", "verify"],
        "diagnosis": ["screen", "pixels"],
        "fixture": ["inspect", "repair", "reverse"],
    }[spec.mode]
    if role == "review":
        allowed = allowed[-1:]
    elif role != "research":
        raise ValueError("invalid role")
    return dict(
        task=task,
        role=role,
        version=row["version"],
        spec_hash=digest(row["payload"]),
        remaining=row["remaining"],
        allowed=allowed,
        limits=row["payload"],
        instruction="只使用获准工具，冻结编码器，不读取最终标签。不得越过预算或把缺失证据当成结论。",
    )
