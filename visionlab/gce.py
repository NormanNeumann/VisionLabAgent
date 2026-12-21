"""Regional Compute Engine adapter. No VM creation or network changes."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import shlex
import sys
import uuid
import time
import zipfile
from . import tracker

ROOT = Path(__file__).resolve().parents[1]
PROJECT = os.environ.get("VL_GCE_PROJECT", "visionlab-agent")


def preferred_zone():
    if "VL_GCE_ZONE" in os.environ:
        return os.environ["VL_GCE_ZONE"]
    path = ROOT / "gce.zone.local"
    return path.read_text().strip() if path.is_file() else ""


def configured_zones(extra):
    zones = ["asia-northeast1-a", "asia-northeast1-c"]
    if extra:
        if not re.fullmatch(r"[a-z]+-[a-z]+[0-9]+-[a-z]", extra):
            raise ValueError("请检查 VL_GCE_ZONE 中的 GCE 可用区名称")
        zones.insert(0, extra)
    return tuple(dict.fromkeys(zones))


ZONES = configured_zones(preferred_zone())
REGION = ZONES[0].rsplit("-", 1)[0]
BOOKS = ("PaDiM-Screw", "PatchCore-Screw", "ZXing-DataMatrix")
WEIGHTS = ("resnet18-f37072fd.pth", "wide_resnet50_2-95faca4d.pth")
DEFECTS = (
    "manipulated_front",
    "scratch_head",
    "scratch_neck",
    "thread_side",
    "thread_top",
)


def _gcloud_bin():
    found = shutil.which("gcloud")
    if found:
        return found
    for candidate in (
        Path("/opt/homebrew/share/google-cloud-sdk/bin/gcloud"),
        Path("/usr/local/share/google-cloud-sdk/bin/gcloud"),
        Path.home() / "google-cloud-sdk/bin/gcloud",
    ):
        if candidate.is_file():
            return str(candidate)
    return "gcloud"


def _gcloud_python():
    if (3, 10) <= sys.version_info < (3, 16) and Path(sys.executable).is_file():
        return sys.executable
    for candidate in (
        Path("/opt/homebrew/bin/python3"),
        Path("/usr/local/bin/python3"),
    ):
        if candidate.is_file():
            return str(candidate)
    return ""


def gcloud(*args, read=False, stream=None, timeout=None):
    env = os.environ.copy()
    py = _gcloud_python()
    if py:
        env.setdefault("CLOUDSDK_PYTHON", py)
    config = Path(env.get("CLOUDSDK_CONFIG", Path.home() / ".config/gcloud"))
    adc = Path(
        env.get("GOOGLE_APPLICATION_CREDENTIALS")
        or config / "application_default_credentials.json"
    )
    if adc.is_file():
        env.setdefault("CLOUDSDK_AUTH_CREDENTIAL_FILE_OVERRIDE", str(adc))
    cmd = [_gcloud_bin(), "compute", *args, "--project=" + PROJECT, "--quiet"]
    if read:
        fields = {
            "instances": ("name,zone,status,labels,networkInterfaces,guestAccelerators,"
                          "lastStartTimestamp,lastStopTimestamp,terminationTimestamp"),
            "disks": "name,zone,status,sizeGb",
            "operations": "zone,status,operationType,insertTime,error,targetLink",
        }.get(args[0],"quotas")
        cmd.append(f"--format=json({fields})")
    if stream:
        with subprocess.Popen(
            cmd, env=env, stdout=subprocess.PIPE, text=True, errors="replace"
        ) as proc:
            for line in proc.stdout:
                stream(line.strip())
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, cmd)
        return
    result = subprocess.run(
        cmd, env=env, check=True, capture_output=read, timeout=timeout if timeout is not None else (60 if read else None)
    )
    if read:
        return json.loads(result.stdout)


def quota_status():
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", PROJECT):
        raise ValueError("请检查 VL_GCE_PROJECT")
    try:
        project = gcloud("project-info", "describe", read=True)
        region = gcloud("regions", "describe", REGION, read=True)
    except FileNotFoundError:
        raise ValueError(
            "未找到 gcloud，请安装 Google Cloud CLI 或检查工作台 PATH。"
        ) from None
    except (subprocess.SubprocessError, OSError, ValueError):
        raise ValueError(
            "无法读取 Compute Engine 配额，请检查网络、Google 登录和项目读取权限。"
        ) from None

    def quota(response, metric):
        row = next(
            (r for r in response.get("quotas", []) if r["metric"] == metric), None
        )
        if not row:
            raise ValueError(f"Google 未返回 {metric}，无法判断可用数量。")
        limit, used = int(row["limit"]), int(row["usage"])
        return dict(limit=limit, used=used, free=max(0, limit - used))

    total = quota(project, "GPUS_ALL_REGIONS")
    cards = {k: quota(region, f"NVIDIA_{k}_GPUS") for k in ("T4", "L4")}
    preferred = "T4" if total["free"] and cards["T4"]["free"] else None
    return dict(
        project=PROJECT, region=REGION, total=total, cards=cards, preferred=preferred
    )


def script(index):
    """Export this project's plain Python notebooks, keeping the checked-in files intact."""
    book = ROOT / "notebooks" / f"VisionLab-{BOOKS[index]}.ipynb"
    cells = [
        "".join(c["source"])
        for c in json.loads(book.read_text())["cells"]
        if c["cell_type"] == "code"
    ]
    settings = "RUN_FINAL = AUTO_DOWNLOAD = False\n"
    if index < 2:
        settings += """DATA_DIR = "screw"
import torch
if not torch.cuda.is_available():
    raise RuntimeError("CUDA 不可用，请核对驱动与 PyTorch 版本")
if SEED != 42:
    raise RuntimeError("数据划分种子变化，请重新核对开发集")
"""
    if index == 1:
        settings += 'PADIM_ZIP = "padim_dev.zip"\n'
    steps = [
        f'print("VL_STEP {BOOKS[index]} {i}/{len(cells)-1}",flush=True)\n' + cell
        for i, cell in enumerate(cells[1:], 1)
    ]
    code = "\n\n".join([cells[0], settings, *steps])
    code += (
        f'\nPath(archive).rename("{("padim","patchcore","zxing")[index]}_dev.zip")\n'
    )
    compile(code, str(book), "exec")
    return code


