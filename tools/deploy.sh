#!/bin/sh
# Copy the toolkit to the PicoCalc over USB, then restart it.
# Modules go as .mpy, compiled here by mpy-cross for the device's bytecode
# version and architecture: the device loads them 5-11x faster than it
# compiles a .py (rss_news 692 -> 64 ms, measured 2026-10-11) and skips the
# compiler's heap peak. Kept as source: main.py (run as a file), go.py (it
# says when the .mpy files don't suit the firmware) and default_style.py (the
# power-on hook the firmware's boot.py imports: it stays readable and loads
# whatever MicroPython comes next). These three are parsed here (mpy-cross, or
# python3): one that does not compile stops the deploy before anything is sent
# (a default_style.py that does not compile stops boot.py before screen and
# keyboard exist). A .py next to a .mpy of the same name wins on import, so
# the device's copy of the other kind is removed.
# The panel refresh runs on core1 from code in flash while files are written,
# and the driver never lets MicroPython pause core1 for flash writes: a copy
# hung the device once (2026-10-06). So the refresh stops first (at a safe
# point of core1's loop, see below), and the reset afterwards brings
# everything back.
#   tools/deploy.sh [file.py ...]        (default: every .py in the repo root)
#   tools/deploy.sh --py [file.py ...]   sources only, no mpy-cross
#   PICOCALC_PORT=/dev/cu.usbmodem... tools/deploy.sh   (default: mpremote picks)
set -e
cd "$(dirname "$0")/.."
mp() {
  if [ -n "$PICOCALC_PORT" ]; then
    mpremote connect "$PICOCALC_PORT" resume "$@"
  else
    mpremote resume "$@"
  fi
}
source_only=
if [ "$1" = "--py" ]; then
  source_only=1
  shift
fi
if [ $# -gt 0 ]; then
  files="$*"
else
  files=$(ls ./*.py)
fi

# The device's .mpy version (major.minor) and architecture, from
# sys.implementation._mpy: bits 0-7 major, 8-9 minor, 10+ architecture.
arch=
if [ -z "$source_only" ]; then
  if ! command -v mpy-cross >/dev/null 2>&1; then
    echo "mpy-cross not found (brew install micropython): sending sources"
    source_only=1
  else
    # Not in a pipe: a failed query must stop the deploy, not turn it into
    # one of sources that removes the device's .mpy files.
    out=$(mp exec "import sys; print(sys.implementation._mpy)") || {
      echo "could not read the device's mpy version (nothing sent)"
      exit 1
    }
    code=$(printf '%s\n' "$out" | tail -n 1 | tr -d '\r')
    case "$code" in
      "" | *[!0-9]*)
        echo "could not read the device's mpy version (nothing sent)"
        exit 1
        ;;
    esac
    want="$((code & 255)).$(((code >> 8) & 3))"
    have=$(mpy-cross --version | sed -n 's/.*mpy v\([0-9.]*\).*/\1/p')
    case $((code >> 10)) in
      5) arch=armv7m ;;
      6) arch=armv7em ;;
      7) arch=armv7emsp ;;
      8) arch=armv7emdp ;;
      4) arch=armv6m ;;
      *) arch= ;;
    esac
    if [ "$want" != "$have" ] || [ -z "$arch" ]; then
      echo "device wants mpy v$want ($arch), mpy-cross makes v$have: sending sources"
      source_only=1
    fi
  fi
fi

build=$(mktemp -d "${TMPDIR:-/tmp}/picocalc_build.XXXXXX")
trap 'rm -rf "$build"' EXIT
sent=
moves=
stale=
for file in $files; do
  name=$(basename "$file" .py)
  case "$name" in
    "" | [0-9]* | *[!A-Za-z0-9_]*)
      echo "not a module name: $file (nothing sent)"
      exit 1
      ;;
  esac
  case "$name" in
    main | go | default_style)
      keep=1
      # parsed here: nothing else compiles them before the device (see above)
      if command -v mpy-cross >/dev/null 2>&1; then
        mpy-cross -o "$build/$name.check.mpy" "$file"
      elif command -v python3 >/dev/null 2>&1; then
        python3 -c "import sys; compile(open(sys.argv[1], 'rb').read(), sys.argv[1], 'exec')" "$file"
      fi || {
        echo "$file does not compile (nothing sent)"
        exit 1
      }
      ;;
    *) keep=$source_only ;;
  esac
  # Each file lands as name.part and is renamed once every copy is through:
  # a copy cut short leaves the old module whole (a truncated .mpy made the
  # import spin forever in C, at every power-on).
  if [ -n "$keep" ]; then
    cp "$file" "$build/$name.py.part"
    sent="$sent $build/$name.py.part"
    moves="$moves ('$name.py.part', '$name.py'),"
    stale="$stale '$name.mpy',"
  else
    mpy-cross -march="$arch" -o "$build/$name.mpy.part" "$file"
    sent="$sent $build/$name.mpy.part"
    moves="$moves ('$name.mpy.part', '$name.mpy'),"
    stale="$stale '$name.py',"
  fi
done

# Stop the refresh while core1 pushes a frame (the panel's DMA busy): reset
# during its sleep between frames it can keep the pico-sdk alarm pool's spin
# lock, and core0 then hangs for good on it. The only core1 reset left: the
# toolkit itself never stops the refresh (CLAUDE.md, resets hung the device).
mp exec "
import picocalc
from machine import mem32
ctrl = 0
for ch in range(16):
    if mem32[0x50000004 + ch * 64] == 0x40088008:
        ctrl = 0x5000000C + ch * 64
n = 0
while ctrl and not mem32[ctrl] & 0x04000000 and n < 20000:
    n += 1
picocalc.display.stopRefresh()
"
# From here a failure (a copy cut short) still resets the device: the
# refresh is stopped, and the old modules are whole until the renames.
trap 'mp exec "import machine; machine.reset()" >/dev/null 2>&1 || true; rm -rf "$build"' EXIT
# shellcheck disable=SC2086
mp cp $sent :
mp exec "
import os
for part, name in [$moves]:
    os.rename(part, name)  # littlefs replaces the old file in one step
for n in [$stale]:
    try:
        os.remove(n)
    except OSError:
        pass
"
trap 'rm -rf "$build"' EXIT
mp exec "import machine; machine.reset()" || true  # the USB link drops on reset
echo "deployed:$(for f in $sent; do printf ' %s' "$(basename "$f" .part)"; done)"
