"""Settings: Wi-Fi, the colours, the screen and keyboard lights, the speed,
when the screen dims and goes off, the PIN lock, and switching the PicoCalc off. Values live
in settings.json (pico_utils.settings()); the launcher applies the lights and
the speed at start: the keyboard MCU and the processor forget them."""

import math

from pico_utils import backlight as _backlight, keyboard_light as _keyboard_light
from pico_utils import battery as _battery
from pico_utils import paint as _paint, pick as _pick, power_off as _power_off
from pico_utils import screen_header as _screen_header
from pico_utils import screen_is_off as _screen_is_off, screen_off as _screen_off, set_setting as _set_setting
from pico_utils import settings as _settings, wait_key as _wait_key
from pico_utils import clean as _clean, confirm as _confirm, drawn as _drawn, footer as _footer
from pico_utils import notice as _notice, read_key as _read_key
from pico_utils import BGREEN, BLACK, BLUE, BRED, BWHITE, BYELLOW, GREY, WHITE
import speed
import themes


MODULE_VERSION = "2026-12-22.1"
_QUIT = ("q", "Q", "esc", "eof")
DIM_CHOICES = (15, 30, 60, 120, 300, 0)  # seconds, 0 (never) last
SLEEP_CHOICES = (60, 120, 300, 600, 1800, 0)
POWER_OFF_DELAY_S = 6  # the keyboard MCU's minimum
PICTURE_MS = 15000  # the faster screen goes back by itself without a y
_ROWS = (
    ("Wi-Fi", "wifi"),
    ("Colours", "theme"),
    ("Screen brightness", "light"),
    ("Keyboard light", "keys"),
    ("Speed", "mhz"),
    ("Dim after", "dim_s"),
    ("Screen off after", "sleep_s"),
    ("Wi-Fi at start", "autoconnect"),
    ("Wi-Fi off in standby", "wifi_sleep"),
    ("PIN lock", "pin"),
    ("Screen off now", "off"),
    ("Switch off", "power"),
)
_FOOTER = (
    (("←→", "change"), ("Enter", "change/do"), ("q", "back")),
    (("Alt+, Alt+.", "brightness"), ("Alt+Space", "keys light")),
)


# ── values ──────────────────────────────────────