def copy_development(data, dest):
    # Reproduce the notebooks' path-based split. Empty placeholders preserve
    # the index for their shape checks without copying any holdout pixels.
    groups = {"train/good": 320, "test/good": 41}
    groups.update({"test/" + k: None for k in DEFECTS})
    total = 0
    for folder, expected in groups.items():

        def rank(p):
            return hashlib.sha256(
                json.dumps([42, folder + "/" + p.name]).encode()
            ).hexdigest()

        files = sorted((data / folder).glob("*.png"), key=rank)
        if not files or (expected and len(files) != expected):
            raise ValueError(f"请核对 MVTec AD screw 数据目录 {folder}")
        total += len(files)
        for i, file in enumerate(files):
            if not re.fullmatch(r"[0-9]+\.png", file.name):
                raise ValueError("请使用 MVTec AD 原始数字文件名")
            keep = folder == "train/good" or i < len(files) // 2
            paths = [Path(folder) / file.name]
            if expected is None:
                paths.append(
                    Path("ground_truth") / file.parent.name / (file.stem + "_mask.png")
                )
            for rel in paths:
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if keep:
                    src = data / rel
                    if src.resolve() != src or not src.is_file():
                        raise ValueError(f"开发图片缺失或为符号链接 {rel}")
                    shutil.copyfile(src, target)
                else:
                    target.touch()
    if total != 480:
        raise ValueError("原始 screw 目录应有 320 张训练图与 160 张测试图")


def prepare(dest, data, weights):
    cache = dest / "torch/hub/checkpoints"
    cache.mkdir(parents=True)
    for name in WEIGHTS:
        src = weights / name
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"缺少本地 torchvision 权重 {name}")
        with src.open("rb") as f:
            checksum = hashlib.file_digest(f, "sha256").hexdigest()
        if not checksum.startswith(name[-12:-4]):
            raise ValueError(f"权重校验失败 {name}")
        shutil.copyfile(src, cache / name)
    copy_development(data.resolve(), dest / "screw")
    for i, name in enumerate(("padim", "patchcore")):
        (dest / f"{name}.py").write_text(script(i))


