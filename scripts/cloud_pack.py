"""Curate an acceptance source bundle. Never include credentials, inputs or user records."""

from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "__init__",
    "datasets",
    "gce",
    "loop",
    "loop_contract",
    "loop_policy",
    "loop_transport",
    "loop_worker",
    "loop_recheck",
    "optimization",
    "policy",
    "research",
    "replication",
    "team",
    "store",
    "tracker",
)
FILES = (
    "notebooks/VisionLab-ZXing-DataMatrix.ipynb",
    "scripts/t4_smoke.sh",
    "scripts/cloud_loop_check.py",
    "scripts/cloud_replication.py",
    "requirements-gce.txt",
    "requirements.txt",
)


def pack(dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as f:
        for path in (*FILES, *("visionlab/" + name + ".py" for name in MODULES)):
            src = ROOT / path
            if src.is_symlink() or not src.resolve().is_relative_to(ROOT):
                raise ValueError(path)
            f.write(src, path)


if __name__ == "__main__":
    pack(ROOT / "artifacts/vl03.zip")
