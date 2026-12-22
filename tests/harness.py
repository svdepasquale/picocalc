# Shared part of the host-side checks. One file per area imports it:
#   test_core.py    pico_utils, menu, go, main, default_style
#   test_gfx.py     gfx, its console, fonts, icons, themes
#   test_screens.py the apps' drawn screens: nothing off the screen, the keys
#   test_net.py     wifi_manager, weather, pico_utils' network helpers
#   test_standby.py Wi-Fi off in standby and back on waking (pico_utils, wifi_manager)
#   test_ai.py      ai_chat (Claude and OpenAI-compatible servers)
#   test_news.py    rss_news (its feeds), notes
#   test_miniflux.py  rss_news' Miniflux side: unread entries, digests
#   test_tools.py   files, apps, scientific_calc
#   test_reader.py  the reader: texts of any size, up and down; tools/to_text.py
#   test_hw.py      synthesizer, clock_ntp, sys_status, tools/stop_refresh.py
#   test_games.py   the games list and scores, the key pad, Snake, Tetris, Space Raid
#   test_os.py      pico_utils' OS layer: settings, power, idle
#   test_lock.py    lock: the PIN, and that no key passes it
#   test_music.py   music: WAV, conversion, playback on a DMA model, background
#   test_http.py    pico_net
#   test_home.py    home (Hue, Sonos), router
#   test_homelab.py homelab
#   test_speed.py   speed, batlog
#   test_transfer.py  the transfer server
#   test_cal.py     the calendar
# Run one from the repo root with either interpreter:
#   python3 tests/test_core.py
#   micropython tests/test_core.py
# python3 tests/run_all.py runs them all. On the device tools/test_device.sh puts
# this file in front of each area file and runs the result (the device compiles
# a script in RAM: one 110 KB file raised MemoryError), so nothing here may rely
# on being imported. The area files take its names with `import *`, which skips
# the ones that start with an underscore: whatever they use here is public.
# No hardware needed: machine/network/picocalc are stubbed where used.

# On the device the REPL's globals outlive a run (tools/test_device.sh resets
# between files anyway): no test of an earlier file may run again here.
for _name in [k for k in globals() if k.startswith("test_")]:
    del globals()[_name]

# io, os, sys and pu reach the area files through import *
import io
import os
import sys

try:
    HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
except NameError:  # mpremote run: executed on the device, modules in /
    HERE = "."
sys.path.insert(0, HERE + "/..")

import pico_utils as pu

TMP = HERE + "/_tmp_test.json"
FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(name)
        print("FAIL", name, "\n  got: ", repr(got), "\n  want:", repr(want))


def plain(text):
    # without the colour codes paint() adds
    out = ""
    for i, part in enumerate(text.split("\x1b[")):
        out += part if i == 0 else part[part.find("m") + 1 :]
    return out


# scratch files and folders, all tests/_tmp_* (git ignores them)


def rm_tmp(path):
    for p in (path, path + ".tmp", path + ".bak"):
        try:
            os.remove(p)
        except OSError:
            pass


def write_file(path, text):
    with open(path, "w") as f:
        f.write(text)


def rm_tree(path):
    try:
        names = os.listdir(path)
    except OSError:
        return
    for name in names:
        full = path + "/" + name
        try:
            os.remove(full)
        except OSError:
            rm_tree(full)
    os.rmdir(path)


# module attributes stubbed for a test and put back after it

# What swap() records for an attribute the module has no value for: a plain
# None would be indistinguishable from an attribute whose real value is None.
MISSING = object()


def swap(module, attrs):
    # Stub module attributes; returns what unswap() puts back (MISSING: a
    # builtin such as open or print, whose stub is deleted again). A name
    # the module does not have is a typo or an old name: only the builtins
    # a test shadows on purpose may be new.
    old = {}
    for name in attrs:
        if not hasattr(module, name) and name not in ("open", "print", "bytearray"):
            raise AttributeError(name)
        old[name] = getattr(module, name, MISSING)
        setattr(module, name, attrs[name])
    return old


def unswap(module, old):
    for name in old:
        if old[name] is MISSING:
            delattr(module, name)
        else:
            setattr(module, name, old[name])


# keys: feed raw bytes the way the PicoCalc driver emits them


class KeyScript:
    def __init__(self, data):
        self.data = list(data)

    def __call__(self, timeout_ms=None):
        if self.data:
            return self.data.pop(0)
        if timeout_ms is None:
            raise RuntimeError("script exhausted")
        return None


def keys_from(data):
    script = KeyScript(data)
    pu._key_byte = script
    return script


REAL_KEY_BYTE = pu._key_byte


# a terminal that records what is drawn on it


class FakeVt:
    def __init__(self):
        self.drawn = []

    def wr(self, text):
        self.drawn.append(text)
        return len(text)


# the HTTP side of rss_news, ai_chat and weather: a socket-like body, a
# response over it and a requests module that answers from a script


class ChunkRaw:
    # A response body handed out in small chunks, like a socket.
    def __init__(self, data, chunk=7):
        self.data = data
        self.chunk = chunk
        self.pos = 0

    def readinto(self, buf):
        piece = self.data[self.pos : self.pos + min(self.chunk, len(buf))]
        buf[: len(piece)] = piece
        self.pos += len(piece)
        return len(piece)


