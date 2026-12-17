#!/bin/zsh
# Finder launches .command files in a terminal; keep the database beside the project.
set -eu
cd -- "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/google-cloud-sdk/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  for interpreter in python3.13 python3.12 python3.11 python3; do
    if command -v "$interpreter" >/dev/null && "$interpreter" -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,13))'; then
      "$interpreter" -m venv .venv
      break
    fi
  done
fi
if [[ ! -x .venv/bin/python ]]; then
  print -u2 '请先安装 Python 3.11 至 3.13，再打开本文件。'
  exit 1
fi
# Recheck when the project requirements change. A failed install is retried next launch.
requirements_hash=$(shasum -a 256 requirements.txt validation/requirements.txt)
stamp=.venv/visionlab-requirements
if [[ ! -f "$stamp" || "$(<"$stamp")" != "$requirements_hash" ]]; then
  .venv/bin/python -m pip install -r requirements.txt
  print -r -- "$requirements_hash" > "$stamp"
fi
port=${VL_PORT:-8765}
print "研究工作台地址 http://127.0.0.1:${port}/ 。按 Ctrl+C 停止。"
args=(serve --port "$port")
if [[ ${VL_NO_BROWSER:-0} != 1 ]]; then
  args+=(--open-browser)
fi
exec .venv/bin/python -m visionlab "${args[@]}"
