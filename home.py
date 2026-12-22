"""Home: the Hue lights room by room and the Sonos speaker, over the home
network and nothing else. Both are found by themselves the first time; Hue
wants the button on its bridge pressed once. What was found is kept in
home_config.json, the bridge's key with it."""

import gc
import json

from pico_utils import check_wifi as _check_wifi, clean as _clean, clip as _clip, confirm as _confirm
from pico_utils import drawn as _drawn, footer as _footer, http_module as _http_module
from pico_utils import load_json, save_json, notice as _notice, poll_key as _poll_key
from pico_utils import read_key as _read_key, screen_header as _screen_header, sleep_ms as _sleep_ms
from pico_utils import screen_is_off as _screen_is_off
from pico_utils import select_list as _select_list, status_version as _status_version
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms, wait_key as _wait_key
from pico_utils import BCYAN, BGREEN, BLACK, BLUE, BMAGENTA, BWHITE, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-22.1"
CONFIG_FILE = "home_config.json"
HUE_FIND_URL = "https://discovery.meethue.com/"  # Philips: the bridges behind this connection
SONOS_PORT = 1400
TIMEOUT = 4
REFRESH_MS = 5000  # the screen looks again by itself
RETRY_MS = 60000  # ... and this often at what did not answer
FIND_MS = 2000  # the speakers have this long to say that they are here
PAIR_TRIES = 30  # seconds to press the bridge's button
STEP_LIGHT = 10  # percent a key press
STEP_VOLUME = 2
_AV = "urn:schemas-upnp-org:service:AVTransport:1"
_RC = "urn:schemas-upnp-org:service:RenderingControl:1"
_DP = "urn:schemas-upnp-org:service:DeviceProperties:1"
_QUIT = ("q", "Q", "esc", "eof")


def _config():
    config = load_json(CONFIG_FILE)
    return config if isinstance(config, dict) else {}


def _private(host):
    # What the network answers is only believed for an address of a home
    # network: the bridge's key goes there in clear.
    try:
        parts = [int(part) for part in host.split(".")]
    except (ValueError, AttributeError):
        return False
    if len(parts) != 4 or not all(0 <= part <= 255 for part in parts):
        return False
    return parts[0] == 10 or parts[:2] == [192, 168] or (parts[0] == 172 and 16 <= parts[1] <= 31)


# ── Hue ─────────────────────────────────────────


def find_hue():
    """The bridge's address, None when there is none here."""
    response = _http_module().get(HUE_FIND_URL, timeout=10, max_bytes=2048)
    try:
        found = response.json() if response.status_code == 200 else []
    finally:
        response.close()
    for bridge in found if isinstance(found, list) else ():
        host = bridge.get("internalipaddress") if isinstance(bridge, dict) else None
        if _private(host):
            return host
    return None


def _hue(hue, path, body=None):
    if not _private(hue["host"]):  # the key goes in clear
        raise ValueError("not an address of a home network")
    url = "http://{}/api/{}{}".format(hue["host"], hue["user"], path)
    net = _http_module()
    if body is None:
        response = net.get(url, timeout=TIMEOUT, max_bytes=49152)
    else:
        response = net.request("PUT", url, data=json.dumps(body), timeout=TIMEOUT, max_bytes=4096)
    try:
        if response.status_code != 200:
            raise OSError("HTTP {}".format(response.status_code))
        answer = response.json()
    finally:
        response.close()
        gc.collect()
    if isinstance(answer, list) and answer and "error" in answer[0]:
        error = answer[0]["error"]
        raise ValueError("unpaired" if error.get("type") == 1 else _clip(_clean(error.get("description", "?")), 40))
    return answer


def pair(host):
    """Ask the bridge for a key: the key, or None before its button is
    pressed."""
    body = json.dumps({"devicetype": "picocalc#toolkit"})
    response = _http_module().post("http://{}/api".format(host), data=body, timeout=TIMEOUT, max_bytes=2048)
    try:
        answer = response.json()
    finally:
        response.close()
    try:
        return str(answer[0]["success"]["username"])
    except (KeyError, IndexError, TypeError):
        return None


