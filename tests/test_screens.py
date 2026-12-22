try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for the screens the apps draw themselves (gfx) in the launcher:
# with the longest and the oddest values nothing may land off the 320x320
# screen or under the keys, and the keys do what the screen says.
# Run from the repo root with either interpreter:
#   python3 tests/test_screens.py
#   micropython tests/test_screens.py

import gc

import gfx

LONG = "A name far too long for any field of any screen, even the widest one there is"


class Done(Exception):
    pass


def keys(*names):
    # a read_key() that hands out `names`, then ends the screen
    left = list(names)

    def read(timeout_ms=None):
        if left:
            return left.pop(0)
        raise Done

    return read


def screen(name, body, module=None, pressed=()):
    """Run body() on a recording display; what it drew off the screen fails.
    Returns the texts drawn."""
    texts = []

    def run(fake, vt):
        real = gfx._draw

        def draw(font, codes, x, y, fg, bg=-1, size=1):
            fake.calls.append(("glyphs", x, y, len(codes) * font[0] * size, font[1] * size, fg))
            texts.append((codes, x, y))

        gfx._draw = draw
        saved = {}
        if module is not None:
            read = keys(*pressed)
            saved = swap(module, {"_read_key": read}) if hasattr(module, "_read_key") else {}
        real_key = pu.read_key
        pu.read_key = keys(*pressed)
        try:
            gfx.begin()
            gfx.app()
            try:
                body()
            except Done:
                pass
        finally:
            gfx._draw = real
            pu.read_key = real_key
            if saved:
                unswap(module, saved)
        bad = []
        for call in fake.calls:
            if call[0] in ("fill_rect", "glyphs"):
                _, x, y, w, h, color = call
            elif call[0] == "hline":
                _, x, y, w, color = call
                h = 1
            else:
                continue
            if x < 0 or y < 0 or w < 0 or h < 0 or x + w > 320 or y + h > 320 or not 0 <= color < 16:
                bad.append(call)
        check(name + ": all on the screen", bad[:3], [])

    with_display(run)
    gc.collect()
    return texts


def to_console(*args, end="\n"):
    # print() as on the PicoCalc, where the console draws it
    gfx.CON.write((" ".join([str(x) for x in args]) + end).encode())


def words(texts):
    return [t[0] for t in texts]


# ── one by one ──────────────────────────────────


def test_reader():
    import reader

    source = reader.Lines(["\x1b[38;5;14m" + "w" * 52 + "\x1b[0m"] * 60)
    keys = (("n", "next"),)
    reader.print = to_console
    texts = screen("reader", lambda: reader.show(LONG, source, keys), reader, ("down", "down", "up", " ", "end", "home"))
    check("the last row is above the keys", max([y for codes, x, y in texts if codes[:2] == b"ww"]) < 300, True)
    path = HERE + "/_tmp_screen.txt"
    write_file(path, "Some words that wrap at the edge of the screen. " * 200)
    source = reader.File(path)
    try:
        texts = screen("a book", lambda: reader.show("Book", source), reader, (" ", "down", "up", "5"))
        check("how far in the header", words(texts)[-1][-1:], b"%")
    finally:
        del reader.print
        source.close()
        rm_tmp(path)


def test_chat():
    import ai_chat

    ai_chat._response_append("word " * 90, "answer " * 190, "m", 5, ["https://" + "a" * 90])
    saved = swap(ai_chat, {"_load_config": lambda: {"web": True}})
    try:
        screen("AI chat", ai_chat.chat, None, ("a", "b", "backspace", "esc"))
        ai_chat._LAST_RESPONSES[:] = []
        texts = screen("AI chat, empty", ai_chat.chat, None, ("esc",))
        check("what it searches with", b"opus-5-5 + web" in words(texts), True)
        kept = []
        saved.update(swap(ai_chat, {"_load_config": lambda: {"endpoint": "http://10.0.0.2"}, "save_json": lambda *a: kept.append(a)}))
        texts = screen("AI chat, a server", ai_chat.chat, None, ("tab", "esc"))
        check("no web there, no key for it", (b"web" in b" ".join(words(texts)), kept), (False, []))
    finally:
        unswap(ai_chat, saved)
        ai_chat._LAST_RESPONSES[:] = []


