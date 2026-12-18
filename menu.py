"""Launcher for standalone PicoCalc use: a grid of apps; an app's key (or arrows + Enter) opens it."""

import gc
import sys

import gfx
import icons
from pico_utils import clean as _clean, clock_synced as _clock_synced, drawn as _drawn, footer as _footer
from pico_utils import ensure_screen as _ensure_screen
from pico_utils import load_json as _load_json, local_time as _local_time
from pico_utils import read_key as _read_key, read_line as _read_line
from pico_utils import screen_header as _screen_header, select_list as _select_list
from pico_utils import notice as _notice, wait_key as _wait_key, wifi_connected as _wifi_connected
from pico_utils import refresh_status as _refresh_status, status_version as _status_version
from pico_utils import HostTakeover as _HostTakeover, wrap_text as _wrap_text
from pico_utils import apply_settings as _apply_settings, screen_on as _screen_on
from pico_utils import activity as _activity, background_work as _background_work
from pico_utils import holds_work as _working
from pico_utils import _GUARD, settings as _settings, ticks_diff as _ticks_diff, ticks_ms as _ticks_ms
from pico_utils import BLACK, BBLUE, BCYAN, BGREEN, BLUE, BMAGENTA, BRED, BWHITE, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-18.1"
# Below this, idle apps are unloaded before one opens. A TLS connection and
# its buffers are what needs it: with the apps loaded one after the other
# (device, 2026-12-16) News still fetched its digests from 105 KB free and ran
# out of memory at 80.
LOW_MEMORY = 130000
REFRESH_MS = 30000  # status bar refresh while the menu waits
WAIT_MS = 1000  # the menu looks at the status this often (a background join)
READY_MS = [None]  # ticks_ms() when the menu was first drawn
_BACK = ("q", "Q", "esc", "eof")
_APP_MODULES = (
    "wifi_manager",
    "router",
    "homelab",
    "home",
    "ai_chat",
    "rss_news",
    "weather",
    "notes",
    "scientific_calc",
    "synthesizer",
    "clock_ntp",
    "sys_status",
    "files",
    "music",
    "apps",
    "games",
    "snake",
    "tetris",
    "space",
    "settings",
    "cal",
    "transfer",
    "reader",
)


def _mem_free():
    try:
        return gc.mem_free()
    except AttributeError:  # CPython
        return 1 << 30


def _unload_idle(keep):
    # Every app module but `keep` and those whose service or tick runs (a new
    # import of one would be a second copy, its work still running). One that
    # holds something of the user's, busy(), goes only if that was not enough.
    work = _background_work()
    for busy_too in (False, True):
        for other in _APP_MODULES:
            mod = sys.modules.get(other)
            if other == keep or mod is None or _working(mod, work):
                continue
            if busy_too or not (hasattr(mod, "busy") and mod.busy()):
                del sys.modules[other]
        mod = None
        gc.collect()
        if _mem_free() >= LOW_MEMORY:
            return


def _load(name):
    gc.collect()
    if _mem_free() < LOW_MEMORY:
        _unload_idle(name)
    return __import__(name)


def _choose(title, body, keys):
    # A sub-screen: optional body, its keys, then the next key (None = back).
    _screen_header(title)
    if body is not None:
        body()
    _footer(keys + (("q", "back"),))
    key = _read_key()
    return None if key in _BACK else key


# ── apps ────────────────────────────────────────


def _wifi():
    _load("wifi_manager").screen()


def _homelab():
    _load("homelab").show()


def _home():
    _load("home").show()


def _ai():
    _load("ai_chat").chat()


def _news():
    n = _load("rss_news")
    if n.has_digests():
        # the day's Miniflux digests first; f (or a failed fetch) leads to
        # the feeds and the plain unread list below
        key = n.digests()
        if key is None:
            _wait_key()
        elif key != "f":
            return
    while True:
        key = _choose(
            "News",
            None,
            (("f", "feeds"), ("m", "Miniflux"), ("v", "last"), ("d", "mark read")),
        )
        if key is None:
            return
        _screen_header("News")
        print("")
        if key == "f":
            if n.latest(show=False):
                n.view(1)
            else:
                _wait_key()
        elif key == "m":
            if n.mf():
                n.view(1)
            else:
                _wait_key()
        elif key == "v":
            if n.view(1) is None:
                _wait_key()
        elif key == "d":
            n.mf_done()
            _wait_key()