class HttpResponse:
    def __init__(self, status, body=b"", chunk=64, raw=None):
        self.status_code = status
        self.raw = raw or ChunkRaw(body, chunk)
        self.closed = False

    def json(self):
        import json as _json

        return _json.loads(self.raw.data)

    def close(self):
        self.closed = True


class ScriptedRequests:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


class FailingRequests:
    def __init__(self, error):
        self.error = error
        self.calls = 0

    def request(self, method, url, **kw):
        self.calls += 1
        raise self.error


class CutRaw:
    # hands out `data`, then the connection drops
    def __init__(self, data, error):
        self.data, self.error = data, error

    def readinto(self, buf):
        if not self.data:
            raise self.error
        n = min(len(buf), len(self.data))
        buf[:n] = self.data[:n]
        self.data = self.data[n:]
        return n


class Answer:
    def __init__(self, data, status=200):
        self.data = data
        self.status_code = status

    def json(self):
        return self.data

    @property
    def text(self):
        return self.data

    def close(self):
        pass


class Net:
    """http_module(): hands out the answers in turn, keeps what was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def request(self, method, url, **kwargs):
        self.asked.append((method, url, kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, Answer) else Answer(answer)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


# the radio: wifi_manager's tests and the standby's


class FakeWlan:
    # network.WLAN(STA_IF) on cyw43: scan() hands out `items`; connect()
    # reaches the status `reach` gives that SSID (default: still joining).
    def __init__(self, items=(), reach=None, up=True, linked=False):
        self.items = list(items)
        self.reach = reach or {}
        self.up = up
        self.state = 3 if linked else 0
        self.joins = []
        self.scans = 0

    def active(self, on=None):
        if on is None:
            return self.up
        self.up = bool(on)

    def scan(self):
        self.scans += 1
        return self.items

    def connect(self, ssid, key):
        self.joins.append((ssid, key))
        self.state = self.reach.get(ssid, 1)

    def disconnect(self):
        self.state = 0

    def status(self):
        return self.state

    def isconnected(self):
        return self.state == 3

    def ifconfig(self):
        return ("10.0.0.7", "255.255.255.0", "10.0.0.1", "10.0.0.1")

    def config(self, key):
        return self.joins[-1][0] if self.joins else ""


class FakeNetwork:
    # the network module of the rp2 port: cyw43 link states as STAT_*
    STA_IF = 0
    STAT_IDLE = 0
    STAT_CONNECTING = 1
    STAT_GOT_IP = 3
    STAT_CONNECT_FAIL = -1
    STAT_NO_AP_FOUND = -2
    STAT_WRONG_PASSWORD = -3

    def __init__(self, wlan):
        self.wlan = wlan

    def WLAN(self, interface):
        return self.wlan


# gfx drawing on a display that records the calls: the gfx and console tests of
# test_gfx.py, test_screens.py, the games and the apps test of test_tools.py use it


class FakeDisplay:
    def __init__(self):
        self.calls = []

    def fill_rect(self, x, y, w, h, c):
        self.calls.append(("fill_rect", x, y, w, h, c))

    def hline(self, x, y, w, c):
        self.calls.append(("hline", x, y, w, c))

    def vline(self, x, y, h, c):
        self.calls.append(("vline", x, y, h, c))

    def text(self, s, x, y, c):
        self.calls.append(("text", s, x, y, c))

    def blit(self, src, x, y, key=-1, palette=None):
        self.calls.append(("blit", x, y))

    def line(self, x0, y0, x1, y1, c):
        self.calls.append(("line", x0, y0, x1, y1, c))

    def rect(self, x, y, w, h, c, fill=False):
        self.calls.append(("rect", x, y, w, h, c))

    def pixel(self, x, y, c=None):
        return 0


def with_display(body):
    import gfx

    saved = (gfx.surface, gfx._terminal, gfx._clear_screen, gfx._status_parts, gfx._move_up)
    fake = FakeDisplay()
    vt = FakeVt()
    try:
        gfx.surface = lambda: fake
        gfx._terminal = lambda: vt
        gfx._clear_screen = lambda: vt.drawn.append("<clear>")
        gfx._status_parts = lambda: ("12:34", True, (87, False), "")
        gfx._move_up = lambda fb, dst, src, n: fake.calls.append(("move_up", dst, src, n))
        body(fake, vt)
    finally:
        gfx.surface, gfx._terminal, gfx._clear_screen, gfx._status_parts, gfx._move_up = saved
        gfx._FB[0] = None
        pu._CONSOLE[0] = None


def run(namespace, after=None):
    # every test_* callable of an area file, in name order; after() goes
    # between them
    tests = [(k, v) for k, v in sorted(namespace.items()) if k.startswith("test_") and callable(v)]
    for name, fn in tests:
        if sys.platform == "rp2":
            print(".. " + name)  # a run that hangs on the device shows where
        try:
            fn()
        except Exception as error:
            FAILS.append(name)
            print("ERROR", name, repr(error))
        if after is not None:
            after()
    print("{} tests, {} failed".format(len(tests), len(FAILS)))
    # On the device sys.exit() in the raw REPL soft-resets MicroPython: the
    # stock terminal comes back and the next mpremote connection stalled
    # (power cycle). tools/test_device.sh reads the summary line instead.
    if FAILS and sys.platform != "rp2":
        sys.exit(1)
