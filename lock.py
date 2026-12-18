"""Lock: a PIN at power-on and each time the screen comes back from off, as on
a phone. Off until one is set (Settings, PIN lock). It is for whoever picks
the PicoCalc up: a USB cable reaches the files, the PIN's hash among them,
whatever the screen says.

pico_utils calls the guard from its key waits (_GUARD): while the lock is on
the screen every key comes here, the app that waits for one goes on waiting,
and the services, the music and the countdown go on."""

import gc
import sys

import gfx
import pico_utils as _pu
from pico_utils import clean as _clean, drawn as _drawn, notice as _notice
from pico_utils import clock_synced as _clock_synced, local_time as _local_time
from pico_utils import read_line as _read_line, screen_header as _screen_header
from pico_utils import set_setting as _set_setting, settings as _settings, sleep_ms as _sleep_ms
from pico_utils import ticks_add as _ticks_add, ticks_diff as _ticks_diff, ticks_ms as _ticks_ms
from pico_utils import BCYAN, BLACK, BRED, BWHITE, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-18.1"
SHORTEST = 4
LONGEST = 8
TRIES = 5  # wrong ones before a wait, which doubles each time after
WAIT_S = 30
LONGEST_WAIT_S = 960
ROUNDS = 1000
COLD_START_MS = 20000  # the launcher is up 2.5 s after power-on
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


# ── the PIN ─────────────────────────────────────


def _digest(pin, salt):
    import binascii
    import hashlib

    data = (salt + pin).encode()
    for _ in range(ROUNDS):
        data = hashlib.sha256(data).digest()
    return binascii.hexlify(data).decode()


def sealed(pin):
    """What settings.json keeps for a PIN: "length:salt:hash". The length is
    there because the last digit is the Enter."""
    import binascii
    import os

    salt = binascii.hexlify(os.urandom(8)).decode()
    return "{}:{}:{}".format(len(pin), salt, _digest(pin, salt))


def _parts(text):
    # (length, salt, hash), None for what is no sealed PIN
    parts = text.split(":")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[2]:
        return None
    return int(parts[0]), parts[1], parts[2]


def right(pin, text):
    """True when pin is the one sealed in text."""
    parts = _parts(text)
    return parts is not None and _digest(pin, parts[1]) == parts[2]


# ── the guard ───────────────────────────────────

_PIECE = 3200  # the picture under the lock is kept in pieces, 20 rows each:
_PICTURE = 51200  # there is seldom room for all of it in one
_SPARE = 24576  # left free under the lock: the services, the alarm and its beep go on