def publish(run, archive):
    # Never extract an archive into the project. Only read bounded, named development outputs.
    with zipfile.ZipFile(archive) as z:
        if any(p.startswith(("final_", "operator_")) for p in z.namelist()):
            raise ValueError("仅接收开发包")
        for name in (
            "score_distribution.png",
            "diagnostic_examples.png",
            "diagnostic_curves.png",
            "diagnostic_pairs.png",
        ):
            if name in z.namelist() and z.getinfo(name).file_size <= 8 * 1024 * 1024:
                tracker.log_visual(
                    run,
                    archive.stem + " · " + name,
                    None,
                    z.read(name),
                )
    tracker.event(
        run,
        "开发包已回传",
        detail=archive.name,
        artifact=archive.parent.name + "/" + archive.name,
    )


def validate_target(vm, zone):
    if not re.fullmatch(r"[a-z](?:[-a-z0-9]{0,61}[a-z0-9])?", vm) or zone not in ZONES:
        raise ValueError("请核对实例名和已配置的可用区")


def machine(target, zxing):
    interfaces = target.get("networkInterfaces") or []
    if (
        target.get("status") != "RUNNING"
        or not interfaces
        or any(n.get("accessConfigs") or n.get("ipv6AccessConfigs") for n in interfaces)
        or (target.get("labels") or {}).get("visionlab") != "industrial-dev"
    ):
        raise ValueError("需要已运行、无公网 IP、标有 visionlab=industrial-dev 的实例")
    cards = target.get("guestAccelerators") or []
    if not cards and zxing:
        return "CPU"
    if (len(cards) != 1 or cards[0].get("acceleratorCount") != 1
            or cards[0].get("acceleratorType", "").split("/")[-1] != "nvidia-tesla-t4"):
        raise ValueError("训练需要单张 T4，读码也可使用无 GPU 的云主机")
    return "T4"


def instances():
    try:
        rows = gcloud("instances", "list", read=True)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError("实例查询失败，请检查 gcloud 的网络、登录和项目读取权限。") from None
    result = []
    for row in rows:
        zone = row["zone"].split("/")[-1]
        if zone not in ZONES:
            continue
        try:
            device = machine(row, True)
        except ValueError:
            continue
        result.append(dict(vm=row["name"], zone=zone, device=device))
    return dict(project=PROJECT, instances=result)


def kinds(zxing):
    return ("zxing",) if zxing else ("padim", "patchcore")


def worker_environment(zxing):
    # Test actual capabilities, never infer CUDA support from a directory name.
    common = """set -eu
umask 077
if [ "$(uname -s)" != Linux ] || ! grep -qx 'Google Compute Engine' /sys/class/dmi/id/product_name; then
  echo 'This worker requires Google Compute Engine.' >&2
  exit 1
fi
export TORCH_HOME="$PWD/torch" MPLBACKEND=Agg PIP_NO_INDEX=1
export VL_DB="$PWD/worker.sqlite3" PYTHONNOUSERSITE=1
unset PYTHONPATH
"""
    if zxing:
        devices = 'export CUDA_VISIBLE_DEVICES=""'
        paths = '/opt/visionlab-cpu/bin/python /opt/visionlab/bin/python /opt/conda/bin/python'
        probe = ('import zxingcpp, importlib.metadata as m; '
                 'sys.exit(0 if m.version("zxing-cpp") == "2.3.0" else 1)')
        failure = "ZXing CPU environment required"
    else:
        devices = 'export CUDA_VISIBLE_DEVICES=0'
        paths = ('/opt/visionlab-gpu/bin/python /opt/conda/bin/python /opt/conda/envs/*/bin/python '
                 '/opt/pytorch/bin/python /opt/venv/bin/python /opt/visionlab/bin/python')
        probe = ('import torch, torchvision, scipy; '
                 'sys.exit(0 if torch.cuda.is_available() and "T4" in torch.cuda.get_device_name(0) else 1)')
        failure = "CUDA T4 required"
    check = 'import sys, numpy, PIL, matplotlib; sys.version_info >= (3,11) or sys.exit(1); ' + probe
    return common + f"""{devices}
PY=""
for candidate in {paths} /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$candidate" ] && "$candidate" -c {shlex.quote(check)} >/dev/null 2>&1; then
    PY="$candidate"; break
  fi
done
if [ -z "$PY" ]; then echo '{failure}' >&2; exit 1; fi
"""


