try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for wifi_manager, weather and pico_utils' network helpers.
# Run from the repo root with either interpreter:
#   python3 tests/test_net.py
#   micropython tests/test_net.py


# ── pico_utils: network helpers ─────────────────


class FakeRequests:
    def __init__(self, reject_timeout=False):
        self.calls = []
        self.reject_timeout = reject_timeout

    def request(self, method, url, **kw):
        if self.reject_timeout and "timeout" in kw:
            raise TypeError("unexpected keyword argument 'timeout'")
        self.calls.append((method, url, kw))
        return "resp"


def test_http_request_timeout():
    req = FakeRequests()
    pu.http_request(req, "GET", "http://x", headers={"a": "b"})
    check("timeout passed", req.calls[0][2].get("timeout"), pu.HTTP_TIMEOUT)
    old = FakeRequests(reject_timeout=True)
    check("old urequests fallback", pu.http_request(old, "GET", "http://x"), "resp")
    check("fallback drops timeout", "timeout" in old.calls[0][2], False)


def test_http_module_is_the_toolkits():
    # never the firmware's requests: unchecked TLS, keys sent on to redirects
    check("pico_net", pu.http_module().__name__, "pico_net")


def test_http_request_user_agent():
    req = FakeRequests()
    pu.http_request(req, "GET", "http://x", headers={"X-Auth-Token": "t"})
    headers = req.calls[0][2]["headers"]
    check("ua added", headers.get("User-Agent"), pu.USER_AGENT)
    check("caller header kept", headers.get("X-Auth-Token"), "t")


def test_net_error_words():
    room = pu.DISPLAY_WIDTH - 6  # after "Err: " on one line
    eof = "SSL - The connection indicated an EOF"
    cases = [
        ("dns", OSError(-2), "DNS failed"),
        ("timeout", OSError(110), "timed out"),
        ("reset", OSError(104), "connection reset"),
        ("aborted", OSError(103), "connection reset"),
        ("unreachable", OSError(113), "unreachable"),
        ("tls buffers", OSError(12), "out of memory"),
        ("heap", MemoryError(), "out of memory"),
        ("mbedtls text", OSError(-29312, eof), eof[:room]),
        ("text only", OSError("no route"), "no route"),
        ("other clipped", ValueError("x" * 80), "x" * room),
        ("never blank", OSError(), "OSError"),
    ]
    for name, error, want in cases:
        check("net_error " + name, pu.net_error(error), want)


# ── weather ─────────────────────────────────────

import weather


def test_weather_failed_save():
    saved = weather.CONFIG_FILE
    out = []
    weather.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
    try:
        weather.CONFIG_FILE = TMP
        check("saved", weather.set_location(45.5, 9.25, "Milano"), True)
        check("stored", weather._get_location(), (45.5, 9.25, "Milano"))
        weather.CONFIG_FILE = HERE + "/no_such_dir/weather.json"
        check("failed save is no success", weather.set_location(41.75, 12.5, "Roma"), False)
        check("said so", "Location not saved." in out, True)
    finally:
        weather.CONFIG_FILE = saved
        del weather.print
        rm_tmp(TMP)


_WEATHER_STUBS = ("CONFIG_FILE", "check_wifi", "_http_module", "_ticks_ms")


def _with_weather(body, online=True):
    # body() against a scripted server; returns what weather printed
    saved = [getattr(weather, name) for name in _WEATHER_STUBS]
    out = []
    weather.CONFIG_FILE = TMP
    weather.check_wifi = lambda: online
    weather.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
    weather._LAST_FETCH[:] = [None, 0, None]
    try:
        body()
    finally:
        for name, value in zip(_WEATHER_STUBS, saved):
            setattr(weather, name, value)
        del weather.print
        weather._LAST_FETCH[:] = [None, 0, None]
        rm_tmp(TMP)
    return out


