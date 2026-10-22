#!/usr/bin/env bash
# Manage the local v2ray-config-tester server: start, stop, restart, status, logs.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="$DIR/run"
PID_FILE="$RUN_DIR/server.pid"
LOG_FILE="$RUN_DIR/server.log"
ENV_FILE="$RUN_DIR/server.env"

DEFAULT_HOST="127.0.0.1"
DEFAULT_PORT="8000"

red()   { printf '\033[31m%s\033[0m\n' "$1"; }
green() { printf '\033[32m%s\033[0m\n' "$1"; }
dim()   { printf '\033[2m%s\033[0m\n' "$1"; }
bold()  { printf '\033[1m%s\033[0m\n' "$1"; }

usage() {
  bold "v2ray-config-tester - server control"
  dim ""
  cat <<EOF
  ./manage.sh start [--port N] [--host H]   start in the background
  ./manage.sh stop                          stop it
  ./manage.sh restart [--port N]            stop then start
  ./manage.sh status                        show state and health
  ./manage.sh logs [-f]                    show log (or follow with -f)
  ./manage.sh test <uri> [url]              test a config from the terminal

defaults: host ${DEFAULT_HOST}, port ${DEFAULT_PORT}
EOF
}

# A pid file alone is not enough: pids get recycled, so confirm the live
# process is still our server before reporting it as running.
running_pid() {
  [ -f "$PID_FILE" ] || return 1
  local pid
  pid="$(cat "$PID_FILE" 2>/dev/null)"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  if [ -r "/proc/$pid/cmdline" ] && ! tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q "server\.py"; then
    return 1
  fi
  printf '%s\n' "$pid"
}

saved_port() {
  [ -f "$ENV_FILE" ] || return 1
  sed -n 's/^PORT=//p' "$ENV_FILE" | head -1
}

saved_host() {
  [ -f "$ENV_FILE" ] || return 1
  sed -n 's/^HOST=//p' "$ENV_FILE" | head -1
}

human_time() {
  local secs=$1
  if [ "$secs" -lt 60 ]; then printf '%ds' "$secs"
  elif [ "$secs" -lt 3600 ]; then printf '%dm %ds' $((secs / 60)) $((secs % 60))
  else printf '%dh %dm' $((secs / 3600)) $(((secs % 3600) / 60))
  fi
}

do_start() {
  local host="$DEFAULT_HOST" port="$DEFAULT_PORT"
  while [ $# -gt 0 ]; do
    case "$1" in
      --port) port="${2:?--port needs a value}"; shift 2 ;;
      --host) host="${2:?--host needs a value}"; shift 2 ;;
      *) red "unknown option: $1"; usage; exit 1 ;;
    esac
  done

  if pid="$(running_pid)"; then
    red "already running (pid $pid) on port $(saved_port)"
    dim "use './manage.sh restart' to reload the code"
    exit 1
  fi
  [ -f "$PID_FILE" ] && rm -f "$PID_FILE"

  if [ ! -x "$DIR/bin/xray" ]; then
    red "xray core is missing - run ./setup.sh first"
    exit 1
  fi

  mkdir -p "$RUN_DIR"
  cd "$DIR" || exit 1
  nohup python3 server.py --host "$host" --port "$port" > "$LOG_FILE" 2>&1 &
  local pid=$!
  echo "$pid" > "$PID_FILE"
  printf 'HOST=%s\nPORT=%s\n' "$host" "$port" > "$ENV_FILE"

  # Give it a moment, then confirm it really came up.
  sleep 1.5
  if ! kill -0 "$pid" 2>/dev/null; then
    red "server failed to start:"
    tail -n 5 "$LOG_FILE" | sed 's/^/  /'
    rm -f "$PID_FILE"
    exit 1
  fi

  local shown="$host"
  [ "$host" = "0.0.0.0" ] && shown="127.0.0.1"
  green "started (pid $pid) -> http://${shown}:${port}"
  dim "logs: ./manage.sh logs -f"
}

do_stop() {
  if ! pid="$(running_pid)"; then
    dim "not running"
    rm -f "$PID_FILE"
    return 0
  fi

  kill "$pid" 2>/dev/null
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.3
  done

  if kill -0 "$pid" 2>/dev/null; then
    dim "did not stop on SIGTERM, sending SIGKILL"
    kill -9 "$pid" 2>/dev/null
    sleep 0.3
  fi

  rm -f "$PID_FILE"
  green "stopped"
}