def package_worker(bundle, *, zxing, optimize):
    """Ship only reviewed scripts. No model keys, DB, or local experiment output."""
    if zxing:
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "zxing.py").write_text(script(2))
    pkg = bundle / "visionlab"
    if optimize:
        pkg.mkdir()
        (pkg / "__init__.py").touch()
        for name in ("tracker.py", "optimization.py", "recheck.py"):
            shutil.copyfile(Path(__file__).with_name(name), pkg / name)
    lines = [worker_environment(zxing)]
    if not zxing:
        lines.append("""(
  while true; do
    nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits | sed 's/^/VL_GPU /'
    sleep 15
  done
) &
watcher=$!
trap 'kill "$watcher" 2>/dev/null || true' EXIT
""")
    for name in kinds(zxing):
        lines.append(f'"$PY" -u {name}.py')
    if optimize:
        for name in kinds(zxing):
            lines.append(f'echo "VL_STEP {name}-verify 1/2"')
            code = ("from pathlib import Path; from visionlab.optimization import optimize; "
                    f'optimize(Path("{name}_dev.zip"), "remote")')
            lines.append('"$PY" -u -c ' + shlex.quote(code))
            lines.append(f'echo "VL_STEP {name}-verify 2/2"')
    (bundle / "run.sh").write_text("\n".join(lines) + "\n")


def fetch_outputs(vm, flags, bundle, zxing, optimize):
    for kind in kinds(zxing):
        for suffix in (("dev.zip", "analysis.json") if optimize else ("dev.zip",)):
            name = f"{kind}_{suffix}"
            dest = bundle.parent / name
            partial = dest.with_suffix(dest.suffix + ".part")
            try:
                gcloud("scp", f"{vm}:{bundle.name}/{name}", str(partial), *flags)
                partial.replace(dest)
            finally:
                partial.unlink(missing_ok=True)


def remote_run(vm, zone, bundle, *, minutes=30, trace=None, zxing=False,
               optimize=False, collect=False, before_send=None):
    if type(minutes) != int or not 1 <= minutes <= 180:
        raise ValueError("云端作业时长需为 1 到 180 分钟")
    validate_target(vm, zone)
    remote = bundle.name
    if not re.fullmatch("vl[0-9a-f]{32}", remote):
        raise ValueError("无效作业编号")
    zone_flag = "--zone=" + zone
    target = gcloud("instances", "describe", vm, zone_flag, read=True)
    device = machine(target, zxing)
    flags = (zone_flag, "--tunnel-through-iap")
    if collect:
        gcloud("ssh", vm, "--command", f'cd {remote} && test "$(cat exit.code)" = 0', *flags)
        fetch_outputs(vm, flags, bundle, zxing, optimize)
        return
    if trace:
        trace("已核对云端实例", detail=f"{vm} · {zone} · {device} · {remote}")
    packet = Path(shutil.make_archive(str(bundle), "tar", bundle.parent, remote))
    try:
        if before_send:
            before_send()
        gcloud("scp", str(packet), f"{vm}:{remote}.tar", *flags)
    finally:
        packet.unlink(missing_ok=True)
    started = time.monotonic()

    def observe(line):
        step = re.fullmatch(r"VL_STEP ([A-Za-z0-9-]+) (\d+/\d+)", line)
        gpu = re.fullmatch(r"VL_GPU (\d+),\s*(\d+)", line)
        if step or gpu:
            title = (f"{step[1]} · 单元 {step[2]}" if step
                     else f"GPU {gpu[1]}% · 显存 {gpu[2]} MiB")
            trace(title, minutes=round((time.monotonic() - started) / 60, 2), limit=minutes)

    # Remote timeout and the completion marker survive a dropped monitoring channel.
    worker = (f'flock -n -E 75 "$HOME/.visionlab-industrial.lock" '
              f'timeout --signal=TERM --kill-after=10s {minutes}m bash run.sh; '
              'rc=$?; echo "$rc" > exit.tmp; mv exit.tmp exit.code; exit "$rc"')
    launch = (
        f"umask 077; test ! -e {remote} && tar -xf {remote}.tar && "
        f"rm -f {remote}.tar && cd {remote} || exit 1; "
        f"nohup bash -c {shlex.quote(worker)} </dev/null >job.log 2>&1 & "
        'pid=$!; tail --pid="$pid" -n +1 -f job.log; wait "$pid"'
    )
    if before_send:
        before_send()
    gcloud("ssh", vm, "--command", launch, *flags, **({"stream": observe} if trace else {}))
    if trace:
        trace("远端命令结束", minutes=round((time.monotonic() - started) / 60, 2),
              limit=minutes)
    fetch_outputs(vm, flags, bundle, zxing, optimize)


