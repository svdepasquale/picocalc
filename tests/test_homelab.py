try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for homelab: its boxes and their listener, Prometheus, GitHub,
# against made-up answers.
#   python3 tests/test_homelab.py
#   micropython tests/test_homelab.py

import homelab


def test_stray_keys():
    # a key held from the launcher does not stop the loading
    pressed = [" ", "1", "q"]
    config = {"boxes": [{"host": "a"}, {"host": "b", "port": "x"}], "github": {"token": "t"}}
    saved = swap(homelab, {"box_up": lambda h, p: True, "_poll_key": lambda: pressed.pop(0), "github": lambda c: (0, [], [], True)})
    try:
        screen = homelab._Screen(config, None)
        check("q does, with the rest there", (screen.look(), sorted(homelab._STATE)), ("q", ["boxes", "github", "notes"]))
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


KEY = "0123456789abcdef0123456789abcdef"
BOX = {"name": "server", "host": "10.0.0.9", "mac": "00:11:22:33:44:55", "off": {"key": KEY}}


class Listener:
    """A box's listener as ask_box() sees it: one connection per request, the
    answer by the command asked for."""

    def __init__(self, answers, hello=b"box 1 c0ffee\n"):
        self.answers = answers
        self.hello = hello
        self.asked = []
        self.lines = []
        self.cut = False  # the connection drops after its lines

    def open(self, host, port):
        self.where = (host, port)
        self.lines = [self.hello]
        return self

    def makefile(self, mode):
        return self

    def readline(self, size):
        if self.cut and not self.lines:
            raise OSError(110)
        return self.lines.pop(0) if self.lines else b""

    def sendall(self, data):
        command, mac = data.decode().split()
        good = mac == homelab._sign(KEY, "c0ffee " + command)
        self.asked.append(command)
        answer = self.answers[command] if good else "refused"
        if isinstance(answer, list):
            answer = answer.pop(0)
        self.lines = [line.encode() + b"\n" for line in answer.split("\n")]

    def close(self):
        pass


def test_signature():
    # RFC 4231, test cases 2 and 6 (a key longer than a block)
    check("HMAC-SHA256", homelab._sign("Jefe", "what do ya want for nothing?"), "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")

    class Long:
        def encode(self):
            return b"\xaa" * 131

    check("a long key", homelab._sign(Long(), "Test Using Larger Than Block-Size Key - Hash Key First"), "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54")


def test_ask_box():
    box = Listener({"status": "on 225840\n- a game is running: x\x1b[2J\n- an SSH login is open", "off": "refused"})
    saved = swap(homelab, {"_open": box.open})
    try:
        check("the lines, cleaned", homelab.ask_box(BOX, "status"), ["on 225840", "- a game is running: x[2J", "- an SSH login is open"])
        check("where", box.where, ("10.0.0.9", 8765))
        check("its card: in use", homelab.box_note(BOX), ("in use: a game is running: x[2J (+1)", True))
        box.answers = {"status": "on 225840"}
        check("idle", homelab.box_note(BOX), ("idle, on for 2 d 14 h", False))
        box.answers = {"status": "refused"}
        check("another key", homelab.box_note(BOX), ("can't ask it: it refuses the key", None))
        box.hello = b"SSH-2.0-OpenSSH_10.5\r\n"
        check("another service there", homelab.box_note(BOX)[0].startswith("can't ask it: not the listener it should"), True)
        check("and nothing was sent to it", len(box.asked), 4)
        box.hello = b"box 1 c0ffee\n"
        for answer in ("failed", "on", "on x", ""):
            box.answers = {"status": answer}
            check("no status: " + answer, homelab.box_note(BOX), ("can't ask it: no answer from it", None))
        box.answers = {"status": "on 3600", "off": "off"}
        box.cut = True
        check("half a status is no idle box", homelab.box_note(BOX)[1], None)
        check("half an answer to off stands", homelab.ask_box(BOX, "off"), ["off"])
        for port in ("x", [1]):
            odd = dict(BOX, off={"key": KEY, "port": port})
            check("an odd port", homelab.box_note(odd), ("can't ask it: its port is not a number", None))
        box.cut = False
        check("no port: the usual one", (homelab.box_note(dict(BOX, off={"key": KEY, "port": None}))[1], box.where[1]), (False, 8765))
    finally:
        unswap(homelab, saved)
    check("since", [homelab._since(s) for s in (59, 3600, 90000)], ["0 min", "1 h 0 min", "1 d 1 h"])


