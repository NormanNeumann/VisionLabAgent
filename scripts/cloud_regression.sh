#!/usr/bin/env bash
# Disposable MySQL integration tests on Google Cloud Shell. No Cloud SQL or host DB.
set -euo pipefail
[[ ${CLOUD_SHELL:-} == true ]] && grep -qx 'Google Compute Engine' /sys/class/dmi/id/product_name || exit 1
cd "$(dirname "$0")/.."
unset VL_CLOUD_SQL_INSTANCE VL_DATABASE_URL VL_CLOUD_SQL_TEST_INSTANCE VL_TEST_MYSQL
export VL_DB="$PWD/test-monitor.sqlite3"
export VL_LEGACY_DB="$PWD/test-legacy.sqlite3"
py=${1:-python3}
tmp_container=""
cleanup(){
  if [[ -n $tmp_container ]]; then
    docker stop -t 8 "$tmp_container" >/dev/null
    echo VL_TEMP_DB_STOPPED
  fi
}
trap cleanup EXIT
if [[ ${VL_TEMP_MYSQL:-} == 1 ]]; then
    # Bound the pull separately so a registry stall never leaves a running DB.
    if ! docker image inspect mysql:8.4 >/dev/null 2>&1; then
        timeout 180 docker pull mysql:8.4
    fi
    secret=$("$py" -c 'import secrets;print(secrets.token_hex(24))')
    tmp_container=$(MYSQL_ROOT_PASSWORD=$secret docker run --pull=never --rm -d -p 127.0.0.1::3306 \
       -e MYSQL_ROOT_PASSWORD -e MYSQL_DATABASE=visionlab_test -e MYSQL_ROOT_HOST=% mysql:8.4)
    port=$(docker port "$tmp_container" 3306/tcp | awk -F: '/127.0.0.1:/ {print $2}')
    [[ $port =~ ^[0-9]+$ ]] || exit 2
    for i in {1..60}; do
      if docker exec "$tmp_container" mysqladmin ping -h 127.0.0.1 --silent >/dev/null 2>&1;then break;fi
      sleep 1
    done
    export VL_TEST_MYSQL="mysql+pymysql://root:$secret@127.0.0.1:$port/visionlab_test"
fi
"$py" -B -m pytest -q -rs --tb=short -p no:cacheprovider
node --test tests/*.test.cjs