def test_weather_in_a_line():
    def run():
        now = [5000]
        weather._ticks_ms = lambda: now[0]
        check("nothing read yet", weather.brief(), "")
        weather._LAST_FETCH[:] = [{"current": {"temperature": 7.5, "weathercode": 3}}, 3, 5000]
        now[0] += weather.BRIEF_MS - 1
        check("within the hour", weather.brief().startswith("7.5\u00b0 "), True)
        now[0] += 1
        check("then it is old", weather.brief(), "")
        now[0] = 5001
        weather._LAST_FETCH[2] = None
        check("another place", weather.brief(), "")

    _with_weather(run)


def test_weather_network_error_in_words():
    def run():
        weather._http_module = lambda: FailingRequests(OSError(-2))
        check("no weather", weather.now(), None)

    check("said in words", "Err: DNS failed" in _with_weather(run), True)


_WEATHER_BODY = (
    b'{"current_weather": {"temperature": 18.5, "windspeed": 7.2, "winddirection": 200,'
    b' "weathercode": 2, "time": "2026-10-07T10:00"},'
    b' "daily": {"time": ["2026-10-07", "2026-10-08", "2026-10-09"],'
    b' "temperature_2m_max": [21.5, 19.5, 17.0], "temperature_2m_min": [12.0, 11.5, 9.0],'
    b' "weathercode": [2, 61, 3]}}'
)


def test_weather_one_request():
    # now() then forecast(3) within REUSE_MS (typed at the REPL): one TLS handshake; the menu uses report()
    clock = [0]
    req = ScriptedRequests([HttpResponse(200, _WEATHER_BODY) for _ in range(6)])

    def run():
        weather._ticks_ms = lambda: clock[0]
        weather._http_module = lambda: req
        check("now", weather.now()["temp"], 18.5)
        check("forecast", [d["max"] for d in weather.forecast(3)], [21.5, 19.5, 17.0])
        check("one request", len(req.calls), 1)
        query = req.calls[0][1]
        check("one query for both", ("current_weather=true" in query, "forecast_days=3" in query), (True, True))
        weather.now()  # now() never reuses: always a new request
        check("refresh asks again", len(req.calls), 2)
        weather.forecast(5)
        check("more days ask again", len(req.calls), 3)
        clock[0] += weather.REUSE_MS
        weather.forecast(3)
        check("stale asks again", len(req.calls), 4)
        weather.set_location(45.5, 9.25, "Milano")
        weather.forecast(3)
        check("new place asks again", len(req.calls), 5)
        both = weather.report()
        check("report: both, one request", (both["now"]["desc"], len(both["days"]), len(req.calls)), ("Partly cloudy", 3, 6))
        clock[0] -= 1000  # 6 to 12 days on, the wrapped age reads negative
        weather.forecast(3)
        check("a negative age is not fresh", len(req.calls), 7)

    _with_weather(run)


def test_weather_offline_once():
    checks = []

    def run():
        weather._http_module = lambda: object()
        weather.check_wifi = lambda: checks.append(1)  # None: offline
        check("now offline", weather.now(), None)
        check("forecast offline", weather.forecast(3), None)

    _with_weather(run)
    check("one No Wi-Fi", len(checks), 1)


def test_weather_set_city_italian():
    # an Italian name finds the Italian city first only with language=it
    body = b'{"results": [{"name": "Milano", "latitude": 45.5, "longitude": 9.25, "country": "Italia"}]}'
    req = ScriptedRequests([HttpResponse(200, body)])
    cache = dict(weather._GEO_CACHE)
    weather._GEO_CACHE.clear()

    def run():
        weather._http_module = lambda: req
        check("found", weather.set_city("Milano"), True)
        check("asked in Italian", "&language=it&" in req.calls[0][1], True)
        check("stored", weather._get_location(), (45.5, 9.25, "Milano, Italia"))

    try:
        _with_weather(run)
    finally:
        weather._GEO_CACHE.clear()
        weather._GEO_CACHE.update(cache)


# ── wifi_manager: saved / forget ────────────────

import wifi_manager


