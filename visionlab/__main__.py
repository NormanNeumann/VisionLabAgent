"""Offline workflow. All commands default to an embedded database."""

import argparse, csv, json
from pathlib import Path
from .routing import resolve, planner, sources, draft
from .store import connect, import_history, import_monitor
from .policy import Spec, confirm
from .report import report
from .datasets import MAX_BYTES
from .agent import run, snapshot


def main():
    p = argparse.ArgumentParser(prog="python -m visionlab")
    sub = p.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="启动本地研究工作台")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument(
        "--open-browser", action="store_true", help="监听成功后打开本机工作台"
    )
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
    c.add_argument(
        "--mode", choices=["replay", "fixture", "diagnosis"], default="replay"
    )
    c.add_argument("--csv", type=Path, help="导入用户配对结果，自动使用 paired 模式")
    c.add_argument("--expected", type=int, default=0)
    step = sub.add_parser("run")
    step.add_argument("task")
    step.add_argument("--steps", type=int, default=50)
    sub.add_parser("report").add_argument("task")
    sub.add_parser("show").add_argument("task")
    sub.add_parser("sources").add_argument("task")
    step.add_argument(
        "--online-routes",
        help="Opt in to sharing this task and calling the configured research provider",
    )
    d = sub.add_parser("draft")
    d.add_argument("text")
    d.add_argument("--online-routes", required=True)
    from . import gce
    import subprocess

    gpu = sub.add_parser("gce", help="GCE GPU 配额检查与工业视觉开发实验")
    action = gpu.add_mutually_exclusive_group()
    action.add_argument("--prepare", action="store_true", help="仅在本地准备离线开发包")
    action.add_argument(
        "--run-on", metavar="VM", help="通过 IAP 上传开发包并在现有专用实例串行运行"
    )
    action.add_argument("--instances", action="store_true", help="只读检查已配置区域的专用实例")
    action.add_argument("--collect", metavar="JOB", help="断线后仅取回已完成的云端作业")
    gpu.add_argument("--zxing", action="store_true", help="在指定 GCE 实例的 CPU 运行 ZXing")
    gpu.add_argument("--zone", choices=gce.ZONES, default=gce.ZONES[0])
    gpu.add_argument(
        "--optimize", action="store_true", help="开发集调参、消融、独立复算"
    )
    gpu.add_argument("--run-id", help="工作台显示的运行编号")
    gpu.add_argument("--minutes", type=int, help="远端命令时限 1–180 分钟，不会关闭 VM")
    gpu.add_argument("--data", type=Path, help="MVTec AD 的 screw 目录")
    gpu.add_argument(
        "--weights", type=Path, default=Path.home() / ".cache/torch/hub/checkpoints"
    )
    args = p.parse_args()
    if args.cmd == "gce":
        try:
            print(json.dumps(gce.command(args), ensure_ascii=False, indent=2))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            p.error(str(exc))
        return
    if args.cmd == "serve":
        import uvicorn

        config = uvicorn.Config(
            "visionlab.api:create_app", factory=True, host="127.0.0.1", port=args.port
        )
        if args.open_browser:
            from http.client import HTTPConnection, HTTPException
            import threading
            import webbrowser

            url = f"http://127.0.0.1:{args.port}/"
            connection = HTTPConnection("127.0.0.1", args.port, timeout=0.5)
            try:
                connection.request("GET", "/api/workbench/interfaces")
                response = connection.getresponse()
                if response.status == 200:
                    ports = json.loads(response.read(65536))
                    if (
                        isinstance(ports, dict)
                        and {"brief.confirm", "models.route"} <= ports.keys()
                    ):
                        webbrowser.open(url)
                        return
            except (OSError, HTTPException, ValueError):
                pass
            finally:
                connection.close()

            class BrowserServer(uvicorn.Server):
                async def startup(self, sockets=None):
                    await super().startup(sockets=sockets)
                    if self.started:
                        threading.Thread(
                            target=webbrowser.open,
                            args=(url,),
                            daemon=True,
                        ).start()

            BrowserServer(config).run()
        else:
            uvicorn.Server(config).run()
        return
    engine = connect()
    if args.cmd == "draft":
        config = json.loads(Path(args.online_routes).read_text())
        result = draft(resolve(config, "clarify"), args.text, config.get("template"))
    elif args.cmd == "sources":
        result = sources(engine, args.task)
    elif args.cmd == "import":
        result = {"added": import_history(engine)}
    elif args.cmd == "monitor":
        result = {"added": import_monitor(engine, args.path, args.source)}
    elif args.cmd == "report":
        print(report(snapshot(engine, args.task)), end="")
        return
    elif args.cmd == "confirm":
        source = None
        if args.csv:
            if args.mode != "replay":
                p.error("--csv 独立于内置场景")
            try:
                with args.csv.open("rb") as file:
                    raw = file.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    p.error("CSV 最大为 512 KiB")
                source = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                p.error(f"无法读取 UTF-8 CSV：{exc}")
        spec = Spec(
            request=args.request,
            max_drop_pp=args.drop,
            max_actions=args.actions,
            criterion=args.criterion,
            mode="paired" if source is not None else args.mode,
        )
        try:
            result = {
                "version": confirm(
                    engine, args.task, spec, args.expected, source_csv=source
                )
            }
        except (ValueError, csv.Error) as exc:
            p.error(str(exc))
    elif args.cmd == "run":
        choose = None
        if args.online_routes:
            cfg = json.loads(Path(args.online_routes).read_text())
            choose = planner(engine, resolve(cfg, "research"))
        result = run(engine, args.task, args.steps, choose)
    else:
        result = snapshot(engine, args.task)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
