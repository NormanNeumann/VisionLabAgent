"""Inspect without importing. Only --trusted-smoke runs a reviewed local file."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from visionlab.preflight import inspect_source
from visionlab.local_worker import run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("--project", default="probe")
    parser.add_argument("--revision", type=int, default=1)
    parser.add_argument(
        "--trusted-smoke",
        action="store_true",
        help="Execute reviewed setup and smoke_test in a restricted worker. Local files and network may be accessible.",
    )
    args = parser.parse_args()
    path = args.adapter.resolve()
    source = path.read_bytes()
    try:
        inspection = inspect_source(source, path.parent)
    except SyntaxError as e:
        parser.error(f"Python 语法错误，行号 {e.lineno}")
    print(json.dumps(inspection, ensure_ascii=False))
    if inspection["issues"]:
        raise SystemExit(1)
    if args.trusted_smoke:
        if not inspection["supports_smoke"]:
            parser.error(
                "需要独立的 smoke_test(variant, split, limit)，不会改用完整训练。"
            )
        messages = []
        run(
            dict(
                path=str(path),
                sha=sha256(source).hexdigest(),
                revision=args.revision,
                item=args.project,
                seconds=30,
                trials=1,
                smoke=True,
            ),
            messages.append,
        )
        print(messages[-1].strip())


if __name__ == "__main__":
    main()
