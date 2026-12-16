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
        (["x"], None),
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


def test_search():
    # r finds what is missing; it never costs the bridge's key
    hue = {"host": "10.0.0.3", "user": "key"}
    sonos = {"host": "10.0.0.2", "name": "Room"}
    state = {"bridge": "10.0.0.9", "speakers": ["10.0.0.2"], "user": "new"}
    kept = []
    said = []

    def find_hue():
        if state["bridge"] is None:
            raise OSError(-2)
        return state["bridge"]

    def playing(host):
        return ("GROUPED" if host.endswith("4") else "STOPPED", "", "", 5)

    def rooms(h):
        if state["trouble"]:
            raise (ValueError if state["trouble"] == "unpaired" else OSError)(state["trouble"])
        return []

    changed = {"find_hue": find_hue, "find_sonos": lambda: state["speakers"], "speaker_name": lambda h: "R" + h[-1]}
    changed.update({"playing": playing, "rooms": rooms, "_notice": lambda *a: said.append(a[0])})
    changed.update({"save_json": lambda path, c: kept.append(dict(c)), "_pair_screen": lambda h: state["user"]})
    changed.update({"_screen_header": lambda *a: None, "_footer": lambda *a: None})
    changed["_select_list"] = lambda title, names: names.index("R5") if "R5" in names else 0
    saved = swap(home, changed)

    def search(config, trouble, place=1):
        state["trouble"] = trouble
        s = home._Screen(config)
        s.look()
        s.place = place
        state["trouble"] = ""
        s.search()
        return config

    try:
        got = search({"hue": dict(hue), "sonos": sonos}, "no answer")
        check("the bridge moved: same key", got["hue"], {"host": "10.0.0.9", "user": "key"})
        state["bridge"] = None
        got = search({"hue": dict(hue), "sonos": sonos}, "no answer")
        check("not found: nothing lost", (got["hue"], said[-1]), (hue, "No Hue bridge answers on this network"))
        state["bridge"] = "10.0.0.9"
        got = search({"hue": dict(hue), "sonos": sonos}, "unpaired")
        check("forgotten by the bridge: a new key", got["hue"], {"host": "10.0.0.3", "user": "new"})
        state["user"] = None
        got = search({"sonos": sonos}, "")
        check("button not pressed: the bridge is kept", (got["hue"], said[-1]), ({"host": "10.0.0.9"}, "Not paired"))
        s = home._Screen(got)
        s.look()
        check("and the screen says so", s.trouble, "not paired")
        state["speakers"] = ["10.0.0.4", "10.0.0.2", "10.0.0.5"]
        got = search({"hue": hue, "sonos": sonos}, "", 0)
        check("another speaker picked, no follower", got["sonos"], {"host": "10.0.0.5", "name": "R5"})
        state["bridge"] = None
        got = search({"sonos": sonos}, "", 0)
        check("without a bridge too", (got["sonos"]["host"], got.get("hue")), ("10.0.0.5", None))
        state["speakers"] = []
        got = search({"hue": hue, "sonos": sonos}, "", 0)
        check("none answers: the old one stays", got["sonos"], sonos)
    finally:
        unswap(home, saved)


def test_look_again():
    asked = []
    now = [0]

    def playing(host):
        asked.append(now[0])
        raise OSError(110)

    saved = swap(home, {"playing": playing, "_ticks_ms": lambda: now[0]})
    try:
        s = home._Screen({"sonos": {"host": "h", "name": "n"}})
        s.look()
        for now[0] in (5000, 10000, home.RETRY_MS, home.RETRY_MS + 5000):
            s.look(True)
        check("one that is off is asked once a minute", asked, [0, home.RETRY_MS])
        s.look()
        check("or when told to", len(asked), 3)
    finally:
        unswap(home, saved)


def test_nothing_to_press():
    s = home._Screen({"hue": HUE})
    s.place = 1
    for key in ("enter", "+", "-"):
        s.press(key)
    check("no room, no error", s.rooms, [])


# ── homelab ─────────────────────────────────────


