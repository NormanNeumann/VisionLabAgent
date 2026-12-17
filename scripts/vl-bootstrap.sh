#!/usr/bin/env bash
# Build the CPU environment on the cloud image only. Never alter the GPU runtime.
set -euo pipefail
[[ $(uname -s) == Linux && $EUID == 0 ]] || { echo "Use a Linux GCE image builder as root" >&2; exit 1; }
grep -qx 'Google Compute Engine' /sys/class/dmi/id/product_name || exit 1
umask 022
cd "$(dirname "$0")/.."
[[ -f requirements-gce.txt ]] || { echo 'Missing requirements-gce.txt' >&2; exit 1; }
export PYTHONNOUSERSITE=1
unset PYTHONPATH
py=${VL_CPU_PYTHON:-python3}
"$py" -c 'import sys; sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,13) else "Python 3.11–3.13 with venv required")'
opts=(--only-binary=:all: --retries 1 --timeout 20)
if [[ -n ${VL_WHEELHOUSE:-} ]]; then
    [[ -d $VL_WHEELHOUSE ]] || exit 1
    opts+=(--no-index --find-links "$VL_WHEELHOUSE")
elif [[ ${VL_ALLOW_PYPI:-0} != 1 ]]; then
    echo 'Set VL_WHEELHOUSE for offline wheels, or VL_ALLOW_PYPI=1 on a connected image builder.' >&2
    exit 2
fi
dest=/opt/visionlab-cpu
"$py" -m venv "$dest"
"$dest/bin/python" -m pip install "${opts[@]}" -r requirements-gce.txt
"$dest/bin/python" -c 'import numpy, scipy, PIL, matplotlib, zxingcpp, sys, importlib.metadata as m; sys.exit(0 if m.version("zxing-cpp")=="2.3.0" else 1)'
echo VL_CPU_READY