def test_wifi_saved_forget():
    saved = wifi_manager.CREDENTIALS_FILE
    wifi_manager.CREDENTIALS_FILE = TMP
    try:
        wifi_manager.save_credentials({"home": "p1", "office": "p2"})
        check("saved sorted", wifi_manager.saved(), ["home", "office"])
        check("forget by index", wifi_manager.forget(2), True)
        check("left", wifi_manager.saved(), ["home"])
        check("forget by name", wifi_manager.forget("home"), True)
        check("unknown", wifi_manager.forget("nope"), False)
        wifi_manager.save_credentials({"12345678": "p", "b": "p", "c": "p"})
        check("a name of digits", (wifi_manager.forget("12345678"), wifi_manager.saved()), (True, ["b", "c"]))
        check("a number still picks by place", (wifi_manager.forget("2"), wifi_manager.saved()), (True, ["b"]))
        # the list forgets the row it asked about, also with a number for a name
        wifi_manager.save_credentials({"2": "p", "Home": "p"})
        left = [("d", 0), ("q", 0)]
        status = wifi_manager.get_connection_status
        wifi_manager.get_connection_status = lambda: {"ssid": "Home"}
        asked = []
        real = (pu.pick, pu.confirm)
        pu.pick = lambda *a: left.pop(0)
        pu.confirm = lambda question, detail="": asked.append(detail) or True
        try:
            wifi_manager.saved_screen()
        finally:
            pu.pick, pu.confirm = real
            wifi_manager.get_connection_status = status
        check("the network confirmed is the one forgotten", (asked, wifi_manager.saved()), (["2"], ["Home"]))
        check("one no longer saved is not found", (wifi_manager._forget("2"), wifi_manager.saved()), (False, ["Home"]))
    finally:
        wifi_manager.CREDENTIALS_FILE = saved
        rm_tmp(TMP)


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


def _scan_item(ssid, rssi, auth=5):
    # (ssid, bssid, channel, RSSI, security, hidden) as cyw43 reports them
    return (ssid, b"\x02\x00\x00\x00\x00\x01", 6, rssi, auth, 1)


def test_wifi_scan_skips_bad_names():
    wlan = FakeWlan(
        [
            _scan_item(b"home", -60),
            _scan_item(b"\xff\xfebad", -40),  # not UTF-8: 1.27 raised, the scan failed
            _scan_item(b"\x00\x00\x00\x00", -45),  # hidden network
            _scan_item(b"", -50),
            _scan_item("caffè".encode(), -70),
            _scan_item(b"home", -80),  # a second access point
        ]
    )
    check("names, strongest first", [n[0] for n in wifi_manager.scan_networks(wlan)], ["home", "caffè"])
    check("undecodable name is empty", wifi_manager._decode_ssid(b"\xc3"), "")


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


_WIFI_STUBS = (
    "_NETWORK_MODULE",
    "CREDENTIALS_FILE",
    "_sleep_ms",
    "_ticks_ms",
    "_poll_key",
    "_read_key",
    "_read_line",
    "_screen_header",
    "_paged_lines",
    "_sync_clock",
    "_remember",
)


def _with_wifi(wlan, body, keys=(), line=None, polls=()):
    # body() against a fake radio, keyboard and clock (500 ms a reading);
    # returns what wifi_manager printed, its sleeps, the chooser's lines
    # and the password prompts.
    w = wifi_manager
    saved = [getattr(w, name) for name in _WIFI_STUBS]
    got = {"out": [], "sleeps": [], "shown": [], "prompts": []}
    keys = list(keys)
    polls = list(polls)
    clock = [0]

    def tick():
        clock[0] += 500
        return clock[0]

    def read_line(prompt, mask=None):
        got["prompts"].append(prompt)
        return line

    w._NETWORK_MODULE = FakeNetwork(wlan)
    w.CREDENTIALS_FILE = TMP
    w._sleep_ms = got["sleeps"].append
    w._ticks_ms = tick
    w._poll_key = lambda: polls.pop(0) if polls else None
    w._read_key = lambda timeout_ms=None: keys.pop(0) if keys else "q"
    w._read_line = read_line
    w._screen_header = lambda *a, **k: None
    w._paged_lines = lambda lines, page_lines=8: got["shown"].extend(lines)
    w._sync_clock = lambda: None
    w._remember = lambda ssid: got["out"].append("remember " + str(ssid))
    w.print = lambda *a, **k: got["out"].append(" ".join(str(x) for x in a))
    try:
        body()
    finally:
        for name, value in zip(_WIFI_STUBS, saved):
            setattr(w, name, value)
        del w.print
        rm_tmp(TMP)
    return got


