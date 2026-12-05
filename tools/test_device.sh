#!/bin/sh
# Run the host tests on the PicoCalc, one test file at a time.
# The device compiles a script completely in RAM: the one 110 KB test file the
# suite used to be failed there with MemoryError, so it is split by area and
# each area runs alone. A run concatenates tools/stop_refresh.py, harness.py
# and one tests/test_*.py into one script, sent with `mpremote resume run` (the
# area file's `from harness import *` finds no module on the device and goes on
# with the harness text in front of it). In that script tools/stop_refresh.py
# comes first, then harness.py and the area file, each after one blank line:
# line numbers in a traceback count from stop_refresh.py, and this tool prints,
# per file, what to subtract to get the harness or the area file line. The
# imports in a test file load the modules on the device's flash, not this
# working copy: run tools/deploy.sh first.
# The device is reset before each file: runs share the REPL's globals and
# heap, so the second file re-ran the first one's tests and the later ones
# failed with MemoryError (2026-10-07). Never a soft reset: one leaves the
# stock terminal and stalled the next mpremote connection.
#   tools/test_device.sh [tests/test_core.py ...]   (default: every tests/test_*.py)
#   PICOCALC_PORT=/dev/cu.usbmodem... tools/test_device.sh   (default: mpremote picks)
# The exit status is 1 if mpremote fails or a run does not end with "0 failed".
root=$(cd "$(dirname "$0")/.." && pwd) || exit 1
if [ $# -eq 0 ]; then
  set -- "$root"/tests/test_*.py
fi
script=$(mktemp "${TMPDIR:-/tmp}/picocalc_test.XXXXXX") || exit 1
trap 'mp exec "import machine; machine.reset()" >/dev/null 2>&1 || true; exit 1' HUP INT TERM
mp() {
  mpremote ${PICOCALC_PORT:+connect "$PICOCALC_PORT"} resume "$@"
}
fresh() {
  # reset, then wait for the device to answer again (boot, launcher, Wi-Fi)
  mp exec "import machine; machine.reset()" >/dev/null 2>&1
  sleep 8
  tries=0
  until mp exec "print('up')" 2>/dev/null | grep -q up; do
    tries=$((tries + 1))
    [ $tries -ge 10 ] && return 1
    sleep 3
  done
}
# Output streams as it comes (a hang shows where it stopped); with GNU
# timeout installed a file gets TEST_TIMEOUT seconds (default 300).
log=$(mktemp "${TMPDIR:-/tmp}/picocalc_test_log.XXXXXX") || exit 1
trap 'rm -f "$script" "$log"' EXIT
limit=
command -v timeout >/dev/null 2>&1 && limit="timeout ${TEST_TIMEOUT:-300}"
status=0
for file in "$@"; do
  echo "== ${file##*/}"
  # The panel refresh stops first, once, while core1 is mid-frame (as
  # tools/deploy.sh does): the tests write the flash a lot, and three test
  # runs hung the device on 2026-10-11/12 with core1 refreshing (or being
  # reset around every write); the reset before the next file restores it,
  # the one after the loop restores it after the last file.
  { cat "$root/tools/stop_refresh.py"; echo; cat "$root/tests/harness.py"; echo; cat "$file"; } > "$script" || { status=1; continue; }
  h=$(( $(wc -l < "$root/tools/stop_refresh.py") + 1 ))
  a=$(( $(cat "$root/tools/stop_refresh.py" "$root/tests/harness.py" | wc -l) + 2 ))
  echo "(harness line = traceback line - $h;  ${file##*/} line = traceback line - $a)"
  fresh || { echo "device not answering after a reset"; status=1; break; }
  # shellcheck disable=SC2086
  $limit mpremote ${PICOCALC_PORT:+connect "$PICOCALC_PORT"} resume run "$script" 2>&1 | tee "$log"
  case $(cat "$log") in
    *" tests, 0 failed"*) ;;
    *) status=1; echo "(no clean summary: failed, cut or hung)" ;;
  esac
done
# The last run leaves core1 in reset (stop_refresh.py): without a reset the
# panel keeps its stale frame and the device looks hung. As tools/deploy.sh
# does; the USB link drops on reset.
mp exec "import machine; machine.reset()" >/dev/null 2>&1 || true
exit $status
