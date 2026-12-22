"""Games: Snake, Tetris and Space Raid (a side-scrolling shooter after the
old Nokia's Space Impact). While a game runs it reads the keyboard itself
(which keys are held, not the driver's repeats) and draws straight into the
framebuffer. The best scores go to /sd/games.json: a game never writes
flash (a flash write with the panel refresh on can hang the PicoCalc: the
Snake freeze of 2026-10-12, see CLAUDE.md)."""

import gc
import os
import sys

try:
    import ujson as json
except ImportError:
    import json

import gfx
import pico_utils as _pu
from pico_utils import activity as _activity, load_json as _load_json, pick as _pick
from pico_utils import poll_key as _poll_key, read_key as _read_key, save_json as _save_json
from pico_utils import screen_off as _screen_off, screen_on as _screen_on
from pico_utils import sleep_ms as _sleep_ms, speakers_busy as _speakers_busy
from pico_utils import ticks_add as _ticks_add
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms
from pico_utils import _ALARM, _TICK, _picocalc, _stdin_poll, _terminal, _tick
from pico_utils import check_alarm as _check_alarm
from pico_utils import BLACK, BCYAN, BGREEN, BMAGENTA, BRED, BWHITE, BYELLOW, GREY, WHITE

MODULE_VERSION = "2026-12-22.1"

# (module, name, what it is)
GAMES = (
    ("snake", "Snake", "eat and grow"),
    ("tetris", "Tetris", "clear the lines"),
    ("space", "Space Raid", "shoot the waves"),
)
_BACK = ("q", "Q", "esc", "eof", "left")


# ── scores ──────────────────────────────────────
# One small JSON file for every game: {"sound": true, "snake": 12, ...}. On
# the SD card when there is one: SD writes go over SPI and leave the flash
# (and core1, which refreshes the panel from it) alone. Without a card it
# falls back to flash, written once when a game is left, not after each one;
# what it holds joins the card's file when a card is in.

SD_DIR = "/sd"
SD_FILE = "/sd/games.json"
FLASH_FILE = "games.json"
OLD_SNAKE = "snake.json"  # Snake's own file before the games section: read once

_STORE = [None, None, False, False]  # data, path, changed since saved, the file not read yet


def _int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _sd_ok():
    try:
        return os.stat(SD_DIR)[0] & 0x4000 != 0
    except OSError:
        return False


def _read(path):
    # What the file holds, {} when there is none. None when the card does not
    # answer (EIO, for a few operations after a read was cut short), which
    # load_json() does not tell from no file.
    for name in (path, path + ".tmp", path + ".bak"):
        try:
            with open(name) as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except ValueError:  # not whole: the one before it
            pass
        except Exception as error:
            if error.args[:1] != (2,):  # ENOENT
                return None
    return {}


def store():
    """The scores and switches, loaded once: a dict. A card that does not
    answer is asked again at the next call; what was set meanwhile joins its
    file then, and is not saved before."""
    if _STORE[0] is None or _STORE[3]:
        path = SD_FILE if _sd_ok() else FLASH_FILE
        data = _read(path)
        if data is None:
            if _STORE[0] is None:
                _STORE[:] = [{}, path, False, True]
            return _STORE[0]
        changed = path == SD_FILE and _merge(data, _load_json(FLASH_FILE))
        if "snake" not in data:
            old = _load_json(OLD_SNAKE)
            if isinstance(old, dict):
                data["snake"] = _int(old.get("best"))
                if "sound" not in data and "sound" in old:
                    data["sound"] = bool(old["sound"])
        if _STORE[0] is not None and _merge(data, _STORE[0], True):
            changed = True
        _STORE[:] = [data, path, changed, False]
    return _STORE[0]


def _merge(data, other, newer=False):
    # What was saved without a card joins the card's: the higher score of
    # each game, a switch only where the card has none (newer: a switch set
    # since). True if it added any.
    if not isinstance(other, dict):
        return False
    ids = [game[0] for game in GAMES]
    changed = False
    for key, value in other.items():
        if key in ids:
            if _int(value) > _int(data.get(key)):
                data[key] = _int(value)
                changed = True
        elif key not in data or (newer and data[key] != value):
            data[key] = value
            changed = True
    return changed