def publish_result(run, archive):
    kind = archive.stem.removesuffix("_dev")
    report = archive.with_name(kind + "_analysis.json")
    if report.stat().st_size > 1024 * 1024:
        raise ValueError("远端结果过大")
    result = json.loads(report.read_text())
    with archive.open("rb") as f:
        checksum = hashlib.file_digest(f, "sha256").hexdigest()
    if (result.get("kind") != kind or result.get("verified") is not True
            or result.get("input_sha256") != checksum
            or not isinstance(result.get("results"), dict)
            or "选定配置" not in result["results"]
            or not isinstance(result.get("params"), list) or len(result["params"]) != 2):
        raise ValueError("云端复算未通过或开发包不匹配")
    tracker.event(run, kind + " · 云端开发集独立复算通过",
                  comparison=result["results"], params=result["params"],
                  artifact=archive.parent.name + "/" + report.name)


def command(args):
    if getattr(args, "instances", False):
        return instances()
    collect = getattr(args, "collect", None)
    if not (args.prepare or args.run_on or args.zxing or collect):
        return quota_status()
    if collect and (args.zxing or args.optimize or not re.fullmatch("vl[0-9a-f]{32}", collect)):
        raise ValueError("请仅指定 --collect 和原作业编号")
    job = collect or getattr(args, "reserved_job", None) or "vl" + uuid.uuid4().hex
    if not re.fullmatch("vl[0-9a-f]{32}", job):
        raise ValueError("作业编号无效")
    out = ROOT / "artifacts" / "industrial" / job
    bundle = out / job
    ticket = out / "cloud.json"
    if collect:
        cfg = json.loads(ticket.read_text())
        if cfg["project"] != PROJECT:
            raise ValueError("请使用原作业的项目")
        run = cfg["run"]
    else:
        run = args.run_id or job
        if not args.prepare and not args.run_on:
            raise ValueError("仅允许云端执行，请指定 --run-on VM 和 --minutes")
        if not args.prepare:
            validate_target(args.run_on, args.zone)
            if type(args.minutes) != int or not 1 <= args.minutes <= 180:
                raise ValueError("请用 --minutes 指定 1 到 180 分钟的作业时限")
        if not args.zxing and not args.data:
            raise ValueError("请用 --data 指定已解压的 screw 目录")
        cfg = dict(project=PROJECT, run=run, vm=args.run_on, zone=args.zone,
                   minutes=args.minutes, zxing=args.zxing, optimize=args.optimize)

    def trace(title, **kw):
        tracker.event(run, title, job=job, **kw)

    try:
        if not collect:
            out.mkdir(parents=True)
            if not args.zxing:
                prepare(bundle, args.data, args.weights)
            package_worker(bundle, zxing=args.zxing, optimize=args.optimize)
            if args.prepare:
                return dict(directory=str(out), run=run, action="prepared")
            ticket.write_text(json.dumps(cfg))
        trace("取回云端结果" if collect else "准备云端作业", detail=job,
              limit=cfg["minutes"], minutes=0)
        remote_run(cfg["vm"], cfg["zone"], bundle, minutes=cfg["minutes"],
                   trace=trace, zxing=cfg["zxing"], optimize=cfg["optimize"],
                   collect=bool(collect), before_send=getattr(args, "before_send", None))
        for kind in kinds(cfg["zxing"]):
            archive = out / f"{kind}_dev.zip"
            publish(run, archive)
            if cfg["optimize"]:
                publish_result(run, archive)
        trace("云端作业已回传", detail=job)
    except Exception as exc:
        if not args.prepare:
            reason = {124: "远端脚本超时", 75: "实例已有作业"}.get(
                getattr(exc, "returncode", None),
                str(exc)[:220] if isinstance(exc, ValueError) else type(exc).__name__)
            trace("云端作业未确认完成", detail=f"{reason} · {job} · 请核对远端状态，未在本机重试")
        raise
    return dict(directory=str(out), run=run, job=job, action="collected" if collect else "ran")
