#!/bin/zsh
# Separate from the offline launcher. No root credentials in files or command-line arguments.
set -eu
cd -- "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/google-cloud-sdk/bin:$PATH"
if [[ -z ${VL_CLOUD_SQL_INSTANCE:-} && -s cloudsql.instance.local ]]; then
  export VL_CLOUD_SQL_INSTANCE="$(<cloudsql.instance.local)"
fi
: "${VL_CLOUD_SQL_INSTANCE:?请先将项目:区域:实例写入 cloudsql.instance.local}"
if [[ -n ${VL_DATABASE_URL:-} ]]; then
  print -u2 '请先清除 VL_DATABASE_URL，再连接 Cloud SQL。'
  exit 1
fi
print "Cloud SQL 目标 $VL_CLOUD_SQL_INSTANCE"
if [[ ! -x .venv/bin/python ]]; then
  for interpreter in python3.13 python3.12 python3.11 python3; do
    if command -v "$interpreter" >/dev/null && "$interpreter" -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,13))'; then
      "$interpreter" -m venv .venv
      break
    fi
  done
fi
py=.venv/bin/python
if [[ ! -x "$py" ]]; then
  print -u2 '请先安装 Python 3.11 至 3.13。'
  exit 1
fi
stamp=.venv/visionlab-cloud-requirements
hashes=$(shasum -a 256 requirements.txt requirements-cloudsql.txt)
if [[ ! -f "$stamp" || "$(<"$stamp")" != "$hashes" ]]; then
  "$py" -m pip install -r requirements-cloudsql.txt
  print -r -- "$hashes" > "$stamp"
fi
if [[ -z ${GOOGLE_APPLICATION_CREDENTIALS:-} && ! -s "${CLOUDSDK_CONFIG:-$HOME/.config/gcloud}/application_default_credentials.json" ]]; then
  if ! command -v gcloud >/dev/null; then
    print '需要 Google Cloud CLI 完成本机授权。'
    read "answer?是否通过 Homebrew 安装 gcloud-cli？[y/N] "
    [[ "$answer" == [yY] ]] || exit 1
    brew install --cask gcloud-cli
  fi
  # MySQL uses its own user/password. No IAM database login token is needed.
  print '浏览器授权时，请核对 Google Cloud CLI 并勾选「查看、修改、配置和删除您的 Google Cloud 数据」(cloud-platform)。'
  print '该授权范围适用于此账号有权访问的 Google Cloud 资源。请勿将授权链接、验证码或密码发给他人。'
  if ! gcloud auth application-default login --project="${VL_CLOUD_SQL_INSTANCE%%:*}" \
      --scopes="openid,https://www.googleapis.com/auth/userinfo.email,https://www.googleapis.com/auth/cloud-platform"; then
    print -u2 'Google 本机授权失败。若提示 scope is required but not consented，请重新启动本脚本并勾选 Google Cloud 数据权限。'
    exit 1
  fi
fi
test_cloud_db() {
  VL_CLOUD_SQL_TEST_INSTANCE="$VL_CLOUD_SQL_INSTANCE" "$py" -m pytest -q tests/test_mysql.py -rs
}
case "${1:-serve}" in
  setup|check|import) exec "$py" -m visionlab.cloud_setup "$@" ;;
  test) test_cloud_db; exit 0 ;;
  serve) ;;
  *) print -u2 '可用参数为 setup、check、test、import、serve'; exit 1 ;;
esac
"$py" -m visionlab.cloud_setup ensure
# Test only the dedicated schema under its own account on the first standard launch.
if [[ -z ${VL_CLOUD_SQL_PASSWORD:-} && ${VL_CLOUD_SQL_USER:-visionlab_app} == visionlab_app && ${VL_CLOUD_SQL_DB:-visionlab} == visionlab ]]; then
  verified=.venv/visionlab-cloud-tested
  if [[ ! -s "$verified" || "$(<"$verified")" != "$VL_CLOUD_SQL_INSTANCE" ]]; then
    print '正在验证独立测试库 visionlab_test 的读写、重复导入与并发控制。'
    test_cloud_db
    print -r -- "$VL_CLOUD_SQL_INSTANCE" > "$verified"
  fi
fi
port=${VL_CLOUD_PORT:-8766}
print "云数据库工作台 http://127.0.0.1:$port/ （退出请按 Control+C）"
args=(serve --port "$port")
if [[ ${VL_NO_BROWSER:-0} != 1 ]]; then
  args+=(--open-browser)
fi
exec "$py" -m visionlab "${args[@]}"