def best(game):
    return _int(store().get(game))


def option(name, default):
    return store().get(name, default)


def set_option(name, value):
    data = store()
    if data.get(name) != value:
        data[name] = value
        _STORE[2] = True


def record(game, score):
    """A finished game's score: True if it beat the best (kept)."""
    data = store()  # once: the card may answer at the next call
    if score <= _int(data.get(game)):
        return False
    data[game] = int(score)
    _STORE[2] = True
    return not _STORE[3]  # the best is not known: none to beat


def flush(final=False):
    """Save what changed: at once on the SD card; on flash only when final
    (a game is left), so a session without a card writes flash once."""
    if _STORE[2]:
        store()  # a card that did not answer: does it now?
    if not _STORE[2]:
        return True
    if _STORE[3] or (_STORE[1] != SD_FILE and not final):
        return False
    if _save_json(_STORE[1], _STORE[0]):
        _STORE[2] = False
        return True
    return False


# ── keys: the keyboard as a game pad ────────────
# pico_utils' keys come from the firmware driver's byte stream, which drops
# key releases: a held arrow repeats every 100 ms after 300 ms. A game needs
# to know what is held, so while one runs it reads the keyboard MCU's FIFO
# itself (register 0x09: state, key; 1 pressed, also the repeats of arrows
# and printable keys; 2 held; 3 released; clockworkpi's keyboard firmware).
# Nothing else reads the FIFO meanwhile: the driver does only from stdin
# reads. One I2C read for the count costs ~5 ms at the driver's 10 kHz
# (measured 2026-10-12), plus one per event: one poll per frame.

_REG_KEY = 0x04
_REG_FIF = 0x09
_RELEASED = 3
_NAMES = {
    0xB1: "esc",
    0xB4: "left",
    0xB5: "up",
    0xB6: "down",
    0xB7: "right",
    0x0A: "enter",
    0x08: "backspace",
    0x09: "tab",
    0xD4: "del",
}
# the driver's modifier flags, kept true while the game has the FIFO: a lost
# release would leave Ctrl on and turn every later letter into a control code
_MODIFIERS = {0xA1: "isAlt", 0xA2: "isShift", 0xA3: "isShift", 0xA5: "isCtrl"}
_NONE = ()


class Pad:
    """Keys for a game loop: poll() once per frame returns the keys pressed
    since the last poll; `held` is the keys down now. Without the PicoCalc
    keyboard (host tests, other firmware) it falls back to poll_key(), and a
    key counts as held for the frame it came in."""

    def __init__(self):
        kbd = _picocalc("keyboard")
        if kbd is None or _terminal() is None or not hasattr(kbd, "read_reg16"):
            kbd = None
        self.kbd = kbd
        self.held = set()
        self.stdin = _stdin_poll() if kbd is not None else None

    def clear(self):
        # before handing the keys back to read_key(): the driver gets the
        # releases from now on
        self.held = set()

    def poll(self):
        if _TICK[0] is not None:
            _tick()  # music playing in the background: its buffers (dropped if it raises)
        if _ALARM[0] is not None:
            _check_alarm(_ticks_ms())  # a countdown left running
        kbd = self.kbd
        if kbd is None:
            key = _poll_key()
            if key is None:
                if self.held:
                    self.held = set()
                return _NONE
            self.held = {key}
            return (key,)
        if self.stdin and self.stdin.poll(0):
            _screen_on()  # the REPL that follows needs a screen
            raise _pu.HostTakeover
        try:
            count = kbd.read_reg16(_REG_KEY)[0] & 0x1F
        except Exception:  # keyboard MCU unpowered or busy
            return _NONE
        if not count:
            return _NONE
        _activity()
        presses = []
        held = self.held
        for _ in range(count):
            try:
                event = kbd.read_reg16(_REG_FIF)
            except Exception:
                break
            state = event[0]
            code = event[1]
            mod = _MODIFIERS.get(code)
            if mod is not None:
                setattr(kbd, mod, state != _RELEASED)
                continue
            name = _NAMES.get(code)
            if name is None:
                if code == _pu.POWER_KEY:
                    presses.append("power")  # never released: not held
                    continue
                if not 32 <= code < 127:
                    continue
                name = chr(code).lower()
            if state == _RELEASED:
                held.discard(name)
            elif name not in held:  # a repeat of a held key is not a press
                held.add(name)
                presses.append("quit" if name == "c" and getattr(kbd, "isCtrl", False) else name)
        return presses