def test_wifi_background_join():
    # The launcher's join: the radio warms up first (a connect's scan right
    # after power-up finds nothing), one scan a pass, the last network
    # first, the next on a failure (after a grace time) or a timeout, more
    # passes after growing gaps; then remembered, the clock queued.
    w = wifi_manager
    names = ("_NETWORK_MODULE", "CREDENTIALS_FILE", "_settings", "_set_setting", "_add_service", "_ticks_ms", "_refresh_status", "_clock_synced")
    saved = [getattr(w, name) for name in names]
    hooks = []
    stored = {"wifi_last": "office"}
    clock = [0]
    try:
        w.CREDENTIALS_FILE = TMP
        w._settings = lambda: stored
        w._set_setting = lambda name, value: stored.update({name: value})
        w._add_service = hooks.append
        w._ticks_ms = lambda: clock[0]
        w._refresh_status = lambda: None
        w._clock_synced = lambda: False
        wlan = FakeWlan(up=False, reach={"office": -2, "cafe": 1, "home": 3})
        w._NETWORK_MODULE = FakeNetwork(wlan)
        check("nothing saved", w.start_join(), False)
        w.save_credentials({"home": "p1", "office": "p2", "cafe": "p3"})
        check("started", w.start_join(), True)
        join = hooks[0]
        check("radio on, no connect while it warms up", (wlan.up, wlan.joins, wlan.scans), (True, [], 0))
        warm = w.JOIN_WARMUP_MS
        check("warming", join(warm - 100, True), True)
        clock[0] = warm + 100
        check("a scan, then the last network first", (join(clock[0], True), wlan.joins, wlan.scans), (True, [("office", "p2")], 1))
        check("a failure inside the grace time is the last try's", (join(warm + 150, True), len(wlan.joins)), (True, 1))
        clock[0] = warm + 100 + w.JOIN_GRACE_MS + 50
        check("failed: next", join(clock[0], True), True)
        check("still joining", join(clock[0] + 4000, True), True)
        clock[0] = warm + 20000
        check("timed out: next", join(clock[0], True), True)
        check("tried in turn", [j[0] for j in wlan.joins], ["office", "cafe", "home"])
        check("joined: done", join(warm + 20500, True), False)
        check("when and which pass", w.LAST_JOIN[0], (warm + 20500, 1))
        check("remembered", stored["wifi_last"], "home")
        check("clock queued", hooks[-1], w._ntp_service)
        check("not joining", w.joining(), False)
        check("already up", w.start_join(), False)

        del hooks[:]
        wlan = FakeWlan(up=True, reach={"office": -2, "cafe": -3, "home": -2})
        w._NETWORK_MODULE = FakeNetwork(wlan)
        clock[0] = 0
        check("radio on already: no warm-up", w.start_join(), True)
        join = hooks[0]
        keep = True
        for _ in range(200):  # 2 s a step: past the grace time and the gaps
            clock[0] += 2000
            keep = join(clock[0], True)
            if keep is False:
                break
        tried = [j[0] for j in wlan.joins]
        check("first pass, the remembered one first", tried[:3], ["home", "cafe", "office"])
        check("every pass tries them all ('wrong password' too)", tried, ["home", "cafe", "office"] * w.JOIN_ROUNDS)
        check("one scan a pass", wlan.scans, w.JOIN_ROUNDS)
        check("then it gives up", (keep, w.joining()), (False, False))
    finally:
        for name, value in zip(names, saved):
            setattr(w, name, value)
        w._JOIN.clear()
        rm_tmp(TMP)


