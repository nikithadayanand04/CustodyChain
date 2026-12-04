#!/usr/bin/env bash
# No-Docker fallback: runs MySQL 8.0 and a 3-member MongoDB replica set (rs0)
# as plain processes with data under .localdb/. Usage: local_db.sh start|stop|status
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$ROOT/.localdb"
MYSQLD="${MYSQLD:-$(command -v mysqld || echo /opt/homebrew/opt/mysql@8.0/bin/mysqld)}"
MONGOD="${MONGOD:-$( [ -x "$DATA/mongodb/bin/mongod" ] && echo "$DATA/mongodb/bin/mongod" || command -v mongod )}"
MYSQL_PORT="${MYSQL_PORT:-3307}"
MONGO_PORTS=(27031 27032 27033)
KEYFILE="$DATA/mongo-keyfile"

start_mysql() {
  mkdir -p "$DATA"
  if [ ! -d "$DATA/mysql" ]; then
    echo "Initialising MySQL data directory..."
    "$MYSQLD" --initialize-insecure --datadir="$DATA/mysql" >/dev/null 2>&1
  fi
  if [ -f "$DATA/mysqld.pid" ] && kill -0 "$(cat "$DATA/mysqld.pid")" 2>/dev/null; then
    echo "MySQL already running on :$MYSQL_PORT"; return
  fi
  "$MYSQLD" --datadir="$DATA/mysql" --port="$MYSQL_PORT" --bind-address=127.0.0.1 \
    --socket=/tmp/custodychain-mysql.sock --mysqlx=OFF --pid-file="$DATA/mysqld.pid" \
    --log-error="$DATA/mysqld.err" --innodb-buffer-pool-size=128M --max-connections=300 \
    --performance-schema=ON --log-bin-trust-function-creators=1 >/dev/null 2>&1 &
  echo "MySQL starting on :$MYSQL_PORT"
}

start_mongo() {
  if [ ! -f "$KEYFILE" ]; then
    openssl rand -base64 756 > "$KEYFILE"; chmod 400 "$KEYFILE"
  fi
  local i=1
  for p in "${MONGO_PORTS[@]}"; do
    mkdir -p "$DATA/mongo$i"
    if [ -s "$DATA/mongo$i/mongod.lock" ] && kill -0 "$(cat "$DATA/mongo$i/mongod.lock")" 2>/dev/null; then
      echo "mongod $i already running on :$p"
    else
      "$MONGOD" --replSet rs0 --keyFile "$KEYFILE" --port "$p" --bind_ip 127.0.0.1 \
        --dbpath "$DATA/mongo$i" --logpath "$DATA/mongo$i/mongod.log" --fork \
        --wiredTigerCacheSizeGB 0.25 >/dev/null
      echo "mongod $i started on :$p"
    fi
    i=$((i+1))
  done
}

stop_all() {
  if [ -f "$DATA/mysqld.pid" ]; then kill "$(cat "$DATA/mysqld.pid")" 2>/dev/null || true; fi
  local i=1
  for p in "${MONGO_PORTS[@]}"; do
    kill_mongod "$i"
    i=$((i+1))
  done
  echo "Stopped."
}

kill_mongod() {  # clean shutdown via SIGTERM (mongod --shutdown only exists on Linux)
  local lock="$DATA/mongo$1/mongod.lock" pid
  [ -s "$lock" ] || return 0
  pid="$(tr -d '[:space:]' < "$lock")"
  kill "$pid" 2>/dev/null || return 0
  for _ in $(seq 1 90); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
}

stop_node() {  # used by the failover demo: stop one mongod by port
  local p="$1" i=1
  for q in "${MONGO_PORTS[@]}"; do
    if [ "$q" = "$p" ]; then kill_mongod "$i"; echo "Stopped mongod on :$p"; fi
    i=$((i+1))
  done
}

case "${1:-}" in
  start) start_mysql; start_mongo ;;
  stop) stop_all ;;
  stop-node) stop_node "$2" ;;
  start-node) start_mongo ;;
  status)
    pgrep -fl "mysqld.*$MYSQL_PORT" || echo "mysqld not running"
    pgrep -fl "mongod --replSet rs0" || echo "mongod not running" ;;
  *) echo "usage: $0 start|stop|status|stop-node PORT|start-node"; exit 1 ;;
esac
