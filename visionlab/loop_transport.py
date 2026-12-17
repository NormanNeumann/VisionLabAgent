"""Transport for a closed set of pre-reviewed experiments. No execution on the client."""

import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import time

from . import gce
from .loop_policy import RECIPES


def package(dest, seed):
    if type(seed) != int or seed < 100 or seed >= 2**31:
        raise ValueError("复验种子无效")
    pkg = dest / "visionlab"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").touch()
    for name in (
        "loop_policy",
        "loop_worker",
        "loop_recheck",
        "optimization",
        "tracker",
    ):
        shutil.copyfile(Path(__file__).with_name(name + ".py"), pkg / (name + ".py"))
    source = gce.script(2)
    marker = "RUN_FINAL = AUTO_DOWNLOAD = False"
    if source.count(marker) != 1:
        raise ValueError("生成器约定已变更")
    (dest / "development.py").write_text(source)
    if source.count("str(i).zfill(4)") != 1:
        raise ValueError("生成器编码格式变化")
    fresh = source.replace(marker, marker + f"\nSEED = {seed}")
    (dest / "confirmation.py").write_text(
        fresh.replace("str(i).zfill(4)", "str(1000+i).zfill(4)")
    )
    (dest / "step.sh").write_text(
        gce.worker_environment(True)
        + '\nexec "$PY" -u -m visionlab.loop_worker "$1" "$2"\n'
    )
    h = hashlib.sha256()
    for p in sorted(dest.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(dest)).encode() + b"\0" + p.read_bytes())
    (dest / "version").write_text(h.hexdigest())
    return h.hexdigest()


def bundle_id(seed):
    with tempfile.TemporaryDirectory() as tmp:
        return package(Path(tmp), seed)


def request_for(run):
    plan = run["pending"]
    return dict(
        run=run["id"],
        ordinal=len(run["steps"]) + 1,
        recipe=plan["recipe"],
        action=plan["action"],
        version=run["bundle"],
    )


class NotSubmitted(Exception):
    """Before SSH only. No remote command could have executed for this attempt."""


def perform(run):
    """A repeated request may collect a completed attempt but cannot execute it twice."""
    spec = run["spec"]
    vm, zone = spec["vm"], spec["zone"]
    if spec["project"] != gce.PROJECT:
        raise ValueError("项目配置已变更")
    gce.validate_target(vm, zone)
    job = run["id"]
    req = request_for(run)
    if (
        not re.fullmatch("vl[0-9a-f]{32}", job)
        or not re.fullmatch("[0-9a-f]{64}", run["bundle"])
        or req["recipe"] not in RECIPES
        or req["action"] not in ("inspect", "experiment", "verify", "ablate")
    ):
        raise ValueError("非法动作")
    flags = ("--zone=" + zone, "--tunnel-through-iap")
    try:
        target = gce.gcloud("instances", "describe", vm, flags[0], read=True)
        gce.machine(target, True)
    except Exception as exc:
        raise NotSubmitted("实例未就绪，请核对连接、状态、标签和私网配置。") from exc
    num = req["ordinal"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        if num == 1 and not run.get("collect_only"):
            local = path / job
            if package(local, run["seed"]) != run["bundle"]:
                raise ValueError("执行器版本已变化")
            packet = shutil.make_archive(str(local), "tar", tmp, job)
            if time.time() + 5 >= run["deadline"]:
                raise NotSubmitted("剩余时限不足以提交。")
            try:
                gce.gcloud(
                    "scp",
                    packet,
                    f"{vm}:{job}.tar",
                    *flags,
                    timeout=min(90, max(1, run["deadline"] - time.time())),
                )
            except Exception as exc:
                raise NotSubmitted(
                    "上传失败，尚未发出执行命令。请检查 IAP 和 SSH。"
                ) from exc
        limit = int(run["deadline"] - time.time())
        dest = path / "evidence.json"
        stem = f"step-{num}"
        result = stem + ".json"
        if not run.get("collect_only"):
            if limit <= 5:
                raise NotSubmitted("剩余时限不足以提交。")
            # All interpolated values are local identities, never provider text or user paths.
            request = shlex.quote(json.dumps(req, sort_keys=True))
            launch = (
                f"if [ ! -d {job} ]; then tar -xf {job}.tar || exit 1; fi; "
                if num == 1
                else ""
            )
            worker = (
                f'left=$(({int(run["deadline"])}-$(date +%s)-5)); test "$left" -gt 0 || exit 124; '
                f'flock -n -E 75 "$HOME/.visionlab-industrial.lock" '
                f'timeout -k 5s "$left"s bash step.sh {stem}.in {result}; '
                f'rc=$?; echo "$rc" > {stem}.exit; exit "$rc"'
            )
            command = (
                f"umask 077; {launch}cd {job} || exit 1; "
                f'test "$(cat version)" = {run["bundle"]} || exit 1; '
                f"if [ -f {result} ]; then exit 0; fi; "
                f'mkdir {stem}.claimed || exit 73; printf "%s" {request} > {stem}.in; '
                f'nohup bash -c {shlex.quote(worker)} </dev/null >{stem}.log 2>&1 & wait "$!"'
            )
            gce.gcloud("ssh", vm, "--command", command, *flags, timeout=limit + 15)
        gce.gcloud("scp", f"{vm}:{job}/{result}", str(dest), *flags, timeout=60)
        if not dest.is_file() or dest.is_symlink() or dest.stat().st_size > 512 * 1024:
            raise ValueError("结果文件无效")
        return json.loads(dest.read_text())