# ── sound ───────────────────────────────────────
# Square-wave beeps on the speakers' PWM slice 5 (GP26 left, GP27 right),
# started by beep() and stopped by update() in a later frame: nothing waits.
# Silent while music plays in the background: music.py drives the same slice
# by DMA, and a beep would retune it.

SPEAKERS = (26, 27)
DUTY = 8000


class Sound:
    def __init__(self):
        self.on = bool(option("sound", True))
        self.pwm = None
        self.until = None

    def muted(self):
        return not self.on or _speakers_busy()

    def beep(self, freq, ms=40):
        if self.muted():
            return
        try:
            if self.pwm is None:
                from machine import PWM, Pin

                self.pwm = tuple(PWM(Pin(p)) for p in SPEAKERS)
            self.pwm[0].freq(int(freq))
            for pwm in self.pwm:  # the slice's new period: both duties again
                pwm.duty_u16(DUTY)
            self.until = _ticks_add(_ticks_ms(), ms)
        except Exception:
            self.pwm = None

    def update(self):
        if self.until is not None and _ticks_diff(_ticks_ms(), self.until) >= 0:
            self.quiet()

    def quiet(self):
        self.until = None
        for pwm in self.pwm or ():
            try:
                pwm.duty_u16(0)
            except Exception:
                pass

    def tune(self, notes):
        """Play (freq, ms) notes now, waiting: jingles between rounds."""
        if self.muted():
            return
        for freq, ms in notes:
            if freq:
                self.beep(freq, ms)
            _sleep_ms(ms)
            self.quiet()

    def toggle(self):
        self.on = not self.on
        set_option("sound", self.on)
        self.quiet()
        return self.on

    def close(self):
        self.quiet()
        for pwm in self.pwm or ():
            try:
                pwm.deinit()
            except Exception:
                pass
        self.pwm = None


# ── screen ──────────────────────────────────────


class Screen:
    """The framebuffer for a game: gfx.begin() unless the launcher has it
    already. fb is None without a PicoCalc display."""

    def __init__(self):
        self.own = gfx._FB[0] is None and gfx.available()
        if self.own:
            gfx.begin()
        self.fb = gfx._FB[0]

    def close(self):
        if self.own:
            gfx.end()
        elif self.fb is not None:
            gfx.app()  # the console carries on from a clean screen


class Clock:
    """A steady frame rate: wait() sleeps out what is left of the frame."""

    def __init__(self, period_ms):
        self.period = period_ms
        self.next = _ticks_ms()

    def reset(self):
        self.next = _ticks_ms()

    def wait(self):
        self.next = _ticks_add(self.next, self.period)
        left = _ticks_diff(self.next, _ticks_ms())
        if left > 0:
            _sleep_ms(left)
        else:
            self.next = _ticks_ms()  # behind: no catching up in a burst


def title(text, right=b""):
    """The game's title bar: name left, `right` (its score...) right."""
    gfx.fill_rect(0, 0, gfx.WIDTH, gfx.TITLE_H, _pu.BLUE)
    gfx.text(text, gfx.CHAR_W, 0, BWHITE)
    if right:
        gfx.right(right, gfx.WIDTH - gfx.CHAR_W, 0, BWHITE)


_RESUME = ("enter", " ", "p", "P")
_LEAVE = ("q", "Q", "esc", "eof", "backspace")


def _let_go(pad):
    # Before read_key() takes over, wait for what is held to be let go: the
    # driver gives a held key again and again, and the fire key (or the p that
    # paused) answered the box. About 3 s at most: a release can get lost.
    for _ in range(150):
        pad.poll()
        if not pad.held:
            break
        _sleep_ms(20)
    pad.clear()