do_restart() {
  do_stop
  sleep 0.4
  do_start "$@"
}

do_status() {
  if ! pid="$(running_pid)"; then
    bold "server    stopped"
    # It may have been started by hand, which leaves no pid file behind.
    local orphan_port orphan_health
    orphan_port="$(saved_port)" || orphan_port="$DEFAULT_PORT"
    if orphan_health="$(curl -s --max-time 3 "http://127.0.0.1:${orphan_port}/api/health" 2>/dev/null)" \
       && printf '%s' "$orphan_health" | grep -q '"ok": *true'; then
      red   "note      something is already serving port ${orphan_port}"
      dim   "          it was not started by this script, so stop it yourself"
      dim   "          then run ./manage.sh start"
    fi
    dim "start it with ./manage.sh start"
    return 1
  fi

  local host port
  host="$(saved_host)" || host="$DEFAULT_HOST"
  port="$(saved_port)" || port="$DEFAULT_PORT"
  local shown="$host"
  [ "$host" = "0.0.0.0" ] && shown="127.0.0.1"

  # ps gives elapsed seconds directly; parsing field 22 of /proc/<pid>/stat
  # breaks because the comm field can contain spaces.
  local uptime
  uptime="$(ps -o etimes= -p "$pid" 2>/dev/null | tr -d ' ')"
  if [ -n "$uptime" ] && [ "$uptime" -eq "$uptime" ] 2>/dev/null; then
    uptime="$(human_time "$uptime")"
  else
    uptime="unknown"
  fi

  bold "server    running (pid $pid)"
  printf 'url       http://%s:%s\n' "$shown" "$port"
  printf 'host      %s\n' "$host"
  printf 'uptime    %s\n' "$uptime"
  printf 'log       %s\n' "$LOG_FILE"

  if [ -x "$DIR/bin/xray" ]; then
    printf 'xray      %s\n' "$("$DIR/bin/xray" version 2>/dev/null | head -1)"
  else
    printf 'xray      %s\n' "missing - run ./setup.sh"
  fi

  local health
  if health="$(curl -s --max-time 4 "http://127.0.0.1:${port}/api/health" 2>/dev/null)"; then
    if printf '%s' "$health" | grep -q '"ok": *true'; then
      if printf '%s' "$health" | grep -q '"xray": *true'; then
        green "health    ok - ready to test"
      else
        red   "health    reachable, but xray is missing"
      fi
    else
      red "health    unexpected reply: $health"
    fi
  else
    red "health    no response on port $port (process alive but not serving)"
  fi

  local page
  if page="$(curl -s -o /dev/null -w '%{http_code}' --max-time 4 "http://127.0.0.1:${port}/" 2>/dev/null)"; then
    printf 'page      HTTP %s\n' "$page"
  fi
}

do_logs() {
  if [ ! -f "$LOG_FILE" ]; then
    dim "no log yet - start the server first"
    return 0
  fi
  if [ "${1:-}" = "-f" ]; then
    tail -n 40 -f "$LOG_FILE"
  else
    tail -n 40 "$LOG_FILE"
  fi
}

do_test() {
  local uri="${1:-}" url="${2:-}"
  if [ -z "$uri" ]; then
    red "usage: ./manage.sh test <uri> [url]"
    return 1
  fi
  cd "$DIR" || exit 1
  python3 - "$uri" "$url" <<'PY'
import json, sys
import tester

uri, url = sys.argv[1], sys.argv[2]
result = tester.test_config(uri, url or None)
mark = "OK  " if result.ok else "FAIL"
print(f"{mark} {result.scheme or '?'}  {result.address}:{result.port}  "
      f"{result.remark or '(unnamed)'}")
print(f"     {result.message}")
if result.time_total is not None:
    print(f"     time {result.time_total}s   exit ip {result.exit_ip or '-'}")
sys.exit(0 if result.ok else 1)
PY
}

command="${1:-status}"
[ $# -gt 0 ] && shift

case "$command" in
  start)   do_start "$@" ;;
  stop)    do_stop ;;
  restart) do_restart "$@" ;;
  status)  do_status ;;
  logs)    do_logs "$@" ;;
  test)    do_test "$@" ;;
  -h|--help|help) usage ;;
  *) red "unknown command: $command"; usage; exit 1 ;;
esac
