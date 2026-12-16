"""The processor's clock (150 MHz as made, up to 200) and how fast the panel
is refreshed. Settings changes them; the launcher sets the saved ones at start
and goes back to 150 MHz by itself after two starts that never got to the
menu. Measured on one PicoCalc at the stock voltage (2026-12-16): flash, SD
card, keyboard and Wi-Fi without an error at 150, 180 and 200 MHz."""

import os
import sys

from pico_utils import add_service as _add_service, set_setting as _set_setting
from pico_utils import settings as _settings, speakers_busy as _speakers_busy
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms


MODULE_VERSION = "2026-12-16.1"
MHZ = (150, 160, 170, 180, 190, 200)
DEFAULT = 150
TRY_FILE = "speed_try"  # how many starts did not get to the menu yet
SETTLED_MS = 10000  # the menu up this long: the speed holds
_SPI1_CPSR = 0x40088010  # the panel's SPI clock divider
_PANEL_DMA = 0x5000000C  # the control word of the DMA channel core1 feeds it with
_BUSY = 0x04000000
SD_BAUDRATE = 1320000  # the driver's own
_STARTED = [0]


def _idle():
    # Wait for core1's pause between two frames (5 ms): the panel's clock
    # must not change in the middle of one. Not for ever: nothing is
    # refreshed after tools/stop_refresh.py.
    import time
    from machine import mem32

    start = time.ticks_ms()
    quiet = None
    while time.ticks_diff(time.ticks_ms(), start) < 500:
        if mem32[_PANEL_DMA] & _BUSY:
            quiet = None
        elif quiet is None:
            quiet = time.ticks_us()
        elif time.ticks_diff(time.ticks_us(), quiet) > 400:
            return


def apply(mhz, fast=False):
    """Run at mhz from now on. fast: the panel's SPI too goes by that clock, a
    quarter of it (50 MHz at 200, where the driver has 24): 23 frames a second
    for 12. False while music plays, which is paced by the clock."""
    if mhz not in MHZ or _speakers_busy():
        return False
    try:
        import machine
        from machine import mem32
    except ImportError:
        return False
    _idle()
    if fast:
        mem32[_SPI1_CPSR] = 4
        machine.freq(mhz * 1000000, mhz * 1000000)
    else:
        machine.freq(mhz * 1000000)  # the SPI buses back on their own 48 MHz
        mem32[_SPI1_CPSR] = 2
    try:  # the card's bus has the same source
        import picocalc

        picocalc.sd.sd.init_spi(SD_BAUDRATE)
    except Exception:
        pass
    return True


# ── at start ────────────────────────────────────


def _tries():
    try:
        with open(TRY_FILE) as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def settle():
    """The speed holds: the next start begins counting again."""
    try:
        os.remove(TRY_FILE)
    except OSError:
        pass


def _settled(now, waiting):
    if _ticks_diff(now, _STARTED[0]) < SETTLED_MS:
        return True
    settle()
    sys.modules.pop("speed", None)  # done: Settings loads it again
    return False


def start():
    """The saved speed, at the launcher's start. Says so (a text) when two
    starts in a row stopped before the menu and it went back to 150 MHz."""
    current = _settings()
    mhz, fast = current["mhz"], current["fast_screen"]
    if mhz not in MHZ:
        mhz = DEFAULT
    if mhz == DEFAULT and not fast:
        return ""
    tries = _tries()
    if tries >= 2:
        settle()
        _set_setting("fast_screen", False)
        _set_setting("mhz", DEFAULT)
        return "The last starts at {} MHz did not get here: back to {} MHz.".format(mhz, DEFAULT)
    try:
        with open(TRY_FILE, "w") as f:
            f.write(str(tries + 1))
    except OSError:
        return ""  # no way to notice a bad start: stay as made
    apply(mhz, fast)
    _STARTED[0] = _ticks_ms()
    _add_service(_settled)
    return ""


# ── standard ────────────────────────────────────


def ver():
    print("speed:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Speed --")
    print("apply(mhz, fast=False)  150 to 200 MHz now")
    print("Kept by Settings: Processor, Fast screen")


def h():
    return help()