def duration(seconds):
    if not seconds:
        return "never"
    if seconds < 60:
        return "{} s".format(seconds)
    return "{} min".format(seconds // 60)


def step(choices, value, direction, wrap=False):
    """The choice next to value (direction +1/-1); an unknown value starts
    from the first. wrap: past the end comes the other end."""
    try:
        i = list(choices).index(value)
    except ValueError:
        i = 0
        direction = 0
    i += direction
    if wrap:
        i %= len(choices)
    return choices[max(0, min(len(choices) - 1, i))]


def _network():
    try:
        import network

        w = network.WLAN(network.STA_IF)
        return _clean(w.config("ssid")) if w.isconnected() else "off"
    except Exception:
        return ""


def _hints(state):
    current = _settings()
    light, keys = state
    mhz = current["mhz"]
    words = "{} MHz".format(mhz)
    if mhz == speed.DEFAULT:
        words = "standard, " + words
    return [
        _network(),
        ("swatch", None, current["theme"]),
        ("bar", light / 15, "{} of 15".format(light)) if light else "n/a",
        ("bar", keys / 7, "{} of 7".format(keys) if keys else "off") if keys is not None else "n/a",
        ("bar", (mhz - 140) / 60, words),
        duration(current["dim_s"]),
        duration(current["sleep_s"]),
        ("switch", current["autoconnect"], "on" if current["autoconnect"] else "off"),
        ("switch", current["wifi_sleep"], "on" if current["wifi_sleep"] else "off"),
        ("switch", bool(current["pin"]), "on" if current["pin"] else "off"),
        "",
        "",
    ]


def _levels(old):
    # The two lights as they are: the keyboard controller changes them on
    # Alt+, Alt+. and Alt+Space without a word to the Pico. One it does not
    # tell stays as it was.
    light, keys = _backlight(), _keyboard_light()
    return old[0] if light is None else light, old[1] if keys is None else keys


def _change(name, state, direction, wrap):
    current = _settings()
    if name in ("light", "keys"):
        light, keys = _levels(state)
    if name == "light" and light:
        light = step(tuple(range(1, 16)), light, direction, wrap)
        _backlight(light)
        _set_setting("brightness", light)
    elif name == "keys" and keys is not None:
        keys = step(tuple(range(8)), keys, direction, wrap)
        _keyboard_light(keys)
        _set_setting("keyboard", keys)
    elif name == "theme":
        theme = step(themes.names(), current[name], direction, True)
        themes.apply(theme)
        _set_setting(name, theme)
    elif name == "dim_s":
        _set_setting(name, step(DIM_CHOICES, current[name], direction, wrap))
    elif name == "sleep_s":
        _set_setting(name, step(SLEEP_CHOICES, current[name], direction, wrap))
    elif name in ("autoconnect", "wifi_sleep"):
        _set_setting(name, not current[name])
    elif name == "mhz":
        if current["fast_screen"]:
            speed_screen()  # it asks about the picture once, when left
        else:
            _set_speed(step(speed.MHZ, current[name], direction, wrap), False)


def _set_speed(mhz, fast, seen=0):
    # True when a question was drawn over the screen. A panel faster than at
    # `seen` MHz, where someone said that it is clean, is kept only once they
    # say it again, and saved only then: the next start would have it too.
    if not speed.apply(mhz, fast):
        _notice("Stop the music first", "Its pace goes by the processor")
        return True
    asked = fast and mhz > seen
    if asked and not _confirm("Is the picture clean?", "y keeps it", PICTURE_MS):
        fast = False
        speed.apply(mhz, False)
    _set_setting("fast_screen", fast)
    _set_setting("mhz", mhz)
    return asked


# The speed's dial: blocks along three quarters of a circle, lit up to it.
_DIAL = (160, 142, 92)  # centre and radius
_BLOCKS = 41


def _around(part, radius):
    # where `part` (0-1) of the dial's turn is
    angle = (225 - 270 * part) * math.pi / 180
    return int(_DIAL[0] + radius * math.cos(angle) + 0.5), int(_DIAL[1] - radius * math.sin(angle) + 0.5)


def _draw_dial(gfx, mhz, fast, whole):
    low, high = speed.MHZ[0], speed.MHZ[-1]
    now = (mhz - low) / (high - low)
    if whole:
        gfx.card(6, 30, 308, 266)
        for step_mhz in speed.MHZ:
            x, y = _around((step_mhz - low) / (high - low), _DIAL[2] + 20)
            gfx.center(str(step_mhz), y - 6, GREY, x - 12, 24)
    for i in range(_BLOCKS):
        part = i / (_BLOCKS - 1)
        x, y = _around(part, _DIAL[2])
        color = BLACK if part > now + 0.001 else BGREEN if part < 0.5 else BYELLOW if part < 0.85 else BRED
        gfx.fill_rect(x - 4, y - 4, 8, 8, color)
    gfx.fill_rect(104, 106, 112, 88, BLUE)
    gfx.digits(str(mhz), 112, 104, BWHITE, True, BLUE)
    gfx.center("MHz", 168, GREY)
    words = "the standard speed" if mhz == low else "{}% over the standard {}".format((mhz - low) * 100 // low, low)
    gfx.fill_rect(40, 226, 240, 60, BLUE)
    gfx.center(words, 228, WHITE)
    gfx.text("Screen refreshed twice as fast", 48, 256, WHITE if fast else GREY)
    gfx.switch(248, 256, fast, BLUE)


def speed_screen():
    """The processor's speed on a dial, and the screen's refresh."""
    gfx = _drawn()
    whole = True
    # The fast screen rests while the dial turns: one question at the end,
    # not one at each speed.
    fast = _settings()["fast_screen"]
    seen = _settings()["mhz"] if fast else 0
    while True:
        mhz = _settings()["mhz"]
        if whole:
            _screen_header("Speed")
            _footer((("\u2190\u2192", "turn"), ("s", "standard"), ("f", "fast screen"), ("q", "back")))
        if gfx is None:
            print("{} MHz, fast screen {}".format(mhz, "on" if fast else "off"))
        else:
            _draw_dial(gfx, mhz, fast, whole)
        whole = False
        key = _read_key()
        if key in _QUIT or key == "enter":
            if fast and not _settings()["fast_screen"]:
                _set_speed(mhz, True, seen)
            return
        if key in ("left", "right", "up", "down", "-", "+", "="):
            new = step(speed.MHZ, mhz, 1 if key in ("right", "up", "+", "=") else -1, False)
            whole = new != mhz and _set_speed(new, False)
        elif key == "s":
            whole = _set_speed(speed.DEFAULT, False)
            fast = False
        elif key == "f":
            whole = _set_speed(mhz, not fast)
            fast = _settings()["fast_screen"]
            seen = mhz if fast else 0


def _wifi():
    import wifi_manager

    wifi_manager.screen()


def _lock():
    import lock

    lock.change()


# ── switching off ───────────────────────────────


def _usb_powered():
    # Pico 2 W: VBUS sense is the wireless chip's GPIO 2
    try:
        import machine

        return bool(machine.Pin("WL_GPIO2", machine.Pin.IN).value())
    except Exception:
        return False


def switch_off():
    """Ask, then have the keyboard MCU switch the PicoCalc off. On USB power
    the Pico stays on: it waits for the PicoCalc to come back on and then
    restarts, so the screen is set up again."""
    if not _confirm("Switch the PicoCalc off?"):
        return False
    _screen_header("Switch off")
    if not _power_off(POWER_OFF_DELAY_S):
        print(_paint("The keyboard MCU did not answer.", BRED))
        _wait_key()
        return False
    print("Switching off in {} s.".format(POWER_OFF_DELAY_S))
    try:
        import network

        network.WLAN(network.STA_IF).active(False)
    except Exception:
        pass
    try:
        import os

        os.sync()
    except Exception:
        pass
    if _usb_powered():
        print(_paint("USB power: the Pico stays on. Switch the", GREY))
        print(_paint("PicoCalc on again and it restarts.", GREY))
    # on battery the power goes in 6 s; on USB the Pico restarts once the
    # PicoCalc is on again (the panel needs setting up), by a timer: a loop
    # here ended at the first USB tool connecting (HostTakeover)
    restart_when_back()
    return True


class PowerWatch:
    """One look a second at the keyboard MCU: once it has stopped answering
    (the PicoCalc off) and answers again, restart the Pico."""

    def __init__(self, answers=None, restart=None):
        self.answers = answers or (lambda: _battery() is not None)
        self.restart = restart
        self.seen_off = False

    def tick(self, timer=None):
        if not self.answers():
            self.seen_off = True
        elif self.seen_off:
            if timer is not None:
                timer.deinit()
            if self.restart is None:
                import machine

                machine.reset()
            else:
                self.restart()
            return True
        return False


_WATCH = [None]  # the running timer: kept, or it would be collected


def restart_when_back():
    """Arm the PowerWatch on a periodic timer (it outlives the app and any
    REPL session)."""
    import machine

    watch = PowerWatch()
    _WATCH[0] = machine.Timer(period=1000, mode=machine.Timer.PERIODIC, callback=watch.tick)
    return watch


# ── screen ──────────────────────────────────────


def show():
    """The settings list: arrows choose, left/right or Enter change, q back."""
    state = (None, None)
    pos = 0
    labels = [label for label, _ in _ROWS]
    while True:
        if not _screen_is_off():  # Screen off now: they come back as they were
            state = _levels(state)
        key, pos = _pick("Settings", labels, _hints(state), _FOOTER, pos)
        if key in _QUIT or pos is None:
            return None
        name = _ROWS[pos][1]
        if key == "enter":
            if name == "off":
                _screen_off()
                continue
            if name == "power":
                switch_off()
                continue
            if name == "wifi":
                _wifi()
                continue
            if name == "mhz":
                speed_screen()
                continue
            if name == "pin":
                _lock()
                continue
            _change(name, state, 1, True)
        elif key in ("left", "right"):
            _change(name, state, 1 if key == "right" else -1, False)


# ── standard ────────────────────────────────────


def ver():
    print("settings:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Settings --")
    print("show()  s()   The settings list")
    print("switch_off()  Switch the PicoCalc off")
    print("Lights also: Alt+, Alt+. (screen), Alt+Space (keys)")


def h():
    return help()


s = show
