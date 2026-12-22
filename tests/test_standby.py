try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for Wi-Fi in standby: off after a minute of screen off, joined
# again on waking (pico_utils' idle work and wifi_manager's join together).
# Run from the repo root with either interpreter:
#   python3 tests/test_standby.py
#   micropython tests/test_standby.py

import wifi_manager


class _Trip:
    # A PicoCalc with the launcher's key waits around it: pico_utils' own idle
    # work and the join run on a clock moved by hand, against a fake radio.
    def __init__(self, reach, saved, **chosen):
        self.clock = 0
        self.wlan = FakeWlan(reach=reach)
        self.saved = saved
        self.chosen = chosen

    def wait(self, seconds):
        for _ in range(seconds * 4):
            self.clock += pu.SERVICE_MS
            pu._services(self.clock, True)

    def standby(self):
        pu.screen_off()
        self.wait(pu.WIFI_SLEEP_MS // 1000 + 1)

    def wake(self):
        pu.screen_on()

    def run(self, body):
        w = wifi_manager
        network = sys.modules.get("network")
        state = (pu._SETTINGS[0], pu._IDLE[0], pu._OFF[0], list(pu._HOOKS), pu.WIFI_CREDENTIALS_FILE)
        now = lambda: self.clock
        old = swap(pu, {"ticks_ms": now, "backlight": lambda level=None: None, "keyboard_light": lambda level=None: None})
        changed = {"_NETWORK_MODULE": FakeNetwork(self.wlan), "CREDENTIALS_FILE": TMP, "_ticks_ms": now}
        changed.update({"_set_setting": lambda name, value: pu.settings().update({name: value}), "_clock_synced": lambda: True})
        saved = swap(w, changed)
        sys.modules["network"] = w._NETWORK_MODULE
        pu._SETTINGS[0] = dict(pu.SETTINGS_DEFAULTS, dim_s=0, sleep_s=0, wifi_last="home")
        pu._SETTINGS[0].update(self.chosen)
        pu._HOOKS[:] = []
        pu.WIFI_CREDENTIALS_FILE = TMP
        w.save_credentials(self.saved)
        try:
            self.wlan.connect("home", "p1")
            body(self)
        finally:
            w._JOIN.clear()
            if network is None:
                del sys.modules["network"]
            else:
                sys.modules["network"] = network
            unswap(w, saved)
            unswap(pu, old)
            pu._SETTINGS[0], pu._IDLE[0], pu._OFF[0], pu._HOOKS[:], pu.WIFI_CREDENTIALS_FILE = state
            rm_tmp(TMP)


def test_standby_left_home_woken_at_the_office():
    # the network it left is asked at once, by connect() alone (no service
    # runs on the way to the REPL), then the other saved ones; and the
    # screens hear of the link when it is up, not only when it is asked for
    def body(trip):
        wlan = trip.wlan
        trip.standby()
        check("Wi-Fi off", (wlan.up, wlan.state), (False, 0))
        wlan.reach = {"home": -2, "office": 1}
        trip.wake()
        check("the one it left, at once", (wlan.up, wlan.joins[1:]), (True, [("home", "p1")]))
        trip.wait(5)
        check("then the other one", wlan.joins[2:], [("office", "p2")])
        seen = pu.status_version()
        wlan.state = 3
        trip.wait(1)
        check("said once it is up", pu.status_version() > seen, True)
        check("remembered, and done", (pu.settings()["wifi_last"], wifi_manager.joining()), ("office", False))

    _Trip({"home": 3}, {"home": "p1", "office": "p2"}).run(body)


def test_standby_woken_out_of_reach():
    # nothing answers on one wake: the next one tries again; no scan, which
    # holds the music in the background up, while it plays
    music = [False]

    def body(trip):
        trip.standby()
        trip.wlan.reach = {"home": -2}
        trip.wake()
        trip.wait(120)
        check("given up", (trip.wlan.isconnected(), wifi_manager.joining()), (False, False))
        check("tries and scans", (len(trip.wlan.joins), trip.wlan.scans), (6, 0 if music[0] else 5))
        trip.standby()
        trip.wlan.reach = {"home": 3}
        trip.wake()
        trip.wait(10)
        check("back home, without a key", trip.wlan.isconnected(), trip.chosen.get("autoconnect", True))

    _Trip({"home": 3}, {"home": "p1"}).run(body)
    saved = swap(wifi_manager, {"_speakers_busy": lambda: music[0]})
    music[0] = True
    try:
        _Trip({"home": 3}, {"home": "p1"}, autoconnect=False).run(body)
    finally:
        unswap(wifi_manager, saved)


def test_standby_while_joining():
    # the radio stays on for a join under way, and goes off once it is over
    def body(trip):
        trip.standby()
        trip.wlan.reach = {"home": 1}
        trip.wake()
        trip.standby()
        check("the join goes on", (trip.wlan.up, wifi_manager.joining()), (True, True))
        trip.wlan.state = 3
        trip.wait(1)
        check("then off", (trip.wlan.up, wifi_manager.joining()), (False, False))
        trip.wlan.reach = {"home": 1}
        trip.wake()
        del wifi_manager._JOIN["since"]  # out of memory, say: its service raises
        trip.wait(1)
        trip.standby()
        trip.wlan.reach = {"home": 3}
        trip.wake()
        trip.wait(1)
        check("one that broke is none under way: joined again", trip.wlan.isconnected(), True)

    _Trip({"home": 3}, {"home": "p1"}).run(body)


def test_standby_without_wifi_manager():
    # no memory to load it: the one connect() is still made, and its link told
    def body(trip):
        trip.standby()
        trip.wlan.reach = {"home": 1}
        real = sys.modules["wifi_manager"]
        sys.modules["wifi_manager"] = None
        try:
            trip.wake()
        finally:
            sys.modules["wifi_manager"] = real
        check("asked", trip.wlan.joins[1:], [("home", "p1")])
        trip.wait(5)
        seen = pu.status_version()
        trip.wlan.state = 3
        trip.wait(5)
        check("said once", pu.status_version() - seen, 1)

    _Trip({"home": 3}, {"home": "p1"}).run(body)


def test_standby_before_a_connect_by_hand():
    # A standby in the list of networks (an open one asks for no password), at
    # the password or in the saved ones: the join of the wake ends where the
    # connect by hand begins, or it would ask for "home" in the middle of it.
    w = wifi_manager

    def by_hand(auth, seconds):
        polls = []
        trip = _Trip({"home": 3}, {"home": "p1"} if auth is not None else {"home": "p1", "cafe": "pw"})

        def pause():
            trip.standby()
            trip.wake()
            check("the join of the wake", w.joining(), True)
            trip.wait(seconds)
            del trip.wlan.joins[:]

        def choose(networks):
            if auth == 0:
                pause()
            return networks[0]

        def read_line(prompt, mask=None):
            pause()
            return "pw"

        def poll():  # cafe takes 5 s to join
            trip.wait(1)
            polls.append(1)
            if len(polls) == 5 and trip.wlan.joins[-1][0] == "cafe":
                trip.wlan.state = 3

        def body(trip):
            wlan = trip.wlan
            wlan.items = [(b"cafe", b"", 6, -50, auth, 0)]
            wlan.reach = {"home": -2, "cafe": 1}
            wlan.disconnect()
            if auth is None:
                pause()
                got = w.join("cafe")
            else:
                got = w.auto_connect_or_prompt()
            key = "" if auth == 0 else "pw"
            check("joined, asked once", (got, wlan.joins, w.joining()), (True, [("cafe", key)], False))
            check("its password saved", w.load_credentials(), {"home": "p1", "cafe": key})

        stubs = {"choose_network": choose, "_read_line": read_line, "_poll_key": poll}
        stubs.update({"_sleep_ms": lambda ms: None, "print": lambda *a: None})
        saved = swap(w, stubs)
        try:
            trip.run(body)
        finally:
            unswap(w, saved)

    for auth in (0, 5, None):
        for seconds in (3, 14):  # the join would connect() in the middle (saved ones: at 14)
            by_hand(auth, seconds)


run(globals())
