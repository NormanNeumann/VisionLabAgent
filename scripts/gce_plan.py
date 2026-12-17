"""Render a reviewable VM creation command. Never make network calls or run it."""

import argparse
import re
import shlex
from visionlab.gce import PROJECT, ZONES, validate_target


def plan(*, mode, name, zone, image, subnet):
    validate_target(name, zone)
    if mode not in ("t4", "cpu"):
        raise ValueError("请选择 t4 或 cpu")
    for value in (image, subnet, PROJECT):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,61}[a-z0-9]", value):
            raise ValueError("请使用当前项目中的镜像和子网名称")
    gpu = mode == "t4"
    args = [
        "gcloud", "compute", "instances", "create", name,
        "--project=" + PROJECT, "--zone=" + zone,
        "--machine-type=" + ("n1-standard-4" if gpu else "e2-standard-2"),
        "--image=" + image, "--image-project=" + PROJECT,
        "--subnet=" + subnet, "--no-address", "--no-service-account", "--no-scopes",
        "--labels=visionlab=industrial-dev", "--metadata=enable-oslogin=TRUE",
        "--maintenance-policy=TERMINATE", "--no-restart-on-failure",
        "--max-run-duration=" + ("30m" if gpu else "15m"),
        "--instance-termination-action=STOP",
        "--boot-disk-type=pd-balanced",
    ]
    if gpu:
        args.append("--accelerator=type=nvidia-tesla-t4,count=1")
    return shlex.join(args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只输出待审查的命令，不访问 GCP 或创建资源。")
    parser.add_argument("--mode", choices=("t4", "cpu"), required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--zone", choices=ZONES, default=ZONES[0])
    parser.add_argument("--image", required=True, help="预装依赖的私有镜像")
    parser.add_argument("--subnet", required=True, help="允许 IAP 连接的现有子网")
    try:
        print(plan(**vars(parser.parse_args())))
    except ValueError as exc:
        parser.error(str(exc))
