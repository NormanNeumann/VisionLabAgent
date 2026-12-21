"""VisionLab metric writer. No network calls, no model dependency."""

from contextlib import closing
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
    db.execute(
        """CREATE TABLE IF NOT EXISTS visual_frames(
        run TEXT, name TEXT, step INTEGER, ts REAL, mime TEXT, image BLOB,
        PRIMARY KEY(run,name))"""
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


def log_visual(run, name, step, image):
    """Publish the latest PNG or JPEG frame for a named view in this run."""
    if not isinstance(run, str) or not re.fullmatch(r"[\w.-]{1,80}", run):
        raise ValueError("Invalid run ID")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise ValueError("Expected a view name of 1 to 120 characters")
    if step is not None and (type(step) != int or not 0 <= step <= 10**9):
        raise ValueError("Invalid step")
    if not isinstance(image, bytes) or not 0 < len(image) <= 8 * 1024**2:
        raise ValueError("Expected PNG or JPEG bytes up to 8 MiB")
    if image.startswith(bytes.fromhex("89504e470d0a1a0a")):
        mime = "image/png"
    elif image.startswith(bytes.fromhex("ffd8ff")):
        mime = "image/jpeg"
    else:
        raise ValueError("Expected PNG or JPEG bytes")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT step, image FROM visual_frames WHERE run=? AND name=?", (run, name)
        ).fetchone()
        if step is None:
            step = old["step"] + 1 if old else 1
        if old and step <= old["step"]:
            if step == old["step"] and image != old["image"]:
                raise ValueError("Conflicting frame at the same step")
            return False
        db.execute(
            "INSERT OR REPLACE INTO visual_frames VALUES(?,?,?,?,?,?)",
            (run, name, step, time.time(), mime, image),
        )
    return True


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


def event(run, title, **details):
    """Local adapter events use the same run id as samples and visual frames."""
    import json

    if not re.fullmatch(r"[\w.-]{1,80}", run):
        raise ValueError("Invalid run ID")
    with closing(connect()) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS run_events(id INTEGER PRIMARY KEY,run TEXT NOT NULL,payload TEXT NOT NULL)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS run_event_key ON run_events(run,id)")
        db.execute(
            "INSERT INTO run_events(run,payload) VALUES(?,?)",
            (
                run,
                json.dumps(
                    dict(time=time.time(), title=title, **details),
                    ensure_ascii=False,
                    allow_nan=False,
                ),
            ),
        )