def test_files_and_digests():
    import files
    import rss_news

    items = [(LONG, True, 0), ("a" * 60 + ".txt", False, 10**9), (files._SYSTEM, None, 99)]
    saved = swap(files, {"_items": lambda folder, system: items})
    try:
        screen("Files", lambda: files.browse("/"), None, ("down", "down", "esc"))
    finally:
        unswap(files, saved)
    digests = [[n, "Independent news \xb7 {} dicembre {}".format(n, LONG), n % 2 == 0] for n in range(40)]
    shelf = rss_news._digest_marks
    screen("Digests", lambda: pu.pick("Digests", [d[1] for d in digests], ["new"] * 40, rss_news._DIGEST_KEYS, 0, shelf(digests)), None, ("down",))


def test_weather():
    import weather as w

    daily = {
        "time": ["2026-12-16", "2026-12-17", "nonsense", "2026-12-19", "2026-12-20", "2026-12-21"],
        "temperature_2m_max": [-12.6, 41.2, None, "x"],
        "temperature_2m_min": [-31.4, 28.0, 3, 4, 5],
        "weathercode": [0, 95, None, 61, 73],
        "precipitation_probability_max": [100, 0, None, 55, 7],
    }
    hours = {"time": ["2026-12-16T{:02d}:00".format(i) for i in range(24)], "temperature_2m": [i - 12.5 for i in range(24)]}
    now = {"temperature": -31.4, "windspeed": 123.4, "winddirection": 359, "weathercode": 99, "is_day": 0}
    flat = {"time": hours["time"], "temperature_2m": [7.0] * 24}
    cases = (
        ("cold", {"current": now, "daily": daily, "hourly": hours, "label": LONG}),
        ("flat day", {"current": dict(now, temperature=41.6), "daily": daily, "hourly": flat, "label": "X"}),
        ("bare answer", {"current": {}, "daily": None, "hourly": None, "label": "X"}),
        ("odd hours", {"current": now, "daily": {}, "hourly": {"temperature_2m": [1, None]}, "label": "X"}),
    )
    for name, data in cases:
        saved = swap(w, {"_weather": lambda days, reuse=False, data=data: data})
        try:
            texts = words(screen("weather, " + name, w.show))
        finally:
            unswap(w, saved)
        if name == "cold":
            check("the day's rain", b"100%" in texts, True)


def test_calendar():
    import cal

    # August 2026 has six weeks; December three holidays
    for month, today in ((8, None), (12, (2026, 12, 16)), (2, None)):
        screen("calendar {}".format(month), lambda: cal._draw_month(gfx, 2026, month, today))


def test_clock():
    import clock_ntp as c

    saved = swap(c, {"_timer_start": None, "_timer_last": 59 * 60000 + 59900})
    try:
        texts = words(screen("clock", lambda: check("t leaves with its key", c.screen(), "t"), c, (None, "t")))
        check("the stopped stopwatch stays", b"Stopwatch" in texts, True)
        c._timer_start = pu.ticks_ms()
        screen("clock, stopwatch on", c.screen, c, (None, None, "q"))
        c._timer_start, c._timer_last = None, (105 * 60 + 7) * 1000
        drawn = []
        saved_digits = swap(gfx, {"digits": lambda words, *a: drawn.append(words)})
        try:
            c._draw_watch(gfx)
        finally:
            unswap(gfx, saved_digits)
        check("the stopwatch past an hour", drawn, ["1:45:07"])
        # a new minute: the seconds' bar starts from an empty place
        seconds = [1765868399, 1765868400]
        fills = []
        fake_time = type("Time", (), {"time": lambda self: seconds.pop(0) if len(seconds) > 1 else seconds[0], "gmtime": lambda self, t: pu.time.gmtime(t)})()
        saved_fill = swap(gfx, {"fill_rect": lambda *a: fills.append(a)})
        saved_time = swap(c, {"time": fake_time})
        try:
            screen("clock, a new minute", c.screen, c, (None, "q"))
        finally:
            unswap(c, saved_time)
            unswap(gfx, saved_fill)
        check("the full bar is cleared", (54, 118, 212, 6, pu.BLACK) in fills, True)
        for secs in (5, 3599, 86400):
            screen("countdown {}".format(secs), lambda: check("q stops it", c.countdown(secs), None), c, (None, "q"))
        screen("countdown left running", lambda: check("b leaves it", c.countdown(90), None), c, (None, "b"))
        check("it goes on", 80 < (c.countdown_left() or 0) <= 90, True)
        screen("and back to it", lambda: check("q stops it there", c.countdown_again(), None), c, ("q",))
        check("stopped, its alarm too", (c.countdown_left(), pu._ALARM[0]), (None, None))
    finally:
        unswap(c, saved)
    if pu.drawn() is None:
        check("the clock at the REPL prints", c.screen(), None)
    check("seconds typed", [c.seconds(t) for t in ("90", "1:30", " 2:00 ", "1:00:05")], [90, 90, 120, 3605])
    check("what can't be read comes back", c.seconds("soon"), "soon")