def test_box_keys():
    nas = {"host": "nas"}
    states = (None, True, False, "switching on 3 s")
    check("server: off when on, on when off", [homelab._box_key(BOX, up) for up in states], [None, ("o", "switch off"), ("w", "switch on"), None])
    check("nas: neither", [homelab._box_key(nas, up) for up in states], [None] * 4)
    check("no key, no switching off", homelab._box_key({"host": "a", "off": {"port": 1}}, True), None)
    screen = homelab._Screen({"boxes": [nas, BOX]}, None)
    try:
        homelab._STATE.update({"boxes": {0: False, 1: False}})
        check("w is for server", (screen.which("w"), screen.which("o")), (1, None))
        homelab._STATE.update({"boxes": {0: True, 1: True}})
        check("o too", (screen.which("w"), screen.which("o")), (None, 1))
    finally:
        homelab._STATE.clear()


def test_switching():
    ups = []
    said = []
    pressed = []
    agree = []

    def confirm(question, detail=""):
        said.append((question, detail))
        return agree.pop(0)

    clock = [0]

    def ticks():
        clock[0] += 400
        return clock[0]

    box = Listener({})
    saved = swap(homelab, {"_open": box.open, "box_up": lambda h, p: ups.pop(0), "_confirm": confirm, "_notice": lambda *a: said.append(a),
                           "_read_key": lambda ms: pressed.pop(0) if pressed else None, "_ticks_ms": ticks, "wake": lambda mac: True, "_near": lambda h: True})
    screen = homelab._Screen({"boxes": [BOX]}, None)

    def cut(send, data):
        # the box goes down before its answer is out
        if data.startswith(b"off"):
            box.lines = []
        else:
            send(data)

    def start(up):
        del said[:]
        del box.asked[:]
        homelab._STATE.clear()
        homelab._STATE.update({"boxes": {0: up}, "notes": {}})

    try:
        # idle: one question, and it looks until the box stays silent
        start(True)
        box.answers = {"status": "on 60", "off": "off"}
        agree[:] = [True]
        ups[:] = [True, False, True, False, False]
        pressed[:] = ["o", "o"]  # the o that is still held down
        check("off", (screen.switch_off(0), homelab._STATE["boxes"][0], box.asked), (None, False, ["status", "off"]))
        check("asked first", said, [("Switch server off?", "It is not in use.")])
        # no
        start(True)
        agree[:] = [False]
        screen.switch_off(0)
        check("no: still on", (homelab._STATE["boxes"][0], "off" in box.asked), (True, False))
        # in use: said, and only two y and force do it
        start(True)
        box.answers = {"status": "on 60\n- a game is running: x" + "y" * 100, "force": "off"}
        agree[:] = [True, True]
        ups[:] = [False, False]
        screen.switch_off(0)
        check("in use", ([question for question, _ in said], box.asked), (["server is in use. Switch it off?", "Really switch server off?"], ["status", "force"]))
        check("why, not at any length", (said[0][1][:22], len(said[0][1]) <= 80), ("a game is running: xyy", True))
        start(True)
        agree[:] = [True, False]
        ups[:] = []
        screen.switch_off(0)
        check("one y is not enough", "force" in box.asked, False)
        # someone sits down at it between the two
        start(True)
        box.answers = {"status": "on 60", "off": "busy\n- a game is running: y", "force": "off"}
        agree[:] = [True, False]
        screen.switch_off(0)
        check("asked again", ([question for question, _ in said], "force" in box.asked), (["Switch server off?", "server is in use. Switch it off?"], False))
        # it took the request and stays on
        start(True)
        box.answers = {"status": "on 60", "off": "off"}
        agree[:] = [True]
        ups[:] = [True] * 400
        screen.switch_off(0)
        check("still there", (homelab._STATE["boxes"][0], said[-1][0]), (True, "server still answers."))
        start(True)
        agree[:] = [True]
        ups[:] = [False, False]
        real = homelab._read_key

        def held(ms):  # by the lock, past the end of the wait
            if ms == 1000:
                clock[0] += 200000

        homelab._read_key = held
        screen.switch_off(0)
        homelab._read_key = real
        check("down by the time it looks again", (homelab._STATE["boxes"][0], len(said)), (False, 1))
        start(True)
        box.answers = {"status": "on 60", "off": "failed"}
        agree[:] = [True]
        screen.switch_off(0)
        check("it could not", said[-1], ("server was not switched off.", "it could not shut down"))
        start(True)
        box.answers = {"status": "failed"}
        screen.switch_off(0)
        check("a status that failed is no idle box", (said, "off" in box.asked), ([("server was not switched off.", "no answer from it")], False))
        start(True)
        box.answers = {"status": "on 60", "off": Exception}
        box.sendall, real = lambda data: cut(real, data), box.sendall
        agree[:] = [True]
        ups[:] = [False, False]
        screen.switch_off(0)
        box.sendall = real
        check("cut off after the request: the wait tells", (homelab._STATE["boxes"][0], len(said)), (False, 1))
        # on
        start(False)
        box.answers = {"status": "on 5"}
        ups[:] = [False, False, True]
        check("on", (screen.wake(0), homelab._STATE["boxes"][0], homelab._STATE["notes"][0]), (None, True, ("idle, on for 0 min", False)))
        start(False)
        ups[:] = [False] * 10
        pressed[:] = [None, "x", "q"]
        homelab._STATE["at"] = 1
        check("q ends the wait", (screen.wake(0), homelab._STATE["boxes"][0]), ("q", None))
        check("and the next time it asks again", "at" in homelab._STATE, False)
        start(False)
        ups[:] = [False] * 400
        screen.wake(0)
        check("no answer", said[-1][0], "No answer from server yet.")
    finally:
        homelab._STATE.clear()
        unswap(homelab, saved)