def rooms(hue):
    """[[id, name, on, percent]], the rooms by name; zones after them."""
    out = []
    for key, group in _hue(hue, "/groups").items():
        if group.get("type") not in ("Room", "Zone") or not group.get("lights"):
            continue
        level = group.get("action", {}).get("bri", 254)
        on = bool(group.get("state", {}).get("any_on"))
        out.append([key, _clean(group.get("name", "?")), on, max(1, (level * 100 + 127) // 254), group["type"]])
    out.sort(key=lambda room: (room[4] != "Room", room[1].lower()))
    return out


def light(hue, room, on=None, percent=None):
    """Switch a room or set its brightness (which switches it on); room is
    a row of rooms(), changed too."""
    if percent is not None:
        room[3] = max(1, min(100, percent))
        room[2] = True
        _hue(hue, "/groups/{}/action".format(room[0]), {"on": True, "bri": max(1, room[3] * 254 // 100)})
    else:
        _hue(hue, "/groups/{}/action".format(room[0]), {"on": on})
        room[2] = on


# ── Sonos ───────────────────────────────────────


def find_sonos():
    """The addresses of the Sonos speakers that answer on this network."""
    import socket

    ask = (
        b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
        b'MAN: "ssdp:discover"\r\nMX: 1\r\nST: urn:schemas-upnp-org:device:ZonePlayer:1\r\n\r\n'
    )
    found = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = _ticks_ms()
    try:
        sock.settimeout(0.3)
        for _ in range(3):  # no one repeats a datagram that got lost
            sock.sendto(ask, ("239.255.255.250", 1900))
        while _ticks_diff(_ticks_ms(), start) < FIND_MS and len(found) < 9:
            try:
                data, sender = sock.recvfrom(1024)
            except OSError:  # nobody for a moment
                continue
            if b"Sonos" in data and _private(sender[0]) and sender[0] not in found:
                found.append(sender[0])
    except OSError:
        pass
    finally:
        sock.close()
    return found


def _sonos(host, path, service, action, arguments=()):
    import pico_net

    url = "http://{}:{}{}/Control".format(host, SONOS_PORT, path)
    return pico_net.soap(url, service, action, arguments, TIMEOUT)


def _av(host, action, arguments=()):
    return _sonos(host, "/MediaRenderer/AVTransport", _AV, action, (("InstanceID", 0),) + arguments)


def speaker_name(host):
    import pico_net

    text = _sonos(host, "/DeviceProperties", _DP, "GetZoneAttributes")
    return _clean(_plain(pico_net.xml_value(text, "CurrentZoneName"))) or "Sonos"


def _plain(text):
    for name, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        text = text.replace(name, char)
    return text


def playing(host):
    """(state, title, artist, volume) of the speaker."""
    import pico_net

    value = pico_net.xml_value
    state = _clean(value(_av(host, "GetTransportInfo"), "CurrentTransportState"))
    text = _av(host, "GetPositionInfo")
    # the track's own XML comes escaped inside, its texts escaped twice
    track = _plain(value(text, "TrackMetaData"))
    title = _clean(_plain(_plain(value(track, "r:streamContent") or value(track, "dc:title"))))
    artist = _clean(_plain(_plain(value(track, "dc:creator"))))
    if value(text, "TrackURI").startswith("x-rincon:"):
        state, title, artist = "GROUPED", "Plays with another speaker", ""
    arguments = (("InstanceID", 0), ("Channel", "Master"))
    text = _sonos(host, "/MediaRenderer/RenderingControl", _RC, "GetVolume", arguments)
    try:
        volume = int(value(text, "CurrentVolume"))
    except ValueError:
        volume = 0
    return state, title, artist, volume


def set_volume(host, volume):
    volume = max(0, min(100, volume))
    arguments = (("InstanceID", 0), ("Channel", "Master"), ("DesiredVolume", volume))
    _sonos(host, "/MediaRenderer/RenderingControl", _RC, "SetVolume", arguments)
    return volume


def transport(host, action):
    """Play, Pause, Next or Previous."""
    _av(host, action, (("Speed", 1),) if action == "Play" else ())


# ── finding them ────────────────────────────────
# home_config.json: {"sonos": {"host", "name"}, "hue": {"host", "user"}}. The
# bridge stays there without a user until its button was pressed, and keeps
# its user when only its address changed.


def _pair_screen(host):
    # Until the bridge's button is pressed; None when nobody does
    _screen_header("Hue")
    gfx = _drawn()
    lines = ("Press the round button", "on the Hue bridge")
    if gfx is None:
        print(" ".join(lines) + " (q stops)")
    else:
        import icons

        gfx.card(30, 84, 260, 130)
        gfx.icon(icons.LIGHT, 136, 96, BYELLOW, 2)
        for i, line in enumerate(lines):
            gfx.center(line, 154 + i * 14, BWHITE)
        _footer((("q", "not now"),))
    for left in range(PAIR_TRIES, 0, -1):
        if gfx is not None:
            gfx.fill_rect(50, 192, 220, 8, BLUE)
            gfx.meter(50, 192, 220, left / PAIR_TRIES, BYELLOW)
        try:
            user = pair(host)
        except (OSError, ValueError):
            user = None
        if user:
            return user
        for _ in range(8):
            if _poll_key() in _QUIT:
                return None
            _sleep_ms(100)
    return None


def choose_sonos(config):
    """Look for the speakers here and keep one: the only one, or the one
    picked from a list. False when none answered."""
    _screen_header("Home")
    print("")
    print("Looking for a Sonos ...")
    found = []
    for host in find_sonos():
        if _poll_key() in _QUIT:  # one that does not answer takes seconds
            return True
        try:
            found.append((speaker_name(host), host, playing(host)[0] == "GROUPED"))
        except (OSError, ValueError):
            pass
    # One that follows another speaker takes no orders: left out, unless
    # nothing else is there.
    leaders = [item for item in found if not item[2]] or found
    if not leaders:
        return False
    pos = 0
    if len(leaders) > 1:
        pos = _select_list("Which speaker?", [item[0] for item in leaders])
        if pos is None:
            return True
    config["sonos"] = {"host": leaders[pos][1], "name": leaders[pos][0]}
    save_json(CONFIG_FILE, config)
    return True


def find_bridge(config):
    """The bridge's address, looked for again; its key stays. False when
    none answered."""
    _screen_header("Home")
    print("")
    print("Looking for a Hue bridge ...")
    gc.collect()
    try:
        host = find_hue()
    except (OSError, ValueError):
        host = None
    if host is None:
        return False
    hue = dict(config.get("hue") or {})
    hue["host"] = host
    config["hue"] = hue
    save_json(CONFIG_FILE, config)
    return True


def pair_bridge(config):
    """Ask for the bridge's button and keep the key."""
    user = _pair_screen(config["hue"]["host"])
    if user:
        config["hue"] = {"host": config["hue"]["host"], "user": user}
        save_json(CONFIG_FILE, config)
    return bool(user)


def find(config):
    """Look for what is not known yet. True when there is something to
    show."""
    if not config.get("sonos"):
        choose_sonos(config)
    if not config.get("hue"):
        find_bridge(config)
    if config.get("hue") and not config["hue"].get("user"):
        pair_bridge(config)
    return bool(config.get("sonos") or config.get("hue"))


# ── screen ──────────────────────────────────────
# The speaker on top, the rooms in two columns under it. place: 0 for the
# speaker, then the rooms.

_CARD_Y = 30
_CARD_H = 74
_GRID_Y = 110
_ROOM_H = 46
_COLS = 2
_ROWS = 4
_MOVES = {"up": -_COLS, "down": _COLS}


class _Screen:
    def __init__(self, config):
        self.config = config
        self.place = 0
        self.top = 0
        self.rooms = []
        self.sonos = None  # playing()'s answer, or a text
        self.trouble = ""  # the bridge's
        self.failed = [None, None]  # ticks when the speaker, the bridge did not answer
        self.gfx = _drawn()

    # what it says

    def look(self, again=False):
        """Ask the speaker and the bridge. again: one that did not answer is
        left alone for RETRY_MS, or it would hold the keys up each time."""
        config = self.config
        now = _ticks_ms()
        wait = [again and at is not None and 0 <= _ticks_diff(now, at) < RETRY_MS for at in self.failed]
        if config.get("sonos") and not wait[0]:
            self.failed[0] = None
            try:
                self.sonos = playing(config["sonos"]["host"])
            except (OSError, ValueError):
                self.sonos = "No answer"
                self.failed[0] = now
        if not (config.get("hue") or {}).get("user"):
            self.trouble = "not paired" if config.get("hue") else ""
        elif not wait[1]:
            self.failed[1] = None
            try:
                self.rooms = rooms(config["hue"])
                self.trouble = ""
            except (OSError, ValueError, AttributeError) as error:
                self.rooms = []
                self.trouble = "unpaired" if str(error) == "unpaired" else "no answer"
                self.failed[1] = now
        self.place = max(0 if config.get("sonos") else 1, min(self.place, len(self.rooms)))

    def draw(self):
        _screen_header("Home")
        self.keys()
        if self.gfx is None:
            return self.printed()
        self.speaker()
        self.grid()

    def keys(self):
        if self.place:
            pairs = (("Enter", "on/off"), ("-+", "light"), ("0", "all off"))
        else:
            pairs = (("Enter", "play"), ("←→", "track"), ("-+", "volume"))
        _footer(pairs + (("r", "find"), ("q", "back")))

    def printed(self):
        if self.config.get("sonos"):
            words = self.sonos or "asking ..."
            if type(words) is tuple:
                words = "{0} {1} {2}, volume {3}".format(*words)
            print("{}{}: {}".format("> " if not self.place else "  ", self.config["sonos"]["name"], words))
        for i, room in enumerate(self.rooms):
            state = "{}%".format(room[3]) if room[2] else "off"
            print("{}{}: {}".format("> " if self.place == i + 1 else "  ", room[1], state))
        if self.trouble:
            print("Hue:", self.trouble)

    def speaker(self):
        import icons

        gfx = self.gfx
        chosen = self.place == 0
        if not self.config.get("sonos"):
            gfx.card(6, _CARD_Y, 308, _CARD_H)
            gfx.icon(icons.SPEAKER, 18, _CARD_Y + 24, GREY)
            return gfx.text("No Sonos here: r looks again", 56, _CARD_Y + 30, GREY)
        gfx.frame(6, _CARD_Y, 308, _CARD_H, BCYAN if chosen else BLUE, BLUE)
        name = _clip(self.config["sonos"]["name"], 24)
        if type(self.sonos) is not tuple:
            gfx.icon(icons.SPEAKER, 18, _CARD_Y + 13, GREY, 2)
            gfx.title(name, 78, _CARD_Y + 14)
            return gfx.text(self.sonos or "asking ...", 78, _CARD_Y + 36, GREY)
        state, title, artist, volume = self.sonos
        on = state in ("PLAYING", "TRANSITIONING")
        gfx.icon(icons.SPEAKER, 18, _CARD_Y + 13, BMAGENTA if on else GREY, 2)
        gfx.text(name, 78, _CARD_Y + 6, GREY)
        words = {"PLAYING": "playing", "TRANSITIONING": "starting", "PAUSED_PLAYBACK": "paused"}.get(state, "")
        gfx.right(words, 302, _CARD_Y + 6, BGREEN if on else GREY)
        gfx.title(_clip(title or "Nothing playing", 28), 78, _CARD_Y + 20)
        gfx.text(_clip(artist, 37), 78, _CARD_Y + 38, WHITE)
        gfx.meter(78, _CARD_Y + 57, 180, volume / 100, BMAGENTA)
        gfx.right(str(volume), 302, _CARD_Y + 54, WHITE)

    def grid(self):
        gfx = self.gfx
        gfx.fill_rect(0, _GRID_Y - 4, gfx.WIDTH, _ROWS * _ROOM_H + 6, BLACK)
        if not self.rooms:
            import icons

            if self.trouble == "unpaired":
                said = ("The bridge forgot this PicoCalc", "Press r to pair them again")
            elif self.trouble == "not paired":
                said = ("Hue bridge found, not paired yet", "Press r, then its round button")
            elif self.trouble:
                said = ("The Hue bridge does not answer", "Press r to look for it again")
            elif self.config.get("hue"):
                said = ("No room on the bridge yet", "Make them in the Hue app")
            else:
                said = ("No Hue lights yet", "Press r, then the bridge's round button")
            gfx.icon(icons.LIGHT, 136, _GRID_Y + 24, GREY, 2)
            gfx.center(said[0], _GRID_Y + 86, WHITE)
            return gfx.center(said[1], _GRID_Y + 102, GREY)
        row = (self.place - 1) // _COLS if self.place else 0
        self.top = max(0, min(self.top, row), row - _ROWS + 1)
        for i in range(self.top * _COLS, min(len(self.rooms), (self.top + _ROWS) * _COLS)):
            self.room(i)
        rows = (len(self.rooms) + _COLS - 1) // _COLS
        if rows > _ROWS:
            size = _ROWS * _ROOM_H // rows
            gfx.fill_rect(318, _GRID_Y + self.top * _ROOM_H * _ROWS // rows, 2, size, GREY)

    def room(self, i):
        import icons

        row = i // _COLS - self.top
        if not 0 <= row < _ROWS:
            return
        gfx = self.gfx
        x = 6 + i % _COLS * 156
        y = _GRID_Y + row * _ROOM_H
        _, name, on, level, _ = self.rooms[i]
        gfx.frame(x, y, 152, _ROOM_H - 4, BCYAN if self.place == i + 1 else BLUE, BLUE)
        gfx.icon(icons.LIGHT, x + 7, y + 9, BYELLOW if on else GREY)
        gfx.text(_clip(name, 18), x + 38, y + 7, BWHITE if on else GREY)
        if on:
            gfx.meter(x + 38, y + 27, 72, level / 100, BYELLOW)
            gfx.right("{}%".format(level), x + 144, y + 24, WHITE)
        else:
            gfx.text("off", x + 38, y + 23, GREY)

    # what the keys do

    def move(self, key):
        first = 0 if self.config.get("sonos") else 1
        place = self.place
        if place == 0:
            place = 1 if key == "down" else 0
        elif key in _MOVES:
            place += _MOVES[key]
            if place < 1:
                place = first if first == 0 else self.place
        else:
            place += 1 if key == "right" else -1
        if not first <= place <= len(self.rooms):
            # from a full row down to a shorter last one
            place = len(self.rooms) if key == "down" and self.rooms else self.place
        old, self.place = self.place, place
        if old == place:
            return
        if self.gfx is None:
            return self.draw()
        top = self.top
        row = (place - 1) // _COLS if place else 0
        if not top <= row < top + _ROWS:
            self.grid()
        else:
            for i in (old, place):
                if i:
                    self.room(i - 1)
        if not old or not place:
            self.speaker()
            self.keys()

    def press(self, key):
        """Enter and the level keys on what is chosen."""
        if self.place > len(self.rooms):
            return  # no room to press
        try:
            if self.place:
                self._press_room(key)
            elif type(self.sonos) is tuple:
                self._press_speaker(key)
        except (OSError, ValueError) as error:
            self._refused(str(error))
            return
        if self.gfx is None:
            self.draw()
        elif self.place:
            self.room(self.place - 1)
        else:
            self.speaker()

    def _press_room(self, key):
        room = self.rooms[self.place - 1]
        hue = self.config["hue"]
        if key == "enter":
            light(hue, room, not room[2])
        elif room[2] or key == "+":  # minus does not switch a dark room on
            level = room[3] if room[2] else 0
            light(hue, room, percent=max(1, level + (STEP_LIGHT if key == "+" else -STEP_LIGHT)))

    def _press_speaker(self, key):
        host = self.config["sonos"]["host"]
        state, title, artist, volume = self.sonos
        if key == "enter":
            on = state in ("PLAYING", "TRANSITIONING")
            transport(host, "Pause" if on else "Play")
            self.sonos = ("PAUSED_PLAYBACK" if on else "TRANSITIONING", title, artist, volume)
        elif key in ("left", "right"):
            transport(host, "Next" if key == "right" else "Previous")
            self.sonos = playing(host)
        else:
            volume = set_volume(host, volume + (STEP_VOLUME if key == "+" else -STEP_VOLUME))
            self.sonos = (state, title, artist, volume)

    def _refused(self, reason):
        if self.place:
            words = ("The Hue bridge did not do it", _clip(reason, 40))
        elif "HTTP" in reason:
            words = ("The speaker cannot do that now", "start something from the Sonos app first")
        else:
            words = ("The speaker does not answer", "")
        _notice(words[0], words[1], 4000)
        self.look()
        self.draw()

    def all_off(self):
        if not self.rooms or not _confirm("Switch every light off?"):
            return self.draw()
        try:
            _hue(self.config["hue"], "/groups/0/action", {"on": False})
            for room in self.rooms:
                room[2] = False
        except (OSError, ValueError) as error:
            return self._refused(str(error))
        self.draw()


    def search(self):
        """r: look for whatever is missing, has moved or wants pairing; with
        the speaker chosen and no trouble, for another one too."""
        config = self.config
        hue = config.get("hue")
        if type(self.sonos) is not tuple or not (self.place or self.trouble):
            if not choose_sonos(config):
                _notice("No Sonos answers on this network", "", 4000)
        if not hue or self.trouble == "no answer":
            if not find_bridge(config):
                _notice("No Hue bridge answers on this network", "", 4000)
        hue = config.get("hue")
        if hue and (not hue.get("user") or self.trouble == "unpaired"):
            if not pair_bridge(config):
                _notice("Not paired", "r tries again", 4000)
        self.trouble = ""
        self.sonos = None
        self.place = 0
        self.draw()
        self.look()
        self.draw()


def show():
    """The home's screen."""
    _screen_header("Home")
    if not _check_wifi():
        _wait_key()
        return None
    config = _config()
    if not (config.get("sonos") or config.get("hue")) and not find(config):
        print("")
        print("Nothing found on this network.")
        _wait_key()
        return None
    screen = _Screen(config)
    screen.draw()
    screen.look()
    screen.draw()
    status = _status_version()
    while True:
        try:
            key = _read_key(REFRESH_MS)
        except KeyboardInterrupt:
            return None
        if key in _QUIT:
            return None
        if key is None:
            if _screen_is_off():
                continue  # nobody looks; Wi-Fi may be off too
            before = (screen.sonos, screen.rooms, screen.trouble)
            screen.look(status == _status_version())  # a new link: ask everyone
            status = _status_version()
            if (screen.sonos, screen.rooms, screen.trouble) != before:
                screen.draw()
        elif key in ("=", "+"):
            screen.press("+")
        elif key in ("-", "_", "enter", " "):
            screen.press("enter" if key in ("enter", " ") else "-")
        elif key in ("left", "right") and not screen.place:
            screen.press(key)
        elif key in (",", ".", "<", ">"):
            if not screen.place:
                screen.press("left" if key in (",", "<") else "right")
        elif key in ("up", "down", "left", "right"):
            screen.move(key)
        elif key == "0":
            screen.all_off()
        elif key == "r":
            screen.search()


# ── standard ────────────────────────────────────


def ver():
    print("home:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Home (Hue, Sonos) --")
    print("show()  s()   Rooms and the speaker")
    print("find_sonos()  find_hue()   Their addresses")
    print("choose_sonos(config)       Another speaker")


def h():
    return help()


s = show