def test_system_and_wifi():
    import sys_status as s
    import wifi_manager as w

    if sys.platform != "rp2":  # CPython's gc has no mem_free()
        fake = type("Gc", (), {"collect": lambda self: 0, "mem_free": lambda self: 1, "mem_alloc": lambda self: 9})()
        saved = swap(s, {"gc": fake, "_battery": lambda: (3, True), "_flash_use": lambda: (0.99, 12345)})
    else:
        saved = {}
    try:
        screen("system", lambda: s.info(False))
    finally:
        unswap(s, saved)
    up = {"connected": True, "status": 3, "ssid": "W" * 32, "ifconfig": ("255.255.255.255",) * 4}
    down = {"connected": False, "status": -2, "ssid": None, "ifconfig": None}

    class Wlan:
        def status(self, what):
            return -120

    saved = swap(w, {"_sta_wlan": lambda active=False: Wlan()})
    try:
        screen("wifi up", lambda: w._draw_status(gfx, up))
        texts = words(screen("wifi down", lambda: w._draw_status(gfx, down)))
        check("says what to press", b"c looks for a network" in texts, True)
        found = [("N" * 32, -20, 3), ("Open", -95, 0)]
        got = []
        screen("networks", lambda: got.append(w.choose_network(found)), w, ("down", "enter"))
        check("the chosen network", got, [found[1]])
        got = []
        screen("networks, cancelled", lambda: got.append(w.choose_network(found)), w, ("q",))
        check("q cancels", got, [None])
    finally:
        unswap(w, saved)


def test_transfer():
    import transfer as t

    state = {"log": [LONG] * t.LOG_LINES, "dirty": True, "stop": None, "pin": "012345"}
    screen("transfer", lambda: t._draw("http://255.255.255.255:65535/", "012345", state))
    asked = LONG[: 46] + "/" + "x" * 60 + ".py"
    texts = words(screen("a question", lambda: t._answer(state, "Save code " + asked + "?"), t, ("y",)))
    check("with its keys", b"yes" in texts and b"no" in texts, True)


def test_music_and_piano():
    import music as m
    import synthesizer as sy

    def playing():
        m._draw(LONG + "_" + LONG + ".wav", (2, 48000, 16), 5999)
        m._status(5990, 5999, True, 12)
        m._status(0, 0, False, 0)

    for level in (0, m.VOLUME_MAX):
        saved = swap(m, {"_volume": level})
        screen("music at volume {}".format(level), playing)
        unswap(m, saved)
    played = []
    saved = swap(sy, {"_play_freq": lambda hz, ms: played.append(int(hz)), "_poll_key": lambda: None, "_speakers_busy": lambda: False})
    try:
        texts = words(screen("piano", sy.piano, sy, tuple("zsxdcvgbhnjm") + ("q",)))
    finally:
        unswap(sy, saved)
    check("twelve notes, rising", (len(played), played), (12, sorted(played)))
    saved = swap(gfx, {"light": lambda: True})
    try:
        screen("piano, dark on light", lambda: sy._draw_piano(gfx))
        played = []
        real = swap(sy, {"demo": played.append, "_vol": 95, "_select_list": lambda title, names: names.index("Nokia tune")})
        try:
            screen("volume and tunes", sy.piano, sy, ("up", "down", "t", "q"))
            check("the piano's volume and a tune", (sy._vol, played), (90, ["nokia"]))
        finally:
            unswap(sy, real)
        check("its white keys are not the darkest colour", sy._INKS[0] != 15, True)
    finally:
        unswap(gfx, saved)
    check("every key shows its letter", [k for k in "zsxdcvgbhnjm" if k.encode() not in texts], [])


