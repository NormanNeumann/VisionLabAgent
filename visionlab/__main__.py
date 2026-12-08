"""Offline workflow. All commands default to an embedded database."""

import argparse, json
from .store import connect, import_history, import_monitor
from .policy import Spec, confirm
from .agent import run, snapshot


def main():
    p = argparse.ArgumentParser(prog="python -m visionlab")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import")
    m = sub.add_parser("monitor")
    m.add_argument("path")
    m.add_argument("source")
    c = sub.add_parser("confirm")
    c.add_argument("task")
    c.add_argument("--request", required=True)
    c.add_argument(
        "--drop",
        type=float,
        required=True,
        help="permitted sky regression in percentage points",
    )
    c.add_argument("--actions", type=int, required=True)
    c.add_argument("--criterion", choices=["each", "mean"], default="mean")
    c.add_argument("--mode", choices=["replay", "fixture"], default="replay")
    c.add_argument("--expected", type=int, default=0)
    step = sub.add_parser("run")
    step.add_argument("task")
    step.add_argument("--steps", type=int, default=50)
    sub.add_parser("show").add_argument("task")
    args = p.parse_args()
    engine = connect()
    if args.cmd == "import":
        result = {"added": import_history(engine)}
    elif args.cmd == "monitor":
        result = {"added": import_monitor(engine, args.path, args.source)}
    elif args.cmd == "confirm":
        spec = Spec(
            request=args.request,
            max_drop_pp=args.drop,
            max_actions=args.actions,
            criterion=args.criterion,
            mode=args.mode,
        )
        result = {"version": confirm(engine, args.task, spec, args.expected)}
    elif args.cmd == "run":
        result = run(engine, args.task, args.steps)
    else:
        result = snapshot(engine, args.task)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