def test_stray_keys():
    # a key held from the launcher does not stop the loading
    pressed = [" ", "1", "q"]
    config = {"boxes": [{"host": "a"}, {"host": "b", "port": "x"}], "github": {"token": "t"}}
    saved = swap(homelab, {"box_up": lambda h, p: True, "_poll_key": lambda: pressed.pop(0), "github": lambda c: (0, [], [], True)})
    try:
        screen = homelab._Screen(config, None)
        check("q does, with the rest there", (screen.look(), sorted(homelab._STATE)), ("q", ["boxes", "github"]))
        check("a port that is no number", homelab._STATE["boxes"], {0: True, 1: False})
    finally:
        homelab._STATE.clear()
        unswap(homelab, saved)


def test_wake_packet():
    packet = homelab.magic_packet("00:11:22:aa:bb:cc")
    check("six ff, sixteen addresses", (len(packet), packet[:8]), (102, b"\xff" * 6 + b"\x00\x11"))
    check("dashes too", homelab.magic_packet("00-11-22-AA-BB-CC"), packet)
    check("not an address", [homelab.magic_packet(m) for m in ("", "00:11", "zz:11:22:33:44:55")], [None] * 3)
    check("broadcast", homelab._broadcast("10.0.5.7", "255.255.252.0"), "10.0.7.255")


def test_metrics():
    rows = [{"metric": {"p": str(i)}, "value": [1, v]} for i, v in ((0, "12.5"), (1, "+Inf"), (3, "2"), (4, "NaN"), (9, "1"))]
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

    blind = {"data": {"search": {"issueCount": 1, "nodes": [_pull("one", None)]}, "viewer": {"repositories": {"nodes": [repo("a", None)]}}}}
    answer = {
        "data": {
            "search": {"issueCount": 3, "nodes": [_pull("one", "SUCCESS"), _pull("two", None), {}]},
            "viewer": {"repositories": {"nodes": [repo("a", "FAILURE"), repo("b", None), {"name": "c", "defaultBranchRef": None}]}},
        }
    }
    hidden = dict(_pull("private", None), commits={"nodes": [None]})  # a commit the token may not read
    partial = {"errors": [{"message": "not for this token"}], "data": dict(answer["data"], search={"issueCount": 1, "nodes": [hidden]})}
    net = Net(answer, blind, partial, {"errors": [{"message": "Bad \x1b[2Jthing"}]})
    saved = swap(homelab, {"_http_module": lambda: net})
    try:
        count, pulls, failed, readable = homelab.github({"github": {"token": "t"}})
        check("counted", (count, failed, readable), (3, ["a"], True))
        check("no check seen is not all fine", homelab.github({"github": {"token": "t"}})[3], False)
        half = homelab.github({"github": {"token": "t"}})
        check("nor is half an answer, and the rest of it stays", (half[3], half[1][0][0], half[1][0][3], half[2]), (False, "private", "", ["a"]))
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
    import gfx

    # the router stops answering, then is back; what is drawn each time
    drawn = []
    answers = [(True, 60, "DSL", 8000, 1000), None, (True, 5, "DSL", 8000, 1000)]

    def line(host):
        answer = answers.pop(0)
        if answer is None:
            raise OSError(110)
        return answer

    traffics = [(1, 1), None, (2, 2)]

    def traffic(host):
        if traffics.pop(0) is None:
            raise OSError(110)
        return (5, 5)

    keys = [None, None, "q"]
    changed = {"_check_wifi": lambda: True, "gateway": lambda: "h", "line": line, "traffic": traffic, "model": lambda h: "Box"}
    changed.update({"_read_key": lambda *a: keys.pop(0), "_drawn": lambda: gfx, "_draw": lambda *a: None, "_draw_traffic": lambda *a: None})
    changed.update({"_draw_graph": lambda *a: None, "_draw_state": lambda g, name, state: drawn.append(state)})
    saved = swap(router, changed)
    try:
        answers.pop(1)  # asked again only once the traffic answers
        router.show()
    finally:
        unswap(router, saved)
    check("no answer, then back", drawn, [None, (True, 5, "DSL", 8000, 1000)])
    check("rates", [router.speed(n) for n in (850000, 20700000, 250000000)], ["850 kbit", "20.7 Mbit", "250 Mbit"])
    check("how long", (router.since(93784), router.since(3700)), ("1d 2h", "1h 1m"))


run(globals())