def test_games_and_notes():
    import games
    import notes

    started = []
    saved = swap(games, {"best": lambda name: 9999999, "play": started.append, "flush": lambda now=False: None})
    try:
        screen("games", games.show, games, ("down", "enter", "3", "q"))
    finally:
        unswap(games, saved)
    check("the chosen one, then the third", started, ["tetris", "space"])

    data = [{"t": LONG, "b": LONG * 3, "ts": "12-16 08:00", "done": False}, {"t": "b", "b": "b", "ts": "", "done": True}]
    saved = swap(notes, {"_NOTES": data, "_save_notes": lambda n: True, "_read_key": lambda: "esc"})
    try:
        screen("notes", notes.screen, None, ("x", "enter", "q"))
        check("x ticks it off", data[0]["done"], True)
    finally:
        unswap(notes, saved)

    def pressed(*names):
        left = list(names)
        return lambda title, labels, hints, footer, pos, marks: left.pop(0)

    data = [{"t": "a", "b": "a", "done": False}, {"t": "b", "b": "b", "done": True}]
    saved = swap(notes, {"_NOTES": data, "_save_notes": lambda n: True, "_confirm": lambda q, d="": True, "_pick": pressed(("d", 0), ("c", 0), ("x", None), ("q", None))})
    try:
        notes.screen()
        check("d deletes one, c clears the done, an empty list is fine", data, [])
    finally:
        unswap(notes, saved)


def test_note_messages_stay():
    # the list is drawn over what an action printed: a failure, or a cut, waits
    import notes

    def run(lines, saves, *pressed):
        left = list(pressed) + [("q", None)]
        waits = []
        stubs = {
            "_NOTES": [{"t": "a", "b": "a", "done": True}],
            "_save_notes": lambda n: saves,
            "_confirm": lambda q, d="": True,
            "_pick": lambda title, labels, hints, footer, pos, marks: left.pop(0),
            "_wait_key": lambda: waits.append(1),
            "add_lines": lambda: notes.add(lines),
        }
        saved = swap(notes, stubs)
        try:
            notes.screen()
        finally:
            unswap(notes, saved)
        return len(waits)

    check("a short note goes on", run("short", True, ("a", 0)), 0)
    check("a cut one waits", run("x" * 900, True, ("a", 0)), 1)
    check("so does one not saved", run("short", False, ("a", 0)), 1)
    check("x, d and c when they fail", run("", False, ("x", 0), ("d", 0), ("c", 0)), 3)
    check("and not when they work", run("", True, ("x", 0), ("x", 0), ("c", 0)), 0)


def test_menu_screens():
    import menu

    class News:
        def has_digests(self):
            return False

    saved = swap(menu, {"_load": lambda name: News()})
    try:
        texts = words(screen("news", menu._news, menu, ("q",)))
        check("News shows all its keys", [k for k in (b"feeds", b"Miniflux", b"last", b"mark read", b"back") if k not in texts], [])
    finally:
        unswap(menu, saved)

    class Clock:
        def __init__(self):
            self.said = []

        def __getattr__(self, name):
            return lambda *a: self.said.append((name,) + a)

    # the zone: only a chosen row changes it
    for pressed, want in (
        (("q",), []),
        (("esc",), []),
        (("w", "left"), []),
        (("2", "x"), [("set_utc_offset", 0), ("set_dst", True)]),
        (("down", "down", "enter", "x"), [("set_utc_offset", 0), ("set_dst", False)]),
    ):
        clock = Clock()
        screen("time zone {}".format(pressed), lambda: menu._set_zone(clock), None, pressed)
        check("what {} sets".format(pressed), clock.said, want)

    # Clock without the framebuffer: printed, and every turn reads a key
    if pu.drawn() is None:
        clock = Clock()
        asked = []
        left = ["t", "l", None]
        saved = swap(menu, {"_load": lambda name: clock, "_choose": lambda title, body, keys: (asked.append(title), left.pop(0))[1], "_wait_key": lambda: asked.append("wait")})
        try:
            menu._clock()
        finally:
            unswap(menu, saved)
        check("a printed clock reads keys", (asked, clock.said), (["Clock", "wait", "Clock", "Clock"], [("timer_toggle",), ("live",)]))