def _weather():
    m = _load("weather")

    fetch = True
    while True:
        if fetch:
            key = _choose("Weather", m.show, (("r", "refresh"), ("c", "city")))
        else:
            key = _read_key()  # a stray key: no new request, the screen stays
            key = None if key in _BACK else key
        if key is None:
            return
        fetch = key in ("r", "c")
        if key == "c":
            _screen_header("Weather")
            print("")
            city = _read_line(" City, then Enter: ")
            if city:
                print("")
                m.set_city(city)
                _wait_key()


def _notes():
    _load("notes").screen()


def _calc():
    _load("scientific_calc").calc()


def _synth():
    _load("synthesizer").piano()


def _set_zone(c):
    zone = _select_list("Time zone", ("Italy, central Europe", "UK, Ireland, Portugal", "UTC", "Another offset"))
    if zone is None:
        return
    _screen_header("Time zone")
    print("")
    if zone == 0:
        c.set_utc_offset(1)
        c.set_dst(True)
    elif zone == 1:
        c.set_utc_offset(0)
        c.set_dst(True)
    elif zone == 2:
        c.set_utc_offset(0)
        c.set_dst(False)
    else:
        offset = _read_line("UTC offset in winter, then Enter: ")
        if offset:
            c.set_utc_offset(offset)
            print("EU summer time? y/n")
            c.set_dst(_read_key() in ("y", "Y"))
    _wait_key()


def _clock():
    c = _load("clock_ntp")
    while True:
        drawn = _drawn() is not None
        if drawn:
            key = c.screen()
        else:  # without the framebuffer: the date and the keys, printed
            keys = (("l", "live"), ("t", "timer"), ("s", "sync"), ("c", "countdown"), ("z", "zone"))
            key = _choose("Clock", c.date, keys)
        if key is None or key in _BACK:
            return
        if key == "t":
            c.timer_toggle()
            if not drawn:  # the drawn screen shows the stopwatch itself
                _wait_key()
        elif key == "l" and not drawn:
            c.live()
        elif key == "s":
            _screen_header("Clock")
            print("")
            c.sync()
            _wait_key()
        elif key == "c":
            if c.countdown_left() is not None:  # one left running
                if c.countdown_again() is not None:
                    _wait_key()
                continue
            _screen_header("Countdown")
            print("")
            secs = _read_line(" Seconds (or m:ss), then Enter: ")
            if secs and c.countdown(c.seconds(secs)) is not None:
                _wait_key()
        elif key == "z":
            _set_zone(c)
            _refresh_status()


def _system():
    s = _load("sys_status")
    while True:
        key = _choose("System", lambda: s.info(False), (("k", "key test"), ("c", "colours")))
        if key is None:
            return
        if key == "k":
            s.keys()
            _wait_key()
        elif key == "c":
            s.colors()
            _wait_key()


def _files():
    _load("files").browse()


def _music():
    _load("music").player()


def _apps():
    _load("apps").launcher()


def _games():
    _load("games").show()


def _setup():
    _load("settings").show()


def _calendar():
    _load("cal").show()


def _transfer():
    _load("transfer").serve()


# ── hints: one cheap line of state next to some apps ──


def _hint_ai():
    config = _load_json("ai_config.json") or {}
    if config.get("endpoint"):
        return str(config.get("endpoint_model") or "local")
    if not config.get("key"):
        return ""
    model = str(config.get("model") or "claude-opus-5-5")
    return model[7:] if model.startswith("claude-") else model


def _hint_weather():
    config = _load_json("weather_config.json") or {}
    return str(config.get("name") or "")


def _hint_apps():
    import os

    count = 0
    for folder in ("/sd/apps", "/apps"):
        try:
            count += len([n for n in os.listdir(folder) if n.lower().endswith(".py") and n[0] != "."])
        except OSError:
            pass
    return "{} found".format(count) if count else ""


def _music_playing():
    m = sys.modules.get("music")
    return m.playing() if m is not None else None


def _hint_music():
    name = _music_playing()
    if name:
        return "► " + name
    import os

    count = 0
    for folder in ("/sd/music", "/sd"):
        try:
            count += len([n for n in os.listdir(folder) if n.lower().endswith(".wav") and n[0] != "."])
        except OSError:
            pass
    return "{} tracks".format(count) if count else ""


def _hint_games():
    return "3 games"


def _hint_notes():
    notes = _load_json("notes_data.json")
    if not isinstance(notes, list) or not notes:
        return ""
    open_count = len([n for n in notes if isinstance(n, dict) and not n.get("done")])
    return "{} open".format(open_count)