def pause(pad, sound, key=None):
    """The pause box (the power button also switches the screen off). True:
    play on (the caller redraws), False: quit."""
    sound.quiet()
    gfx.box((("Paused", BYELLOW),), (("Enter", "play"), ("m", "sound"), ("q", "quit")))
    _let_go(pad)
    if key == "power":
        _screen_off()  # the key that wakes it does nothing else
    while True:
        try:
            key = _read_key()
        except KeyboardInterrupt:
            return False
        if key in _RESUME:
            return True
        if key in _LEAVE:
            return False
        if key in ("m", "M"):
            sound.toggle()


def game_over(pad, sound, score, best_score, new_best, extra=None):
    """Score box after a game: True plays again, False leaves."""
    sound.quiet()
    lines = [("Game over", BRED), ("Score {}".format(score), WHITE)]
    if extra:
        lines.append((extra, GREY))
    if new_best:
        lines.append(("New best!", BGREEN))
    else:
        lines.append(("Best {}".format(best_score), GREY))
    gfx.box(lines, (("Enter", "again"), ("q", "back")), BYELLOW if new_best else BCYAN)
    if new_best:
        sound.tune(((523, 90), (659, 90), (784, 90), (1047, 180)))
    else:
        sound.tune(((392, 120), (330, 120), (262, 220)))
    _let_go(pad)
    while True:
        try:
            key = _read_key()
        except KeyboardInterrupt:
            return False
        if key in ("enter", " "):
            return True
        if key in _LEAVE:
            return False


# ── the list ────────────────────────────────────


def play(name):
    """Run one game by module name; it is unloaded afterwards."""
    gc.collect()
    try:
        __import__(name).play()
    finally:
        sys.modules.pop(name, None)
        gc.collect()


_CARD_H = 64


def _card(index, selected):
    # A game as a card: its picture, name, what it is, the best score
    import icons

    name, label, about = GAMES[index]
    n, tint = ((icons.SNAKE, BGREEN), (icons.TETRIS, BMAGENTA), (icons.SHIP, BCYAN))[index]
    y = 32 + index * (_CARD_H + 6)
    gfx.card(6, y, 308, _CARD_H, tint if selected else _pu.BLUE)
    gfx.icon(n, 16, y + 8, BLACK if selected else tint, 2)
    gfx.title(label, 78, y + 12, BLACK if selected else BWHITE)
    gfx.text("{}  {}".format(index + 1, about), 78, y + 36, BLACK if selected else GREY)
    score = best(name)
    if score:
        gfx.right("best", 302, y + 14, BLACK if selected else GREY)
        gfx.right(str(score), 302, y + 34, BLACK if selected else BYELLOW)


def _choose_card(pos):
    # The list drawn as cards: (key, position), as pick()
    _pu.screen_header("Games")
    _pu.footer((("↑↓", "choose"), ("Enter", "play"), ("q", "back")))
    for i in range(len(GAMES)):
        _card(i, i == pos)
    gfx.center("in a game: p pauses, m turns the sound off", 258, GREY)
    while True:
        try:
            key = _read_key()
        except KeyboardInterrupt:
            return "esc", pos
        if key in ("up", "down"):
            old = pos
            pos = (pos + (1 if key == "down" else -1)) % len(GAMES)
            _card(old, False)
            _card(pos, True)
        elif key in ("1", "2", "3"):
            return "enter", int(key) - 1
        elif key in _BACK or key in ("enter", "right"):
            return key, pos


def show():
    """The games list: Enter (or 1-3) plays one, q goes back."""
    pos = 0
    try:
        while True:
            labels = [g[1] for g in GAMES]
            hints = []
            for g in GAMES:
                score = best(g[0])
                hints.append("best {}".format(score) if score else g[2])
            if _pu.drawn() is not None:
                key, pos = _choose_card(pos)
            else:
                key, pos = _pick("Games", labels, hints, (("↑↓", "choose"), ("Enter", "play"), ("q", "back")), pos)
            if key in _BACK:
                return
            if key in ("enter", "right"):
                play(GAMES[pos][0])
    finally:
        flush(True)


def ver():
    print("games:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Games --")
    print("show()  s()   the list: Snake, Tetris, Space Raid")
    print("play('tetris')  one game")
    print("Best scores: /sd/games.json (no card: flash)")


def h():
    return help()


s = show