def test_settings_and_boxes():
    import settings as st
    import themes

    applied = []
    store = dict(pu.SETTINGS_DEFAULTS)
    saved = swap(st, {"_settings": lambda: store, "_set_setting": lambda k, v: store.update({k: v}), "_backlight": lambda *a: 15, "_keyboard_light": lambda *a: 0})
    real = themes.apply
    themes.apply = applied.append
    try:
        screen("settings", st.show, None, ("down", "right", "right", "left", "q"))
    finally:
        themes.apply = real
        unswap(st, saved)
    names = themes.names()
    check("the theme changes as you press", applied, [names[1], names[2], names[1]])
    check("and is kept", store["theme"], names[1])
    screen("a long question", lambda: pu.confirm("Delete this file?", LONG[:46]), None, ("n",))
    screen("a game's box", lambda: gfx.box((("Game over", 9), ("Score 9999999", 7)), (("Enter", "again"), ("q", "back"))))


def test_speed_dial():
    import settings as st

    store = dict(pu.SETTINGS_DEFAULTS)
    asked = []
    changed = {"_settings": lambda: store, "_set_setting": lambda k, v: store.update({k: v})}
    changed["_confirm"] = lambda *a: asked.append((a[0], store["fast_screen"])) and False
    changed["_notice"] = lambda *a: asked.append(a[0])
    saved = swap(st, changed)
    real = st.speed.apply
    st.speed.apply = lambda mhz, fast: True
    try:
        texts = screen("the dial", st.speed_screen, st, ("right", "right", "right", "right", "right", "right", "left", "f", "q"))
        check("it stops at the end, then one down", store["mhz"], 190)
        check("each number drawn", [t for t in (b"150", b"200") if t in words(texts)], [b"150", b"200"])
        want = [("Is the picture clean?", False)]  # asked before it is saved
        check("the faster picture is asked about, and goes back", (asked, store["fast_screen"]), (want, False))
        del asked[:]
        store.update({"fast_screen": True, "mhz": 150})
        screen("turned with the fast screen on", st.speed_screen, st, ("right", "right", "left", "left", "q"))
        check("back where it was seen clean: no question", (asked, store["fast_screen"], store["mhz"]), ([], True, 150))
        screen("faster with the fast screen on", st.speed_screen, st, ("right", "right", "q"))
        check("one question, at the end", (asked, store["fast_screen"], store["mhz"]), ([("Is the picture clean?", False)], False, 170))
        screen("standard", st.speed_screen, st, ("s", "q"))
        check("back as made", store["mhz"], 150)
        st.speed.apply = lambda mhz, fast: False
        screen("music on", st.speed_screen, st, ("right", "q"))
        check("refused with the music on", (store["mhz"], asked[-1]), (150, "Stop the music first"))
    finally:
        st.speed.apply = real
        unswap(st, saved)


def test_speed_given_up():
    import menu

    screen("what the launcher says then", lambda: pu.notice("The last starts at 200 MHz did not get here: back to 150 MHz."), None, ("enter",))
    changed = {"_start_work": lambda: LONG, "_autoconnect": lambda: None, "_hints": lambda: [""] * 16}
    changed.update({"_ensure_screen": lambda: None, "_apply_settings": lambda: None})
    saved = swap(menu, changed)
    said = []
    real = menu._notice
    menu._notice = lambda text: said.append(text)
    try:
        screen("and the menu opens", lambda: menu._loop(False, "gone back"), menu, ("q",))
        check("said once", said, ["gone back"])
    finally:
        menu._notice = real
        unswap(menu, saved)