_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June")
_MONTHS += ("July", "August", "September", "October", "November", "December")


def _hint_calendar():
    if not _clock_synced():
        return ""
    t = _local_time()
    return "{} {} {}".format(_DAYS[t[6]][:3], t[2], _MONTHS[t[1] - 1][:3])


def _hint_settings():
    seconds = _settings()["sleep_s"]
    if not seconds:
        return "screen stays on"
    return "screen off {}".format("{} s".format(seconds) if seconds < 60 else "{} min".format(seconds // 60))


# key, icon, its colour, name, what opens it, its hint
_APPS = (
    ("1", icons.SERVER, BBLUE, "Homelab", _homelab, None),
    ("2", icons.CHAT, BMAGENTA, "AI chat", _ai, _hint_ai),
    ("3", icons.NEWS, BYELLOW, "News", _news, None),
    ("4", icons.WEATHER, BCYAN, "Weather", _weather, _hint_weather),
    ("5", icons.NOTES, BYELLOW, "Notes", _notes, _hint_notes),
    ("6", icons.CALC, BGREEN, "Calculator", _calc, None),
    ("7", icons.PIANO, BCYAN, "Synth piano", _synth, None),
    ("8", icons.CLOCK, BRED, "Clock", _clock, None),
    ("9", icons.SYSTEM, BGREEN, "System", _system, None),
    ("0", icons.FOLDER, BYELLOW, "Files", _files, None),
    ("m", icons.MUSIC, BRED, "Music", _music, _hint_music),
    ("a", icons.APPS, BBLUE, "Apps", _apps, _hint_apps),
    ("g", icons.GAMES, BMAGENTA, "Games", _games, _hint_games),
    ("c", icons.CALENDAR, BRED, "Calendar", _calendar, _hint_calendar),
    ("h", icons.HOME, BYELLOW, "Home", _home, None),
    ("o", icons.SETTINGS, BCYAN, "Settings", _setup, _hint_settings),
)
_KEY_INDEX = dict((app[0], i) for i, app in enumerate(_APPS))
# Keys without a tile: both are opened from another app too (Settings, Files).
_SHORTCUTS = {"w": ("Wi-Fi", _wifi), "t": ("Transfer", _transfer)}
_ABOUT = {
    "1": "Your machines, a cluster's gauges and alerts, GitHub's pull requests and checks. Switches a machine on, and off.",
    "2": "Ask Claude (Opus unless you pick another) or a server on your network. Answers appear as they are written.",
    "3": "Digests and unread entries from Miniflux, and your own RSS feeds. The digests stay on the card, to read offline.",
    "4": "Weather now and for the next days from Open-Meteo, for the city you choose.",
    "5": "Notes and todos kept on flash: add them, tick them off, clear the done ones.",
    "6": "Scientific calculator: trig, logs, conversions. Start a line with +5 or *2 to go on from the last result.",
    "7": "The keyboard turns into a piano on the speakers: z to m play the notes, s d g h j the sharps.",
    "8": "Clock set from the internet, a big live clock, a stopwatch and a countdown that beeps.",
    "9": "Memory, flash, battery, Wi-Fi and uptime at a glance, plus a key test and the colour chart.",
    "0": "The SD card's files: read texts of any size, edit, run, delete. t: swap files with a computer over Wi-Fi.",
    "m": "WAV files from the SD card on the speakers or the headphones. MP3s: convert them with tools/to_wav.sh.",
    "a": "Your own programs: every .py file in /sd/apps shows up here and runs with one key.",
    "g": "Snake, Tetris and Space Raid, a shooter like the old Nokia's Space Impact. Best scores stay on the SD card.",
    "c": "The month with week numbers; Sundays and Italian holidays in red, Easter included.",
    "h": "The Hue lights room by room and the Sonos speaker: on and off, light, volume, the next track.",
    "o": "Wi-Fi networks, colours, lights, the processor's speed, when the screen goes off, switching off.",
}


# ── drawing ─────────────────────────────────────
# Straight into the framebuffer (gfx), never print(). The time on top, a grid
# of 4x4 apps, what the highlighted one does, the keys. A move repaints two
# tiles and the panel.

_COLS = 4
_HERO_H = 44
_TILE_W = 76
_TILE_H = 48
_GRID_X = 8
_GRID_Y = _HERO_H + 2
_PANEL_Y = _GRID_Y + _TILE_H * (len(_APPS) // _COLS) + 2
_PANEL_H = 56
_PANEL_TEXT = 3  # description lines
_TEXT_COLS = 49
_FOOTER_KEYS = (("\u2191\u2193\u2190\u2192", "choose"), ("Enter", "open"), ("q", "REPL"))
# Text in font codes, made once: each conversion costs more than drawing the
# text (gfx timings).
_LABELS = []  # (key, name, the name's x in its tile) per app
_PANELS = {}  # app key -> description lines


def _labels():
    if not _LABELS:
        for app in _APPS:
            name = gfx.cp(app[3])
            _LABELS.append((gfx.cp(app[0]), name, (_TILE_W - len(name) * gfx.CHAR_W) // 2))
    return _LABELS


def _tile(index, selected):
    key, name, at = _labels()[index]
    tint = _APPS[index][2]
    x = _GRID_X + index % _COLS * _TILE_W
    y = _GRID_Y + index // _COLS * _TILE_H
    gfx.fill_rect(x, y, _TILE_W, _TILE_H, BLACK)
    if selected:
        gfx.card(x + 1, y, _TILE_W - 2, _TILE_H - 1, tint)
    gfx.text(key, x + 6, y + 2, BLACK if selected else GREY)
    gfx.icon(_APPS[index][1], x + 26, y + 5, BLACK if selected else tint)
    gfx.text(name, x + at, y + 32, BLACK if selected else WHITE)


def _panel(index, hints):
    # What the highlighted app does.
    key = _APPS[index][0]
    if key not in _PANELS:
        _PANELS[key] = [gfx.cp(line) for line in _wrap_text(_ABOUT[key], _TEXT_COLS)[:_PANEL_TEXT]]
    gfx.card(6, _PANEL_Y, 308, _PANEL_H, BLUE)
    y = _PANEL_Y + 4
    x = gfx.text(_labels()[index][1], 13, y, _APPS[index][2])
    if hints[index]:
        gfx.right(hints[index][: (307 - x) // gfx.CHAR_W - 2], 307, y, GREY)
    for line in _PANELS[key]:
        y += gfx.CHAR_H
        gfx.text(line, 13, y, WHITE)


def _machine_line():
    gc.collect()  # else it counts what the last app left behind as used
    board = getattr(sys.implementation, "_machine", "").split(" with ")[0].replace("Raspberry Pi ", "")
    return "{}  {} KB free".format(board, _mem_free() // 1024).strip()


def _news_line():
    # The second line under the date: a countdown left running, the music
    # playing, the last weather read in this session, else the machine.
    clock = sys.modules.get("clock_ntp")
    line = clock.countdown_line() if clock is not None else ""
    if line:
        return line
    name = _music_playing()
    if name:
        return "\u25ba " + _clean(name)
    weather = sys.modules.get("weather")
    return (weather.brief() if weather is not None else "") or _machine_line()


def _hero():
    # The time and the date; PicoCalc until the clock is set.
    gfx.fill_rect(0, 0, gfx.WIDTH, _HERO_H, BLACK)
    if _clock_synced():
        t = _local_time()
        gfx.digits("{:02d}:{:02d}".format(t[3], t[4]), 8, 6, BWHITE)
        gfx.text("{} {} {}".format(_DAYS[t[6]][:3], t[2], _MONTHS[t[1] - 1]), 100, 9, WHITE)
        x = 100
    else:
        gfx.title("PicoCalc", 8, 6, BWHITE, 2)
        x = 146
    room = (gfx.WIDTH - 8 - x) // gfx.CHAR_W
    gfx.text(_news_line()[:room], x, 24, GREY)
    gfx.status(gfx.WIDTH - 8, 9, False)


def _minute():
    return _local_time()[4] if _clock_synced() else None


def _draw(selected, hints):
    gfx.begin()
    gfx.clear()
    _hero()
    for index in range(len(_APPS)):
        _tile(index, index == selected)
    _panel(selected, hints)
    gfx.footer((_FOOTER_KEYS,))


def _move(old, new, hints):
    _tile(old, False)
    _tile(new, True)
    _panel(new, hints)


def _step(selected, key):
    # The app an arrow leads to; rows and columns wrap around.
    count = len(_APPS)
    if key == "left":
        return (selected - 1) % count
    if key == "right":
        return (selected + 1) % count
    return (selected + (_COLS if key == "down" else -_COLS)) % count


def _hints():
    out = []
    for app in _APPS:
        try:
            out.append(app[5]() if app[5] else "")
        except Exception:
            out.append("")
    return out


def _launch(name, show):
    gfx.app()  # what the app prints is drawn by gfx's console
    log = sys.modules.get("batlog")
    if log is not None:
        log.app(name)
    if "speed" in sys.modules:
        sys.modules["speed"].settle()  # the menu and a key worked: it holds
    try:
        show()
    except KeyboardInterrupt:
        pass
    except MemoryError:
        gc.collect()
        print("Out of memory.")
        _wait_key()
    except Exception as error:
        print("Error:", _clean(error))
        _wait_key()
    if log is not None:
        log.app("menu")


def _start_work():
    # The saved speed (a text when it was given up) and the battery's log.
    said = ""
    current = _settings()
    try:
        import batlog

        batlog.start()
        if current["fast_screen"] or current["mhz"] != 150:
            import speed

            said = speed.start()
    except Exception as error:
        said = _clean(error)
    return said


def _guard():
    # The PIN lock: on the screen at once at power-on, then each time the
    # screen comes back from off. Leaving for the REPL and coming back (the
    # ticks are past the start by then) does not ask again.
    if not _settings()["pin"]:
        return
    try:
        import lock

        lock.arm(0 <= _ticks_ms() < lock.COLD_START_MS)
    except Exception as error:
        print("Lock:", _clean(error))


def _autoconnect():
    # A saved network joins in the background (wifi_manager.start_join): the
    # menu is up at once, the title bar says Wi-Fi when the link is.
    if not _settings()["autoconnect"] or _wifi_connected():
        return
    try:
        _load("wifi_manager").start_join()
    except Exception as error:
        print("Wi-Fi:", _clean(error))


def run(connect=True):
    """An app's key (or arrows + Enter) opens it; q (or Esc) leaves to the
    REPL, and so does mpremote/Thonny writing on USB.
    connect: join a saved Wi-Fi network (in the background)."""
    _ensure_screen()
    _activity()  # idle time from now, not from the last key before the REPL
    _apply_settings()
    gfx.begin()
    note = ""
    try:
        _guard()
        _loop(connect, _start_work())
    except _HostTakeover:
        note = " (USB host)"
    finally:
        _GUARD[0] = None  # before the light: the REPL has no lock
        _screen_on()  # a REPL needs a screen
        if "speed" in sys.modules:
            sys.modules["speed"].settle()  # left on purpose: not a bad start
        if _music_playing():
            sys.modules["music"].background_stop()  # nothing pumps it at the REPL
        gfx.end()  # never leave the REPL on the console
    print("REPL{}. Menu: import go".format(note))


def _loop(connect, said=""):
    if connect:
        _autoconnect()
    if _GUARD[0] is not None and _GUARD[0].shown:
        if READY_MS[0] is None:
            READY_MS[0] = _ticks_ms()
        try:
            _read_key(0)  # back once the PIN is in, or the screen off again
        except KeyboardInterrupt:
            return
    selected = 0
    hints = _hints()
    redraw = True
    status = _status_version()
    titled = _ticks_ms()
    minute = _minute()
    while True:
        if redraw:
            _draw(selected, hints)
            redraw = False
            titled = _ticks_ms()
            minute = _minute()
            if READY_MS[0] is None:
                READY_MS[0] = titled  # ticks start at 0 at power-on: the boot time
            if said:
                _notice(said)
                said = ""
                redraw = True
                continue
        try:
            key = _read_key(WAIT_MS)
        except KeyboardInterrupt:
            break
        if key is None:
            if status != _status_version():
                # joined (or left) a network, the clock set: hints and title
                status = _status_version()
                hints = _hints()
                redraw = True
            elif minute != _minute() or _ticks_diff(_ticks_ms(), titled) >= REFRESH_MS:
                minute = _minute()
                _hero()
                titled = _ticks_ms()
            continue
        if key in _BACK:
            break
        if key in ("up", "down", "left", "right"):
            old = selected
            selected = _step(selected, key)
            _move(old, selected, hints)
            continue
        if key == "enter":
            index = selected
        elif key in _KEY_INDEX:
            index = _KEY_INDEX[key]
        elif key in _SHORTCUTS:
            _launch(*_SHORTCUTS[key])
            hints = _hints()
            status = _status_version()
            redraw = True
            continue
        else:
            continue
        selected = index
        _launch(_APPS[index][3], _APPS[index][4])
        hints = _hints()
        status = _status_version()
        redraw = True


def ver():
    print("menu:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Menu --")
    print("run()         Open the launcher (q: REPL)")
    print("import go     Same, from the REPL")


def h():
    return help()
