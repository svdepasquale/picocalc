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
# How many starts did not get to the menu yet: on the card when there is one,
# a flash write at each start is what the official firmware can hang on.
TRY_FILES = ("/sd/speed_try", "speed_try")
SETTLED_MS = 10000  # the menu up this long: the speed holds
_SPI1 = 0x40088000  # the panel's SPI: CR0, CR1 at 4, the data register at 8, CPSR at 16
_DMA = 0x50000000  # 16 channels, 64 bytes each: where it writes at 4, its control word at 12
_BUSY = 0x04000000
SD_BAUDRATE = 1320000  # the driver's own
_STARTED = [0]


def _idle():
    # Wait for core1's pause between two frames (5 ms): the panel's clock
    # must not change in the middle of one. Not for ever: nothing is
    # refreshed after tools/stop_refresh.py. The driver takes another DMA
    # channel after a soft reset: the one that writes to the panel is it.
    import time
    from machine import mem32

    control = None
    for channel in range(16):
        if mem32[_DMA + channel * 64 + 4] == _SPI1 + 8:
            control = _DMA + channel * 64 + 12
    if control is None:
        return
    start = time.ticks_ms()
    quiet = None
    while time.ticks_diff(time.ticks_ms(), start) < 500:
        if mem32[control] & _BUSY:
            quiet = None
        elif quiet is None:
            quiet = time.ticks_us()
        elif time.ticks_diff(time.ticks_us(), quiet) > 400:
            return


def _divide(mem32, by):
    # The panel's SPI at its source divided by `by` (even), with it off
    # meanwhile. The second divider (CR0's high byte) goes to none: a driver
    # started again at 200 MHz left one there.
    mem32[_SPI1 + 4] = mem32[_SPI1 + 4] & ~2
    mem32[_SPI1 + 16] = by
    mem32[_SPI1] = mem32[_SPI1] & 0xFF
    mem32[_SPI1 + 4] = mem32[_SPI1 + 4] | 2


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
        _divide(mem32, 4)
        machine.freq(mhz * 1000000, mhz * 1000000)
    else:
        machine.freq(mhz * 1000000)  # the SPI buses back on their own 48 MHz
        _divide(mem32, 2)
    try:  # the card's bus has the same source
        import picocalc

        picocalc.sd.sd.init_spi(SD_BAUDRATE)
    except Exception:
        pass
    return True


# ── at start ────────────────────────────────────


def _tries():
    most = 0
    for path in TRY_FILES:
        try:
            with open(path) as f:
                most = max(most, int(f.read()))
        except (OSError, ValueError):
            pass
    return most


def _count(tries):
    for path in TRY_FILES:
        try:
            with open(path, "w") as f:
                f.write(str(tries))
            return True
        except OSError:
            pass
    return False


def settle():
    """The speed holds: the next start begins counting again."""
    for path in TRY_FILES:
        try:
            os.remove(path)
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
    if not _count(tries + 1):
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
    print("Settings keeps it: Speed, f for the screen")


def h():
    return help()