def test_wifi_cancel_stops():
    # q/Esc while joining: no "Fail", no next network, no chooser after it
    wlan = FakeWlan([_scan_item(b"home", -50), _scan_item(b"office", -60)])

    def run():
        wifi_manager.save_credentials({"home": "p1", "office": "p2"})
        check("cancel is not a failure", wifi_manager.auto_connect_or_prompt(), None)

    got = _with_wifi(wlan, run, polls=["q"])
    check("first network only", wlan.joins, [("home", "p1")])
    check("said once, no Fail", [l for l in got["out"] if l == "Cancelled." or l.startswith("Fail")], ["Cancelled."])
    check("no chooser", (wlan.scans, got["shown"]), (1, []))


def test_wifi_failed_save_reported():
    wlan = FakeWlan([_scan_item(b"cafe", -50)], reach={"cafe": 3})

    def run():
        wifi_manager.CREDENTIALS_FILE = HERE + "/no_such_dir/wifi.json"
        check("joined all the same", wifi_manager.auto_connect_or_prompt(), True)

    got = _with_wifi(wlan, run, keys=["1"], line="secret")
    check("no false OK", "OK. Saved." in got["out"], False)
    check("says not saved", "Connected, not saved." in got["out"], True)


def _fails(got):
    return [line for line in got["out"] if line.startswith("Fail")]


def test_wifi_says_why():
    # the link status in words, on the Wi-Fi screen and for each failure;
    # names whole (32 bytes fit the 52 columns)
    name = "x" * 32
    wlan = FakeWlan([_scan_item(b"home", -50), _scan_item(name.encode(), -60)], reach={"home": -3, name: -2})

    def run():
        wifi_manager.save_credentials({"home": "p1", name: "p2"})
        check("none joined", wifi_manager.auto_connect_or_prompt(interactive=False), False)
        wifi_manager.print_connection_status()

    got = _with_wifi(wlan, run)
    check("reasons", _fails(got), ["Fail: wrong password", "Fail: network not found"])
    check("name whole", "Try: " + name in got["out"], True)
    check("status screen", "Wi-Fi: network not found" in got["out"], True)

    slow = FakeWlan([_scan_item(b"home", -50)])  # never gets past joining
    got = _with_wifi(slow, lambda: wifi_manager.connect_saved_networks(slow, {"home": "p1"}))
    check("timeout", _fails(got), ["Fail: timed out, connecting"])

    def ask():
        check("chosen, refused", wifi_manager.auto_connect_or_prompt(), False)

    got = _with_wifi(FakeWlan([_scan_item(b"home", -50)], reach={"home": -3}), ask, keys=["1"], line="bad")
    check("prompt says Enter", got["prompts"], ["Password then Enter: "])
    check("chooser failure", _fails(got), ["Fail: wrong password"])

    def up():
        check("status on success", wifi_manager.connect_to_wifi(joined, "home", "p1"), 3)
        wifi_manager.print_connection_status()

    joined = FakeWlan(reach={"home": 3})
    got = _with_wifi(joined, up)
    check("connected screen", got["out"], ["Wi-Fi: connected", "SSID: home", "IP: 10.0.0.7"])


class LateWlan(FakeWlan):
    # status() first reads `first` after connect(): the last try's failure
    # (traced on the device), or 2 (joined, no address yet) for a while
    def __init__(self, items, reach, first):
        FakeWlan.__init__(self, items, reach)
        self.first = first

    def connect(self, ssid, key):
        FakeWlan.connect(self, ssid, key)
        self.readings = list(self.first)

    def status(self):
        return self.readings.pop(0) if self.readings else self.state


def test_wifi_waits_out_stale_and_slow_statuses():
    stale = LateWlan([_scan_item(b"home", -50)], {"home": 3}, [-3, -3])

    def saved():
        check("stale 'wrong password' waited out", wifi_manager.connect_saved_networks(stale, {"home": "p1"}), True)

    _with_wifi(stale, saved)
    check("one try", stale.joins, [("home", "p1")])
    slow = LateWlan([_scan_item(b"cafe", -50)], {"cafe": 3}, [2] * 20)  # 2 past the 8 s

    def chosen():
        check("slow address: joined", wifi_manager.auto_connect_or_prompt(), True)
        check("and its key saved", wifi_manager.load_credentials(), {"cafe": "pw"})

    _with_wifi(slow, chosen, keys=["1"], line="pw")
    spaced = FakeWlan([_scan_item(b" Cafe ", -50)])
    check("spaces kept in a name", wifi_manager.scan_networks(spaced)[0][0], " Cafe ")


