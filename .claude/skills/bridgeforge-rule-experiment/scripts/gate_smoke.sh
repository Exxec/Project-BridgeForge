#!/usr/bin/env bash
# One gated smoke boot for a rule experiment. Run it on the machine whose desktop runs the game (Test1), in the background.
#   gate_smoke.sh REPO RIG LOG_NAME IDLE_CHECK_CMD [TIMEOUT_SECONDS]
# REPO is the checkout holding the rig and .venv; RIG is relative to it ("In operation/_rig-0985a"); IDLE_CHECK_CMD is the
# live-run skill's idle-check.cmd (prints "idle seconds: N" and "game or java: N").
# Checks the pause flag and waits for 10 idle minutes with no game or java running, for at most 24 minutes, then launches
# exactly one direct boot with FR + Prepatcher (owner rules). It never retries: a failed run is diagnosed, not re-run blind.
# Exit: 0 launched (read "smoke exit="), 3 never idle, 4 paused, 5 the pause flag could not be read (nothing is launched).
set -u
REPO="$1"; RIG="$2"; LOG="$3"; IDLE="$4"; TIMEOUT="${5:-400}"
for attempt in $(seq 1 24); do
  status=$(cd "$REPO" && .venv/Scripts/python.exe -B -m bridgeforge live status 2>&1 | tr -d '\r' | tail -1)
  case "$status" in PAUSED*) echo "$(date +%T) PAUSED: not launched"; exit 4;;
    "not paused") ;;
    *) echo "$(date +%T) live status gave no answer, not launched: ${status:-(nothing)}"; exit 5;; esac
  out=$(cmd //c "$(cygpath -w "$IDLE")" | tr -d '\r')
  idle=$(printf '%s\n' "$out" | sed -n 's/^idle seconds: \([0-9]*\).*/\1/p')
  java=$(printf '%s\n' "$out" | sed -n 's/^game or java: \([0-9]*\).*/\1/p')
  echo "$(date +%T) check $attempt: idle=${idle:-?} java=${java:-?} status=$status"
  if [ "${idle:-0}" -ge 600 ] && [ "${java:-1}" = "0" ]; then
    echo "GATE PASS: launching $LOG"
    # --direct: the harness's Play click does not get past the Fast Rendering launcher (99.4, 2026-12-07).
    cd "$REPO" && PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -B -m bridgeforge probe-group smoke --bat run-j25-frpp.bat \
      --rig "$RIG" --log-name "$LOG" --timeout "$TIMEOUT" --direct --client-top -200 2>&1
    echo "smoke exit=$?"
    exit 0
  fi
  sleep 60
done
echo "GATE FAIL: not idle within the window"
exit 3
