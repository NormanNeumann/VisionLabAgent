"""Short database leases identify live workers. Losing a lease never permits replay."""

import logging
import threading
import uuid
from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import BigInteger, func, select
from sqlalchemy.exc import SQLAlchemyError

from .store import digest
from .research import leases

TTL = 20


def clock(db):
    # Use the database clock even if application hosts disagree.
    return (
        func.unix_timestamp()
        if db.dialect.name == "mysql"
        else func.strftime("%s", "now").cast(BigInteger)
    )


class Lease:
    def __init__(self, kind, key):
        self.key = digest([kind, key])
        self.owner = uuid.uuid4().hex

    def live(self, db):
        return bool(
            db.scalar(
                select(leases.c.id).where(
                    leases.c.id == self.key, leases.c.expires > clock(db)
                )
            )
        )

    def discard_stale(self, db):
        """Caller holds the associated job or item lock. Serialize with renewals."""
        row = db.execute(
            select(leases.c.owner, leases.c.expires > clock(db))
            .where(leases.c.id == self.key)
            .with_for_update()
        ).first()
        if row:
            if row[1]:
                raise HTTPException(409, "原执行进程仍在工作，请等待结果。")
            db.execute(leases.delete().where(leases.c.id == self.key))

    def acquire(self, db):
        self.discard_stale(db)
        db.execute(
            leases.insert().values(
                id=self.key, owner=self.owner, expires=clock(db) + TTL
            )
        )

    def guard(self, db):
        if not db.scalar(
            select(leases.c.id)
            .where(
                leases.c.id == self.key,
                leases.c.owner == self.owner,
                leases.c.expires > clock(db),
            )
            .with_for_update()
        ):
            raise HTTPException(409, "执行权已过期，已停止后续动作，请核对原记录。")

    def release(self, db):
        # A late receipt is still useful until reconciliation fences out this worker.
        return (
            db.execute(
                leases.delete().where(
                    leases.c.id == self.key, leases.c.owner == self.owner
                )
            ).rowcount
            == 1
        )

    @contextmanager
    def heartbeat(self, engine):
        stop = threading.Event()

        def pulse():
            while not stop.wait(TTL / 4):
                try:
                    with engine.begin() as db:
                        changed = db.execute(
                            leases.update()
                            .where(
                                leases.c.id == self.key,
                                leases.c.owner == self.owner,
                                leases.c.expires > clock(db),
                            )
                            .values(expires=clock(db) + TTL)
                        )
                        if not changed.rowcount:
                            return
                except SQLAlchemyError:
                    logging.getLogger(__name__).warning("Worker heartbeat unavailable")

        threading.Thread(target=pulse, daemon=True).start()
        try:
            with engine.connect() as db:
                self.guard(db)
            yield
        finally:
            stop.set()
