"""A line about the battery on the card every few minutes, while a key is
waited for: to see how true the percentage is (the keyboard MCU copies the
power chip's estimate) and how long is left. The free memory and the app are
in it too: the last line before a freeze says where it was."""

import gc
import os
import sys
import time

from pico_utils import add_service as _add_service, battery as _battery, clock_synced as _clock_synced
from pico_utils import settings as _settings, screen_is_off as _screen_is_off
from pico_utils import speakers_busy as _speakers_busy
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms


MODULE_VERSION = "2026-12-16.1"
FILE = "/sd/battery.csv"
MAX_BYTES = 65536  # then it becomes battery.old.csv and a new one begins
LOOK_MS = 60000
WRITE_MS = 300000  # also with nothing new
HEAD = "time,up_min,percent,charging,mhz,light,screen_off,free,app\n"
_LAST = [None, None, None]  # ticks of the last look, of the last line, its percent and charging
_APP = [""]  # the app open now (the launcher says)


def app(name):
    _APP[0] = name


def _line(now, level, charging):
    try:
        import machine

        mhz = machine.freq() // 1000000
    except Exception:
        mhz = 0
    return "{},{},{},{},{},{},{},{},{}\n".format(
        int(time.time()) if _clock_synced() else 0,
        now // 60000,
        level,
        1 if charging else 0,
        mhz,
        _settings()["brightness"],
        1 if _screen_is_off() else 0,
        gc.mem_free() if hasattr(gc, "mem_free") else 0,
        _APP[0],
    )


def _service(now, waiting):
    if not waiting or _speakers_busy():  # a game's frame, the music's card
        return True
    if _LAST[0] is not None and 0 <= _ticks_diff(now, _LAST[0]) < LOOK_MS:
        return True
    _LAST[0] = now
    info = _battery()
    if info is None:
        return True
    if info == _LAST[2] and 0 <= _ticks_diff(now, _LAST[1]) < WRITE_MS:
        return True
    _LAST[1], _LAST[2] = now, info
    write(_line(now, info[0], info[1]))
    return True


def write(line):
    try:
        size = os.stat(FILE)[6]
    except OSError:
        size = 0
    if size > MAX_BYTES:
        old = FILE.replace(".csv", ".old.csv")
        try:
            os.remove(old)
        except OSError:
            pass
        os.rename(FILE, old)
        size = 0
    with open(FILE, "a") as f:
        if not size:
            f.write(HEAD)
        f.write(line)


def start():
    """From the launcher: the log goes on as long as there is a card (a
    service that raises is dropped)."""
    _add_service(_service)


# ── how long is left ────────────────────────────


def left(drop=8):
    """Minutes left at the pace of this discharge, from the log: None on
    the charger, or before the battery lost `drop` points."""
    try:
        with open(FILE, "rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 8192))
            lines = f.read().split(b"\n")
    except OSError:
        return None
    first = last = None  # (minutes up, percent)
    for line in lines[1:]:
        parts = line.split(b",")
        try:
            up, level, charging = int(parts[1]), int(parts[2]), int(parts[3])
        except (IndexError, ValueError):
            continue
        # a charge, a higher level (a point or two back up is the estimate
        # wavering) or a new start of the clock: from here
        if charging:
            first = last = None
        elif first is None or up < last[0] or level > last[1] + 2:
            first = last = (up, level)
        else:
            last = (up, level)
    if first is None or first[1] - last[1] < drop:
        return None
    return last[1] * (last[0] - first[0]) // (first[1] - last[1])


# ── standard ────────────────────────────────────


def ver():
    print("batlog:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Battery log --")
    print("/sd/battery.csv, a line every 5 minutes")
    print("left()  Minutes left at this pace, or None")


def h():
    return help()