class Guard:
    """What pico_utils talks to: shown says whether the lock has the keys."""

    def __init__(self):
        self.shown = False
        self.typed = ""
        self.wrong = 0
        self.until = None  # ticks until which no digit is taken
        self.said = ""
        self.kept = None  # [(where, bytes)] of the picture under the lock
        self.lost = False  # no memory to keep the picture
        self.gone = False  # the same, until pico_utils.picture_lost() is asked
        self.drawn_at = None

    # what pico_utils calls

    def show(self, keep=True):
        """The lock on the screen, over whatever is there (put back after the
        PIN unless keep is False). From here on it has the keys, also when it
        could not be drawn."""
        if self.shown:
            return
        self.shown = True
        self.typed = ""
        self.said = ""
        try:
            if keep:
                self._keep()
            else:
                self.kept, self.lost = None, False
            gfx.fill_rect(0, 0, gfx.WIDTH, gfx.HEIGHT, BLACK)
            self._clock()
            self._row()
        except Exception:
            pass

    def hide(self):
        """The picture back, the keys to the app again (the screen went off:
        what is under the lock goes on, and show() comes before the light)."""
        if not self.shown:
            return
        raw = gfx._RAW[0]
        if raw is not None:
            for at, piece in self.kept or ():
                raw[at : at + len(piece)] = piece
        if self.lost:
            gfx.fill_rect(0, 0, gfx.WIDTH, gfx.HEIGHT, BLACK)
            gfx.center("Unlocked. Memory was too short to keep the", 148, GREY)
            gfx.center("picture: the app goes on with the next key.", 160, GREY)
        self.kept = None
        self.shown = False

    def key(self, byte):
        """A key's byte while the lock is shown."""
        if self._waits():
            return
        if 48 <= byte <= 57:
            self.said = ""
            self.typed += chr(byte)
            parts = _parts(_settings()["pin"])
            if parts is None or len(self.typed) >= parts[0]:
                self._try()
                return
        elif byte in (8, 127):
            self.typed = self.typed[:-1]
        elif byte == 27:
            self.typed = ""
        else:
            return
        self._row()

    def tick(self, now):
        """About four times a second: the clock and the wait's seconds."""
        if self.until is not None and not self._waits():
            self.until = None
            self.said = ""
            self._row()
        if self.until is not None:
            self._row()
        if self.drawn_at != self._minute():
            self._clock()

    # the rest

    def _try(self):
        typed, self.typed = self.typed, ""
        self._row(len(typed))  # the last dot, before the hash's moment
        if _parts(_settings()["pin"]) is None or right(typed, _settings()["pin"]):
            self.wrong = 0
            self.hide()
            return
        self.wrong += 1
        self.said = "Wrong PIN"
        if self.wrong >= TRIES:
            wait = min(LONGEST_WAIT_S, WAIT_S << min(5, self.wrong - TRIES))
            self.until = _ticks_add(_ticks_ms(), wait * 1000)
        self._row()

    def _waits(self):
        # more than the longest wait: the ticks have wrapped since (6 days)
        return self.until is not None and 0 < _ticks_diff(self.until, _ticks_ms()) <= LONGEST_WAIT_S * 1000

    def _keep(self):
        raw = gfx._RAW[0]
        self.kept, self.lost = None, False
        if raw is None:
            return
        gc.collect()
        kept = []
        try:
            for at in range(0, _PICTURE, _PIECE):
                kept.append((at, bytes(raw[at : at + _PIECE])))
            if hasattr(gc, "mem_free") and gc.mem_free() < _SPARE:
                raise MemoryError
            self.kept = kept
        except MemoryError:
            self.lost = self.gone = True
            kept = None
            gc.collect()

    def _minute(self):
        return _local_time()[4] if _clock_synced() else None

    def _clock(self):
        self.drawn_at = self._minute()
        gfx.fill_rect(0, 0, gfx.WIDTH, 180, BLACK)
        gfx.status(gfx.WIDTH - 8, 6, False)
        if self.drawn_at is not None:
            t = _local_time()
            gfx.digits("{:02d}:{:02d}".format(t[3], t[4]), 80, 56, BWHITE, True)
            gfx.center("{} {} {}".format(_DAYS[t[6]], t[2], _MONTHS[t[1] - 1]), 130, WHITE)
        else:
            gfx.title("PicoCalc", 96, 72, BWHITE, 2)
        clock = sys.modules.get("clock_ntp")
        line = clock.countdown_line() if clock is not None else ""
        if not line and _pu.speakers_busy():
            line = "\u25ba " + _clean(sys.modules["music"].playing())
        gfx.center(line[:48], 150, BYELLOW)

    def _row(self, count=None):
        # The padlock, a dot per digit, a line of words
        import icons

        parts = _parts(_settings()["pin"])
        length = parts[0] if parts else SHORTEST
        count = len(self.typed) if count is None else count
        waits = self._waits()
        color = BRED if self.said or waits else BCYAN
        y = 196
        gfx.fill_rect(20, y, 280, 74, BLACK)
        gfx.icon(icons.LOCK, 148, y, color)
        x = 160 - length * 12
        for i in range(length):
            gfx.card(x + i * 24 + 5, y + 32, 14, 14, color if i < count else GREY)
            if i >= count:
                gfx.card(x + i * 24 + 6, y + 33, 12, 12, BLACK)
        words = "Enter your PIN"
        if waits:
            words = "Wrong PIN: again in {} s".format(_ticks_diff(self.until, _ticks_ms()) // 1000 + 1)
        elif self.said:
            words = self.said
        gfx.center(words, y + 56, color if words != "Enter your PIN" else GREY)


def arm(now=False):
    """Guard this session when a PIN is set. now: lock at once, with nothing
    under it (power-on). True when there is one."""
    if _parts(_settings()["pin"]) is None:
        disarm()
        return False
    if _pu._GUARD[0] is None:
        _pu._GUARD[0] = Guard()
    if now:
        _pu._GUARD[0].show(False)
    return True


def disarm():
    _pu._GUARD[0] = None


# ── setting it ──────────────────────────────────


def _ask(words):
    # A PIN typed in and Enter; None when left
    while True:
        pin = _read_line(words + ", Enter: ", mask="*", max_len=LONGEST)
        if not pin:
            return None
        if len(pin) >= SHORTEST and all([ch in "0123456789" for ch in pin]):
            return pin
        print("{} to {} digits.".format(SHORTEST, LONGEST))


def change():
    """Settings' PIN lock: set a PIN, or take it away (asked for first)."""
    _screen_header("PIN lock")
    print("")
    if _parts(_settings()["pin"]) is not None:
        pin = _ask("The PIN, to take it away")
        if pin is None:
            return
        if not right(pin, _settings()["pin"]):
            _sleep_ms(1000)
            _notice("Wrong PIN", "The lock stays on.")
            return
        _set_setting("pin", "")
        disarm()
        return
    print("Asked for at power-on and whenever the")
    print("screen comes back from off.")
    print("")
    print("It stops whoever picks the PicoCalc up, not")
    print("someone with a USB cable: the files stay")
    print("readable. Use a PIN that opens nothing else.")
    print("")
    pin = _ask("New PIN, {} to {} digits".format(SHORTEST, LONGEST))
    if pin is None:
        return
    if _ask("Once more") != pin:
        _notice("Not the same PIN twice", "Nothing changed.")
        return
    if not _set_setting("pin", sealed(pin)):
        _set_setting("pin", "")
        _notice("The PIN was not saved", "Nothing changed.")
        return
    if _drawn() is not None:
        arm()


# ── standard ────────────────────────────────────


def ver():
    print("lock:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Lock --")
    print("change()  c()  Set the PIN, or take it away")
    print("Forgotten: the README, PIN lock")


def h():
    return help()


c = change