def test_another_network():
    class Wlan:
        def __init__(self, kind):
            pass

        def ifconfig(self):
            return ("192.168.1.20", "255.255.255.0", "192.168.1.1", "192.168.1.1")

    class Network:
        STA_IF = 0
        WLAN = Wlan

    saved = sys.modules.get("network")
    sys.modules["network"] = Network
    stubs = swap(homelab, {"box_up": lambda h, p: h.endswith(".7"), "_poll_key": lambda: None})
    try:
        check("near", [homelab._near(h) for h in ("192.168.1.7", "192.168.2.60", "server.home")], [True, False, True])
        boxes = [{"host": "192.168.2.60", "mac": "x"}, {"host": "192.168.2.7"}]
        screen = homelab._Screen({"boxes": boxes}, None)
        screen.look()
        # one that answers from another network is on all the same
        check("away: no waking it", (homelab._STATE["boxes"], screen.which("w")), ({0: homelab.AWAY, 1: True}, None))
        check("nor after a shutdown", [screen.down(box) for box in (boxes[0], {"host": "192.168.1.7"})], [homelab.AWAY, False])
    finally:
        homelab._STATE.clear()
        unswap(homelab, stubs)
        if saved is None:
            del sys.modules["network"]
        else:
            sys.modules["network"] = saved


def test_stopped_look():
    # a key that stops a look: what was not asked yet is, once it is dealt with
    asked = []
    pressed = []
    state = {"_screen_is_off": False, "_wifi_connected": True}
    waits = []  # what changes at each wait for a key, before the q
    now = [0]
    stay = [0]  # how long the list stays open

    def read_key(timeout_ms=None):
        if not waits:
            return "q"
        state.update(waits.pop(0))
        asked.append("wait")

    def details(screen):
        asked.append("details")
        state["_wifi_connected"] = not waits
        now[0] += stay[0]

    def ask(name, answer):
        return lambda config: asked.append(name) or answer

    def poll():
        return pressed.pop(0) if pressed else None

    stubs = {"box_up": lambda h, p: asked.append("box") or True, "_poll_key": poll, "metrics": ask("values", [1, 1, 1, 2, 0, 0])}
    stubs.update({"github": ask("github", (0, [], [], True)), "_near": lambda h: True})
    config = {"boxes": [{"host": "h"}], "metrics": {"url": "x"}, "github": {"token": "t"}}
    stubs.update({"load_json": lambda path: config, "_check_wifi": lambda: True, "_drawn": lambda: None, "_read_key": read_key})
    stubs.update({name: lambda name=name: state[name] for name in state})
    stubs["_clock_synced"] = lambda: False  # no time to say then
    stubs["_ticks_ms"] = lambda: now[0]
    saved = swap(homelab, stubs)
    real = homelab._Screen.details
    homelab._Screen.details = details
    try:
        homelab._STATE.clear()
        pressed[:] = ["d", "d"]  # nothing to list yet; then there is
        homelab.show()
        check("d, then the rest", asked, ["box", "values", "details", "github"])
        check("all in", sorted(homelab._STATE), ["at", "boxes", "github", "notes", "values"])
        homelab._STATE.clear()
        del asked[:]
        pressed[:] = ["d", "d"]
        # a standby in the list: Wi-Fi on its way still, back with the screen
        # off, then somebody looks
        waits[:] = [{}, {"_screen_is_off": True, "_wifi_connected": True}, {"_screen_is_off": False}]
        homelab.show()
        check("no Wi-Fi: not before it is back", asked, ["box", "values", "details"] + ["wait"] * 3 + ["box", "values", "github"])
        homelab._STATE.clear()
        del asked[:]
        pressed[:] = ["d", "d"]
        stay[0] = homelab.FRESH_MS  # what was read before the list is old by now
        homelab.show()
        check("a list left open for long: all again", asked, ["box", "values", "details", "box", "values", "github"])
        del asked[:]
        del config["metrics"]
        homelab.show()
        check("another config while it is fresh", asked, [])
    finally:
        homelab._Screen.details = real
        homelab._STATE.clear()
        unswap(homelab, saved)


