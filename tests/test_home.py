try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for what talks to the house and to the homelab: home (Hue and
# Sonos), homelab and router, against made-up answers.
#   python3 tests/test_home.py
#   micropython tests/test_home.py

import json

import home
import homelab
import router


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


HUE = {"host": "10.0.0.3", "user": "key"}


# ── Hue ─────────────────────────────────────────


def test_find_hue():
    cases = (
        ([{"internalipaddress": "192.168.0.9"}], "192.168.0.9"),
        ([], None),
        ({"error": "x"}, None),
        ([{"internalipaddress": "203.0.113.9"}], None),  # not at home: no key goes there
        ([{"internalipaddress": "10.0.0.9/../x"}], None),
        ([{}], None),
    )
    for found, want in cases:
        net = Net(found)
        saved = swap(home, {"_http_module": lambda: net})
        try:
            check("bridge in {}".format(found), home.find_hue(), want)
        finally:
            unswap(home, saved)
    hosts = ("10.1.2.3", "172.16.0.1", "172.32.0.1", "192.168.1.256", "1.2.3", "", None)
    check("home addresses", [home._private(h) for h in hosts], [True, True, False, False, False, False, False])


def test_pair():
    for answer, want in (
        ([{"error": {"type": 101, "description": "link button not pressed"}}], None),
        ([{"success": {"username": "abc"}}], "abc"),
        ({}, None),
    ):
        net = Net(answer)
        saved = swap(home, {"_http_module": lambda: net})
        try:
            check("pairing", home.pair("10.0.0.3"), want)
        finally:
            unswap(home, saved)


def test_rooms_and_lights():
    groups = {
        "1": {"name": "kitchen", "type": "Room", "lights": ["1"], "state": {"any_on": True}, "action": {"bri": 254}},
        "2": {"name": "Bedroom", "type": "Room", "lights": ["2"], "state": {"any_on": False}, "action": {"bri": 1}},
        "3": {"name": "All of it", "type": "Zone", "lights": ["1", "2"], "state": {"any_on": True}, "action": {}},
        "4": {"name": "TV", "type": "Entertainment", "lights": ["1"]},
        "5": {"name": "Empty", "type": "Room", "lights": []},
    }
    net = Net(groups, [{"success": {}}], [{"success": {}}], [{"error": {"type": 1, "description": "unauthorized user"}}])
    saved = swap(home, {"_http_module": lambda: net})
    try:
        rooms = home.rooms(HUE)
        want = [["2", "Bedroom", False, 1], ["1", "kitchen", True, 100], ["3", "All of it", True, 100]]
        check("rooms by name, then zones", [room[:4] for room in rooms], want)
        home.light(HUE, rooms[0], True)
        home.light(HUE, rooms[1], percent=130)
        sent = [(a[0], a[1], json.loads(a[2]["data"])) for a in net.asked[1:]]
        want = [
            ("PUT", "http://10.0.0.3/api/key/groups/2/action", {"on": True}),
            ("PUT", "http://10.0.0.3/api/key/groups/1/action", {"on": True, "bri": 254}),
        ]
        check("what the bridge is told", sent, want)
        check("and the row follows", (rooms[0][2], rooms[1][3]), (True, 100))
        try:
            home.rooms(HUE)
            got = ""
        except ValueError as error:
            got = str(error)
        check("a key it no longer knows", got, "unpaired")
    finally:
        unswap(home, saved)


# ── Sonos ───────────────────────────────────────


def test_playing():
    import pico_net

    track = "&lt;item&gt;&lt;dc:title&gt;Rock &amp;amp; Roll&lt;/dc:title&gt;&lt;dc:creator&gt;Some One&lt;/dc:creator&gt;&lt;/item&gt;"
    said = {
        "GetTransportInfo": "<CurrentTransportState>PLAYING</CurrentTransportState>",
        "GetPositionInfo": "<TrackMetaData>" + track + "</TrackMetaData><TrackURI>x:1</TrackURI>",
        "GetVolume": "<CurrentVolume>17</CurrentVolume>",
    }
    asked = []

    def soap(url, service, action, arguments=(), timeout=5):
        asked.append((action, dict(arguments)))
        return said.get(action, "")

    real = pico_net.soap
    pico_net.soap = soap
    try:
        check("title, artist, volume", home.playing("10.0.0.2"), ("PLAYING", "Rock & Roll", "Some One", 17))
        said["GetPositionInfo"] = "<TrackMetaData/><TrackURI>x-rincon:RINCON_1</TrackURI>"
        check("grouped", home.playing("10.0.0.2")[0], "GROUPED")
        said["GetVolume"] = ""
        check("nothing to read", home.playing("10.0.0.2")[3], 0)
        del asked[:]
        check("the volume has ends", (home.set_volume("h", 140), home.set_volume("h", -3)), (100, 0))
        check("as sent", [a[1]["DesiredVolume"] for a in asked], [100, 0])
        home.transport("h", "Play")
        home.transport("h", "Pause")
        check("play has a speed", asked[-2:], [("Play", {"InstanceID": 0, "Speed": 1}), ("Pause", {"InstanceID": 0})])
    finally:
        pico_net.soap = real


def _moves(count, sonos=True):
    config = {"hue": HUE}
    if sonos:
        config["sonos"] = {"host": "10.0.0.2", "name": "Room"}
    s = home._Screen(config)
    s.gfx = None
    s.draw = lambda: None
    s.rooms = [[str(i), "r", False, 1, "Room"] for i in range(count)]
    s.place = 0 if sonos else 1
    out = []

    def go(*keys):
        for key in keys:
            s.move(key)
        out.append(s.place)

    return s, go, out


def test_moves():
    _, go, out = _moves(5)
    go("up")
    go("down")  # the first room
    go("right")
    go("down")
    go("down")  # from 4 to the one room of the last row
    go("down")
    go("right")
    go("up")
    go("up", "up")  # back on the speaker
    check("with five rooms", out, [0, 1, 2, 4, 5, 5, 5, 3, 0])
    _, go, out = _moves(2, False)
    go("up")
    go("left")
    go("right")
    check("no speaker: the first room is the top", out, [1, 1, 2])
    _, go, out = _moves(0)
    go("down")
    check("no room", out, [0])


def test_keys_on_a_room():
    s, _, _ = _moves(1)
    told = []
    saved = swap(home, {"light": lambda hue, room, on=None, percent=None: told.append((on, percent))})
    try:
        s.place = 1
        s.press("enter")
        s.press("-")  # dark: nothing to lower
        s.press("+")
        s.rooms[0][2:4] = [True, 95]
        s.press("+")
        s.press("-")
        check("what it asks", told, [(True, None), (None, 10), (None, 105), (None, 85)])
    finally:
        unswap(home, saved)


# ── homelab ─────────────────────────────────────


def test_wake_packet():
    packet = homelab.magic_packet("00:11:22:aa:bb:cc")
    check("six ff, sixteen addresses", (len(packet), packet[:8]), (102, b"\xff" * 6 + b"\x00\x11"))
    check("dashes too", homelab.magic_packet("00-11-22-AA-BB-CC"), packet)
    check("not an address", [homelab.magic_packet(m) for m in ("", "00:11", "zz:11:22:33:44:55")], [None] * 3)
    check("broadcast", homelab._broadcast("10.0.5.7", "255.255.252.0"), "10.0.7.255")


def test_metrics():
    rows = [{"metric": {"p": str(i)}, "value": [1, v]} for i, v in ((0, "12.5"), (3, "2"), (4, "NaN"), (9, "1"))]
    net = Net({"data": {"result": rows}})
    saved = swap(homelab, {"_http_module": lambda: net})
    config = {"metrics": {"url": "https://m.example/api/prom/", "user": "1", "token": "t"}}
    try:
        check("each in its place", homelab.metrics(config), [12.5, None, None, 2.0, None, None])
        method, url, kwargs = net.asked[0]
        check("where", (method, url), ("POST", "https://m.example/api/prom/api/v1/query"))
        check("the token in a header, not in the address", kwargs["headers"]["Authorization"], "Basic MTp0")
        check("one query, as a form", (kwargs["data"][:6], "+" in kwargs["data"], " " in kwargs["data"]), ("query=", False, False))
        net.answers = [Answer("", 401)]
        try:
            homelab.metrics(config)
            got = ""
        except ValueError as error:
            got = str(error)
        check("a refused token is said", got, "the token is refused")
    finally:
        unswap(homelab, saved)
    check("form text", homelab._quote("a b+\xe8"), "a%20b%2B%C3%A8")


def _pull(name, state):
    commits = {"nodes": [{"commit": {"statusCheckRollup": state and {"state": state}}}]}
    return {"title": "t\x1b[2J", "number": 7, "repository": {"name": name}, "commits": commits}


def test_github():
    def repo(name, state):
        return {"name": name, "defaultBranchRef": {"target": {"statusCheckRollup": state and {"state": state}}}}

    answer = {
        "data": {
            "search": {"issueCount": 3, "nodes": [_pull("one", "SUCCESS"), _pull("two", None), {}]},
            "viewer": {"repositories": {"nodes": [repo("a", "FAILURE"), repo("b", None), {"name": "c", "defaultBranchRef": None}]}},
        }
    }
    net = Net(answer, {"errors": [{"message": "Bad \x1b[2Jthing"}]})
    saved = swap(homelab, {"_http_module": lambda: net})
    try:
        count, pulls, failed = homelab.github({"github": {"token": "t"}})
        check("counted", (count, failed), (3, ["a"]))
        check("the pull requests", [(p[0], p[1], p[3]) for p in pulls], [("one", 7, "SUCCESS"), ("two", 7, "")])
        check("no control codes from a title", "\x1b" in pulls[0][2], False)
        try:
            homelab.github({"github": {"token": "t"}})
            got = ""
        except ValueError as error:
            got = str(error)
        check("GitHub's own reason", (got[:3], "\x1b" in got), ("Bad", False))
    finally:
        unswap(homelab, saved)


# ── router ──────────────────────────────────────


def test_router():
    import pico_net

    said = {
        "GetStatusInfo": "<NewConnectionStatus>Connected</NewConnectionStatus><NewUptime>93784</NewUptime>",
        "GetCommonLinkProperties": "<NewWANAccessType>DSL</NewWANAccessType>"
        "<NewLayer1UpstreamMaxBitRate>2250000</NewLayer1UpstreamMaxBitRate>"
        "<NewLayer1DownstreamMaxBitRate>20700000</NewLayer1DownstreamMaxBitRate>",
        "GetAddonInfos": "<NewByteSendRate>125</NewByteSendRate><NewByteReceiveRate>250000</NewByteReceiveRate>",
    }
    real = pico_net.soap
    pico_net.soap = lambda url, service, action, arguments=(), timeout=5: said[action]
    try:
        check("the line", router.line("10.0.0.1"), (True, 93784, "DSL", 20700000, 2250000))
        check("now, in bits", router.traffic("10.0.0.1"), (2000000, 1000))
    finally:
        pico_net.soap = real
    check("rates", [router.speed(n) for n in (850000, 20700000, 250000000)], ["850 kbit", "20.7 Mbit", "250 Mbit"])
    check("how long", (router.since(93784), router.since(3700)), ("1d 2h", "1h 1m"))


run(globals())
