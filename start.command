#!/bin/zsh
# Finder launches .command files in a terminal; keep the database beside the project.
set -eu
cd -- "${0:A:h}"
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
requirements_hash=$(shasum -a 256 requirements.txt)
stamp=.venv/visionlab-requirements
if [[ ! -f "$stamp" || "$(<"$stamp")" != "$requirements_hash" ]]; then
  .venv/bin/python -m pip install -r requirements.txt
  print -r -- "$requirements_hash" > "$stamp"
fi
print '服务启动后，在浏览器打开 http://127.0.0.1:8765/ 。按 Ctrl+C 停止。'
exec .venv/bin/python -m visionlab serve
