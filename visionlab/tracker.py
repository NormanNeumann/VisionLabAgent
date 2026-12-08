"""VisionLab metric writer. No network calls, no model dependency."""

import math, os, re, sqlite3, time
from pathlib import Path


def connect():
    path = os.getenv("VL_DB", str(Path(__file__).with_name("metrics.sqlite3")))
    db = sqlite3.connect(path, timeout=3)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS observations(
        run TEXT,step INTEGER,total INTEGER,loss REAL,val_miou REAL,ts REAL,unit TEXT,val_loss REAL,
        PRIMARY KEY(run,step))"""
    )
    return db


def log(run, step, total, loss, val_miou=None, *, unit="batch", val_loss=None):
    if not isinstance(run, str) or not re.fullmatch(r"[\w.-]{1,80}", run):
        raise ValueError("Invalid run ID")
    if type(step) != int or type(total) != int or not 1 <= step <= total <= 10**9:
        raise ValueError("Invalid step/total")
    if unit not in ("epoch", "batch"):
        raise ValueError("Unknown unit")
    if val_loss is not None:
        val_loss = float(val_loss)
        if not math.isfinite(val_loss) or val_loss < 0:
            raise ValueError("Invalid validation loss")
    loss = float(loss)
    if not math.isfinite(loss) or loss < 0:
        raise ValueError("Expected nonnegative finite loss")
    if val_miou is not None:
        val_miou = float(val_miou)
        if not 0 <= val_miou <= 1:
            raise ValueError("Expected mIoU in [0,1]")
    db = connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT total,loss,val_miou,unit,val_loss FROM observations WHERE run=? AND step=?",
                (run, step),
            ).fetchone()
            if old:
                if tuple(old) != (total, loss, val_miou, unit, val_loss):
                    raise ValueError("Conflicting event")
                return False
            last = db.execute(
                "SELECT step,total,unit FROM observations WHERE run=? ORDER BY step DESC LIMIT 1",
                (run,),
            ).fetchone()
            if last and (
                step <= last["step"] or total != last["total"] or unit != last["unit"]
            ):
                raise ValueError("Step or total mismatch")
            db.execute(
                "INSERT INTO observations VALUES(?,?,?,?,?,?,?,?)",
                (run, step, total, loss, val_miou, time.time(), unit, val_loss),
            )
            return True
    finally:
        db.close()


pattern = re.compile(
    r"\bbatch\s*[:=]?\s*(\d+)\s*/\s*(\d+).*?\bloss\s*[:=]\s*([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)(?=$|[\s,;|])",
    re.I,
)


def parse_line(run, line):
    match = pattern.search(line)
    if not match:
        raise ValueError("Expected batch 30/100 loss: 10.6")
    step, total, loss = match.groups()
    return log(run, int(step), int(total), float(loss))


def query(run="", after=0):
    db = connect()
    try:
        runs = [
            r[0]
            for r in db.execute(
                "SELECT run FROM observations GROUP BY run ORDER BY max(ts) DESC"
            )
        ]
        if run not in runs:
            run, after = (runs or [""])[0], 0
        rows = db.execute(
            "SELECT step,total,loss,val_miou,ts,unit,val_loss FROM observations WHERE run=? AND step>? ORDER BY step LIMIT 2000",
            (run, after),
        )
        return dict(runs=runs, run=run, events=[dict(r) for r in rows])
    finally:
        db.close()


def log_epoch(run, epoch, epochs, train_loss, val_loss=None, *, every=1, val_miou=None):
    if type(every) != int or every < 1:
        raise ValueError("Expected positive interval")
    if type(epoch) != int or type(epochs) != int or not 1 <= epoch <= epochs:
        raise ValueError("Invalid epoch")
    if epoch % every and epoch != epochs:
        return False
    return log(
        run, epoch, epochs, train_loss, val_miou, unit="epoch", val_loss=val_loss
    )


def keras_callback(run, every=1):
    from tensorflow.keras.callbacks import Callback

    class Monitor(Callback):
        def on_epoch_end(self, epoch, logs=None):
            logs = logs or {}
            log_epoch(
                run,
                epoch + 1,
                self.params["epochs"],
                logs["loss"],
                logs.get("val_loss"),
                every=every,
            )

    return Monitor()