def test_home_and_homelab():
    import home
    import homelab
    import router

    config = {"sonos": {"host": "10.0.0.2", "name": LONG}, "hue": {"host": "10.0.0.3", "user": "k"}}
    rooms = [[str(i), LONG[i:], i % 2 == 0, 100, "Room"] for i in range(11)]
    saved = swap(home, {"_config": lambda: config, "_check_wifi": lambda: True, "rooms": lambda hue: rooms, "_confirm": lambda *a: False})
    try:
        for sonos in (("PLAYING", LONG, LONG, 100), ("STOPPED", "", "", 0)):
            home.playing = lambda host: sonos
            screen("home", home.show, home, ("down", "right", "down", "down", "down", "down", "down", "up", "left", "0", "q"))
        home.rooms = lambda hue: []
        screen("home without rooms", home.show, home, ("down", "q"))
    finally:
        unswap(home, saved)
    power = {"name": LONG, "host": "a", "mac": "x", "off": {"key": "k"}}
    config = {"boxes": [power, dict(power, off=None), power], "metrics": {"url": "u"}, "github": {"token": "t"}}
    pulls = [(LONG, 12345, LONG, state) for state in ("SUCCESS", "FAILURE", "PENDING", "")]
    saved = swap(homelab, {"load_json": lambda path: config, "_check_wifi": lambda: True, "box_up": lambda *a: True, "_poll_key": lambda: None, "box_note": lambda box: (LONG, True)})
    saved.update(swap(homelab, {"_clock_synced": lambda: True, "_local_time": lambda: (2026, 9, 30, 20, 58, 0, 2)}))
    real = (homelab.metrics, homelab.github)
    try:
        for values, github in (([100, 75.5, 0, 0, 12, None], (99, pulls, [LONG], True)), ([None] * 6, (0, [], [], False))):
            homelab.metrics = lambda c: values
            homelab.github = lambda c: github
            homelab._STATE.clear()
            texts = screen("homelab", homelab.show, homelab, ("q",))
            check("how old it is, in the header", b"as of 20:58" in words(texts), True)
            homelab.box_up = lambda *a: False
            screen("homelab, all off", homelab.show, homelab, ("r", "q"))
            homelab._STATE["boxes"] = {0: "switching off 119 s", 1: None}
            screen("homelab, switching", lambda: homelab._Screen(config, gfx).draw(), homelab)
            homelab.box_up = lambda *a: True

        def fails(c):
            raise ValueError(LONG)

        homelab.metrics = homelab.github = fails
        homelab._STATE.clear()
        screen("homelab, no answer", homelab.show, homelab, ("r", "q"))
    finally:
        homelab.metrics, homelab.github = real
        homelab._STATE.clear()
        unswap(homelab, saved)
    states = {"line": lambda h: (True, 10**8, LONG[:20], 10**9, 10**8), "model": lambda h: LONG[:30], "gateway": lambda: "10.0.0.1"}
    states.update({"traffic": lambda h: (10**9, 0), "_check_wifi": lambda: True})
    saved = swap(router, states)
    try:
        screen("router", router.show, router, (None, "q"))
    finally:
        unswap(router, saved)


def test_lock():
    import lock

    sealed = lock.sealed("12345678")
    settings = pu._SETTINGS[0]
    pu._SETTINGS[0] = dict(pu.SETTINGS_DEFAULTS, pin=sealed)
    saved = swap(lock, {"_clock_synced": lambda: True, "_local_time": lambda: (2026, 9, 30, 20, 58, 0, 2)})
    try:
        for lost in (True, False):
            guard = lock.Guard()

            def typed():
                guard.show()
                guard.lost = lost
                for byte in b"1234567":
                    guard.key(byte)
                guard.until = pu.ticks_add(pu.ticks_ms(), 959000)
                guard.tick(pu.ticks_ms())
                guard.hide()

            screen("lock", typed)
            guard.until = None
    finally:
        pu._SETTINGS[0] = settings
        unswap(lock, saved)


def test_launcher_tiles():
    import menu

    hints = [LONG] * len(menu._APPS)
    for clock in (True, False):
        saved = swap(menu, {"_clock_synced": lambda: clock, "_news_line": lambda: LONG})
        try:
            for i in range(len(menu._APPS)):
                screen("home, app {}".format(i), lambda: menu._draw(i, hints))
        finally:
            unswap(menu, saved)


def unload():
    # The apps a test loaded, as the launcher does when memory is short:
    # all of them together do not fit on the device.
    for name in ("menu", "ai_chat", "files", "rss_news", "reader", "weather", "cal", "clock_ntp", "sys_status", "wifi_manager",
                 "transfer", "music", "synthesizer", "games", "snake", "tetris", "space", "notes", "apps", "settings", "speed",
                 "home", "homelab", "router", "scientific_calc", "lock"):
        sys.modules.pop(name, None)
    gc.collect()


run(globals(), unload)