def test_left_open():
    # asked again by itself once the figures are old, with somebody looking and
    # Wi-Fi up; the old ones stay until each answer comes
    now = [0]
    state = {"_screen_is_off": False, "_wifi_connected": True}
    asked = []
    shown = []
    figures = [[1, 1, 1, 0, 0, 0], [2, 2, 2, 3, 0, 0], [1, 1, 1, 0, 0, 0]]
    pressed = []
    fresh = homelab.FRESH_MS

    def values(config):
        asked.append(now[0])
        shown.append((homelab._STATE.get("values"), type(homelab._STATE.get("github"))))
        return figures.pop(0)

    steps = [
        ({}, 0),
        ({}, fresh),  # old: asked again, and p meanwhile
        ({"_screen_is_off": True}, 2 * fresh),
        ({"_screen_is_off": False, "_wifi_connected": False}, 0),  # awake, Wi-Fi on its way
        ({"_wifi_connected": True}, 0),
        ({}, 0),
    ]

    def read_key(timeout_ms=None):
        now[0] += timeout_ms or 0
        if not steps:
            return "q"
        change, ms = steps.pop(0)
        state.update(change)
        now[0] += ms
        if ms == fresh:
            pressed.append("p")
        return None

    config = {"boxes": [{"host": "h"}], "metrics": {"url": "x"}, "github": {"token": "t"}}
    stubs = {"box_up": lambda h, p: True, "_near": lambda h: True, "_poll_key": lambda: pressed.pop(0) if pressed else None}
    stubs.update({"metrics": values, "github": lambda c: (0, [], [], True), "load_json": lambda path: config, "_check_wifi": lambda: True})
    stubs.update({"_drawn": lambda: None, "_read_key": read_key, "_ticks_ms": lambda: now[0], "_screen_header": lambda *a, **k: shown.append("header")})
    stubs.update({name: lambda name=name: state[name] for name in state})
    stubs.update({"_footer": lambda row: shown.append("d" if ("d", "details") in row else "no d"), "_clock_synced": lambda: True, "_local_time": lambda: (2026, 1, 1, 9, 5)})
    said = []
    stubs["print"] = lambda *a: said.append(a[0])
    import reader

    pages = swap(reader, {"show_lines": lambda title, lines: shown.append(title)})
    saved = swap(homelab, stubs)
    try:
        homelab._STATE.clear()
        homelab.show()
    finally:
        homelab._STATE.clear()
        unswap(homelab, saved)
        unswap(reader, pages)
    wait = homelab.LOOK_MS
    check("when", asked, [0, 2 * wait + fresh, 5 * wait + 3 * fresh])
    opened = ["header", "no d", (None, type(None))]
    again = ["Pull requests", "header", "no d", ([1, 1, 1, 0, 0, 0], tuple), "d"]
    check("what is on the screen meanwhile", shown, opened + again + [([2, 2, 2, 3, 0, 0], tuple), "no d"])
    check("and how old it is", said.count("as of 09:05"), 3)


def test_counted():
    def row(**labels):
        return {"metric": labels, "value": [1, "1"]}

    twice = {"metric": {"p": "0", "alertname": "Disk"}, "value": [1, "2"]}
    net = Net({"data": {"result": [twice, row(p="2", name="web", health_status="Degraded"), row(p="1", pod="b", namespace="x"), row(p="1", pod="a", namespace="x\x1b")]}})
    saved = swap(homelab, {"_http_module": lambda: net})
    try:
        found = homelab.counted({"metrics": {"url": "https://m.example"}})
        check("by count, sorted", found, [("alerts", ["Disk (x2)"]), ("pods down", ["x a", "x b"]), ("unhealthy", ["Degraded web"])])
        own = {"metrics": {"url": "https://m.example", "counts": [["a", "q"], ["b", "q", ""]]}}
        check("a count of one's own without a list: nothing asked", (homelab.counted(own), len(net.asked)), ([], 1))
    finally:
        unswap(homelab, saved)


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

    blind = {"data": {"search": {"issueCount": 1, "nodes": [_pull("one", "SUCCESS")]}, "viewer": {"repositories": {"nodes": [repo("a", None)]}}}}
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
        check("no branch's check seen is not all fine", homelab.github({"github": {"token": "t"}})[3], False)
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


run(globals())