def test_wifi_open_networks_and_nine():
    items = [_scan_item("net{}".format(i).encode(), -50 - i) for i in range(12)]
    items.append(_scan_item(b"cafe", -40, auth=0))
    check("auth kept", wifi_manager.scan_networks(FakeWlan(items[:1]))[0], ("net0", -50, 5))
    twice = FakeWlan([(b"mesh", b"", 1, -85, 3, 0), (b"mesh", b"", 6, -40, 3, 0)])
    check("a name on two access points: the stronger", wifi_manager.scan_networks(twice), [("mesh", -40, 3)])
    wlan = FakeWlan(items, reach={"cafe": 3})

    def run():
        check("open joined", wifi_manager.auto_connect_or_prompt(), True)
        check("saved with no key", wifi_manager.load_credentials(), {"cafe": ""})

    got = _with_wifi(wlan, run, keys=["1"])
    check("no password asked", got["prompts"], [])
    check("empty key: open auth", wlan.joins, [("cafe", "")])
    check("nine listed", len(got["shown"]), 9)
    check("open marked", got["shown"][0], "1: cafe -40dBm open")
    wlan = FakeWlan(items, reach={"net7": 3})
    got = _with_wifi(wlan, wifi_manager.auto_connect_or_prompt, keys=["9"], line="pw")
    check("9 picks the ninth", wlan.joins, [("net7", "pw")])


def test_wifi_one_scan_no_idle_wait():
    up = FakeWlan(linked=True)
    got = _with_wifi(up, lambda: check("already up", wifi_manager.auto_connect_or_prompt(), True))
    check("no warm-up wait when up", got["sleeps"], [])

    down = FakeWlan([_scan_item(b"cafe", -50)], up=False)

    def run():
        wifi_manager.save_credentials({"home": "p1"})  # saved, out of range
        check("nothing chosen", wifi_manager.auto_connect_or_prompt(), False)

    got = _with_wifi(down, run)
    check("radio switched on", down.up, True)
    check("one warm-up wait", got["sleeps"], [wifi_manager.WLAN_WARMUP_MS])
    check("one scan for both", down.scans, 1)
    check("chooser from it", got["shown"], ["1: cafe -50dBm"])


class BusyWlan(FakeWlan):
    def scan(self):
        self.scans += 1
        raise OSError(110)


def test_wifi_scan_error_in_words():
    wlan = BusyWlan()
    got = _with_wifi(wlan, lambda: check("nothing found", wifi_manager._scan_retry(wlan), []))
    check("said in words, retried", got["out"], ["Scan: timed out", "Scan retry", "Scan: timed out"])



def test_weather_screen_stray_key():
    # a key the screen does not use leaves it as it is: no new request
    import menu

    reports = []

    class Weather:
        def show(self):
            reports.append(1)

    choose_keys = ["x", None]
    read_keys = ["y", "r"]

    def choose(title, body, keys):
        body()
        return choose_keys.pop(0)

    saved = swap(menu, {"_load": lambda name: Weather(), "_choose": choose, "_read_key": lambda *a: read_keys.pop(0)})
    try:
        menu._weather()
    finally:
        unswap(menu, saved)
    check("fetched twice: at start and on r", reports, [1, 1])
    check("every key read", (choose_keys, read_keys), ([], []))


def test_wifi_names_with_controls_left_out():
    check("ESC name", wifi_manager._decode_ssid(b"Free\x1b[40;1HWi-Fi"), "")
    check("normal name", wifi_manager._decode_ssid(b"Casa 5G"), "Casa 5G")

run(globals())
