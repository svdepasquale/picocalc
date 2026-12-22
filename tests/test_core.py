try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for pico_utils, the launcher menu, go, main and the boot hook
# (default_style). gfx and its console: test_gfx.py.
# Run from the repo root with either interpreter:
#   python3 tests/test_core.py
#   micropython tests/test_core.py


# ── pico_utils ──────────────────────────────────


def test_local_time_offset():
    saved = pu.CLOCK_CONFIG_FILE
    pu.CLOCK_CONFIG_FILE = TMP
    try:
        rm_tmp(TMP)
        check("no config -> 0", pu.utc_offset_hours(), 0)
        pu.save_json(TMP, {"utc_offset": 2})
        check("offset read", pu.utc_offset_hours(), 2)
        # builtin modules can't be monkeypatched on MicroPython: compare
        # the two clocks' time of day instead (tolerates a tick between calls)
        a = pu.local_time(0)
        b = pu.local_time()
        diff = ((b[3] * 3600 + b[4] * 60 + b[5]) - (a[3] * 3600 + a[4] * 60 + a[5])) % 86400
        check("local_time shifts by offset", diff in (7200, 7201), True)
    finally:
        pu.CLOCK_CONFIG_FILE = saved
        rm_tmp(TMP)


def test_wrap_text():
    code = "def f(x):\n    if x:\n        return 1"
    check("code keeps its indentation", pu.wrap_text(code, 32), ["def f(x):", "    if x:", "        return 1"])
    check("indent on the first line only", pu.wrap_text("  - one two three", 10), ["  - one", "two three"])
    check("indent at most half", pu.wrap_text(" " * 12 + "x", 10), ["     x"])
    check("indented long word", pu.wrap_text("  abcdefghijkl", 10), ["  abcdefgh", "ijkl"])
    # as before
    check("words wrap", pu.wrap_text("one two three four", 9), ["one two", "three", "four"])
    check("gaps collapse", pu.wrap_text("a  b   c ", 10), ["a b c"])
    check("tab is no indent", pu.wrap_text("\tx", 10), ["x"])
    check("blank lines kept", pu.wrap_text("a\r\n\n  \nb", 10), ["a", "", "", "b"])
    check("long word split", pu.wrap_text("x" * 25, 10), ["x" * 10, "x" * 10, "x" * 5])


# keys: feed raw bytes the way the PicoCalc driver emits them


def test_decode_keys():
    cases = [
        (b"a", "a"),
        (b"\r", "enter"),
        (b"\x7f", "backspace"),
        (b"\x1b\x1b", "esc"),
        (b"\x1b", "esc"),
        (b"\x1b[A", "up"),
        (b"\x1b[B", "down"),
        (b"\x1b[C", "right"),
        (b"\x1b[D", "left"),
        (b"\x1b[1;2A", "up"),
        (b"\x1b[H", "home"),
        (b"\x1b[F", "end"),
        (b"\x1b[3~", "del"),
        (b"\x1bOC", "right"),
        (b"\x1bx", "x"),
        (b"\x04", "eof"),
    ]
    try:
        for raw, want in cases:
            keys_from(raw)
            check("key " + repr(raw), pu.read_key(), want)
        keys_from(b"\x03")
        try:
            pu.read_key()
            check("ctrl-c raises", False, True)
        except KeyboardInterrupt:
            pass
    finally:
        pu._key_byte = REAL_KEY_BYTE


def test_read_line_mask_and_edit():
    try:
        keys_from(b"ab\x7fc\r")
        check("backspace edits", pu.read_line("", mask="*"), "ac")
        keys_from(b"xy\x1b\x1b")
        check("esc cancels", pu.read_line(""), None)
    finally:
        pu._key_byte = REAL_KEY_BYTE


def test_browse_items_keys():
    items = ["a", "b", "c", "d"]
    try:
        keys_from(b"nn\x1b[Dq")
        check("n n left q", pu.browse_items("T", items), "b")
        keys_from(b"3\rq")
        check("jump to 3", pu.browse_items("T", items), "c")
        keys_from(b"\x1b\x1b")
        check("esc quits", pu.browse_items("T", items, 4), "d")
        seen = []
        keys_from(b"xq")
        pu.browse_items("T", items, 2, on_key=lambda k, it, pos: seen.append((k, it, pos)))
        check("on_key extra", seen, [("x", "b", 1)])
    finally:
        pu._key_byte = REAL_KEY_BYTE


def test_paged_lines_stop():
    try:
        keys_from(b"q")
        check("q stops", pu.paged_lines([str(i) for i in range(20)], page_lines=5), 20)
        keys_from(b"  ")
        check("keys page on", pu.paged_lines([str(i) for i in range(12)], page_lines=5), 12)
    finally:
        pu._key_byte = REAL_KEY_BYTE


class FakePoll:
    def __init__(self, ready):
        self.ready = ready

    def poll(self, timeout=0):
        return [1] if self.ready else []


class IdleVt(FakeVt):
    def readinto(self, buf):
        return 0


def test_host_takeover():
    # USB input while the PicoCalc keyboard is the key source is a host tool
    # asking for the REPL: it must not be read as keys.
    saved = pu._terminal
    try:
        idle = IdleVt()
        pu._terminal = lambda: idle
        pu._STDIN_POLL = FakePoll(False)
        check("nothing pending", pu._poll_byte(), None)
        pu._STDIN_POLL = FakePoll(True)
        try:
            pu._poll_byte()
            check("usb input hands over", False, True)
        except pu.HostTakeover:
            pass
        check("not an Exception", issubclass(pu.HostTakeover, Exception), False)
        check("not a Ctrl+C", issubclass(pu.HostTakeover, KeyboardInterrupt), False)
    finally:
        pu._terminal = saved
        pu._STDIN_POLL = None


# lists


def test_pick_keys():
    try:
        keys_from(b"\x1b[B\x1b[Bx")
        check("down down x", pu.pick("T", ["a", "b", "c"]), ("x", 2))
        keys_from(b"2")
        check("digit picks", pu.pick("T", ["a", "b", "c"]), ("enter", 1))
        keys_from(b"9q")
        check("digit past end ignored", pu.pick("T", ["a", "b"]), ("q", 0))
        keys_from(b"\x1b[Ak\x1b[Bn")
        check("clamped at top", pu.pick("T", ["a", "b"]), ("n", 1))
        keys_from(b"n")
        check("empty list", pu.pick("T", []), ("n", None))
        keys_from(b"j" * 40 + b"x")
        check("scrolls", pu.pick("T", [str(i) for i in range(50)]), ("x", 40))
        keys_from(b"jq")
        rows = ((("a", "b"),), (("c", "d"),))
        check("two footer rows", pu.pick("T", ["a", "b"], footer=rows, pos=1), ("q", 1))
        keys_from(b"\x1b[B\r")
        check("select_list enter", pu.select_list("T", ["a", "b"]), 1)
        keys_from(b"zj\r")
        check("select_list other key", pu.select_list("T", ["a", "b"]), 1)
        keys_from(b"\x1b\x1b")
        check("select_list esc", pu.select_list("T", ["a", "b"]), None)
    finally:
        pu._key_byte = REAL_KEY_BYTE


# screen: the CP437 writer that replaces the firmware's vt.write()


def test_screen_term_bytes_and_cp437():
    vt = FakeVt()
    term = pu._ScreenTerm(vt)
    raw = "città è ’ok…".encode()
    check("returns bytes, not chars", term.write(bytearray(raw)), len(raw))
    check("cp437 glyph codes", vt.drawn[-1], "citt\x85 \x8a 'ok...")
    check("bad utf-8 never raises", term.write(bytearray(b"a\xa0b")), 3)
    check("bad byte shown as ?", vt.drawn[-1], "a?b")
    check("ascii untouched", pu.to_cp437("plain"), "plain")
    check("upper accent folded", pu.to_cp437("È €"), "E EUR")
    check("left arrow folds, right maps", pu.to_cp437("←→"), "<\x1a")


def _cp437_one_by_one(text):
    out = []
    for ch in text:
        if ord(ch) < 128:
            out.append(ch)
            continue
        idx = pu._CP437_SRC.find(ch)
        out.append(pu._CP437_DST[idx] if idx >= 0 else pu._FOLDS.get(ch, "?"))
    return "".join(out)


def test_cp437_replace_matches_loop():
    samples = [
        "città è ’ok…",
        "\x1b[38;5;8m─────\x1b[0m ≈ » ¶ ° ≡ ± ∩ Θ ■ ▬ ► §",
        "Perché più già",
        "á\xa0é",  # á maps to 0xa0, a real NBSP must not take its glyph
        "€ … — “quoted” ✓",
    ]
    for text in samples:
        check("cp437 " + repr(text[:12]), pu.to_cp437(text), _cp437_one_by_one(text))


class EioVt(FakeVt):
    def readinto(self, buf):
        raise OSError(5)


class CaptureBugVt(FakeVt):
    # The firmware's Ctrl+U screenshot raised AttributeError from readinto().
    def readinto(self, buf):
        raise AttributeError("'PicoDisplay' object has no attribute 'buffer'")


def test_screen_term_survives_keyboard_eio():
    term = pu._ScreenTerm(EioVt())
    check("EIO read is no key", term.readinto(bytearray(1)), None)
    check("firmware bug is no key", pu._ScreenTerm(CaptureBugVt()).readinto(bytearray(1)), None)
    saved = pu._terminal
    try:
        eio = EioVt()
        pu._terminal = lambda: eio
        pu._STDIN_POLL = False
        check("poll survives EIO", pu._poll_byte(), None)
        bug = CaptureBugVt()
        pu._terminal = lambda: bug
        check("poll survives a firmware bug", pu._poll_byte(), None)
    finally:
        pu._terminal = saved
        pu._STDIN_POLL = None


def test_screen_term_print_path():
    # MicroPython's print(file=...) goes through mp_stream_write, the same
    # retry-on-short-write loop dupterm uses; CPython hands write() a str.
    if sys.implementation.name != "micropython":
        return
    vt = FakeVt()
    term = pu._ScreenTerm(vt)
    print("perché", file=term)
    check("one write per chunk", vt.drawn[0], "perch\x82")
    check("no tail re-send", len(vt.drawn), 2)  # text, then "\n"


class FakeOs:
    def __init__(self, current):
        self.slot = current

    def dupterm(self, stream):
        prev, self.slot = self.slot, stream
        return prev


def test_install_screen():
    saved = (pu.os, pu._terminal)
    try:
        vt = FakeVt()
        pu._terminal = lambda: vt
        pu.os = FakeOs(vt)
        check("wraps the PicoCalc terminal", pu._install_screen(), True)
        wrapper = pu.os.slot
        check("wrapper attached", getattr(wrapper, "_cp437_screen", False), True)
        check("already wrapped stays", pu._install_screen(), True)
        check("no double wrap", pu.os.slot is wrapper, True)
        newer = FakeVt()  # boot.py ran again: new terminal, stale wrapper
        pu._terminal = lambda: newer
        check("stale wrapper replaced", pu._install_screen(), True)
        check("wraps the new terminal", pu.os.slot._term is newer, True)
        pu._terminal = lambda: vt
        pu.os = FakeOs(None)
        check("re-attaches a detached screen", pu._install_screen(), True)
        check("wrapper in the empty slot", getattr(pu.os.slot, "_cp437_screen", False), True)
        other = object()
        pu.os = FakeOs(other)
        check("foreign terminal left alone", pu._install_screen(), False)
        check("foreign restored", pu.os.slot is other, True)
    finally:
        pu.os, pu._terminal = saved


# time


def test_weekday_and_eu_dst():
    check("2026-10-04 is Sunday", pu._weekday(2026, 10, 4), 6)
    check("2026-03-29 is Sunday", pu._weekday(2026, 3, 29), 6)
    cases = [
        ((2026, 1, 15, 12), False),
        ((2026, 3, 29, 0), False),
        ((2026, 3, 29, 1), True),
        ((2026, 7, 1, 0), True),
        ((2026, 10, 25, 0), True),
        ((2026, 10, 25, 1), False),
        ((2026, 12, 1, 0), False),
        ((2027, 3, 28, 1), True),
        ((2027, 10, 31, 0), True),
    ]
    for t, want in cases:
        check("dst " + repr(t), pu.eu_dst_active(t), want)


# ── menu, go ────────────────────────────────────


def test_menu_imports():
    import menu

    check("menu apps", len(menu._APPS), 16)
    check("one key each", len(menu._KEY_INDEX), len(menu._APPS))
    check("new keys", [menu._KEY_INDEX[k] for k in ("1", "0", "m", "a", "g", "c", "h", "o")], [0, 9, 10, 11, 12, 13, 14, 15])
    check("Wi-Fi and Transfer keep a key", [k in menu._KEY_INDEX for k in menu._SHORTCUTS], [False, False])
    check("every app described", sorted(menu._ABOUT), sorted(app[0] for app in menu._APPS))
    long = [k for k, about in menu._ABOUT.items() if len(menu._wrap_text(about, menu._TEXT_COLS)) > menu._PANEL_TEXT]
    check("every description fits its panel", long, [])
    check("every name fits its tile", [app[3] for app in menu._APPS if len(app[3]) * 6 > menu._TILE_W], [])
    check("the grid is full", len(menu._APPS) % menu._COLS, 0)
    last = menu._PANEL_Y + menu._PANEL_H
    check("grid, panel and keys fit", last <= 300, True)
    moves = [menu._step(a, k) for a, k in ((0, "left"), (3, "right"), (1, "up"), (14, "down"), (5, "down"))]
    check("arrows on the grid, wrapping", moves, [15, 4, 13, 2, 9])


def test_menu_unload_spares_background_work():
    # Low on memory, the launcher unloads idle apps before opening another,
    # but not one whose service or tick runs: a new import would be a second
    # copy, and the first one's Wi-Fi join went on switching networks.
    import menu

    class Mod:
        pass

    idle, busy, ticking = Mod(), Mod(), Mod()
    busy.service = lambda now, waiting: True
    ticking.tick = lambda: None
    names = ("_t_idle", "_t_busy", "_t_tick")
    for name, mod in zip(names, (idle, busy, ticking)):
        sys.modules[name] = mod
    saved = swap(menu, {"_APP_MODULES": names + ("_t_new",), "_mem_free": lambda: 0})
    pu.add_service(busy.service)
    pu.set_tick(ticking.tick)
    try:
        try:
            menu._load("_t_new")
        except ImportError:
            pass  # no such module: only the unloading matters here
        check("idle unloaded, working kept", [n in sys.modules for n in names], [False, True, True])
    finally:
        pu.remove_service(busy.service)
        pu.set_tick(None)
        unswap(menu, saved)
        for name in names:
            sys.modules.pop(name, None)


def test_menu_unloads_the_users_last():
    import menu

    class Mod:
        def __init__(self, held):
            self.busy = lambda: held

    names = ("_t_chat", "_t_idle")
    got = []
    for after in (200000, 90000):  # free once the idle one is gone
        free = [100000, after, after]
        sys.modules.update({"_t_chat": Mod(True), "_t_idle": Mod(False)})
        saved = swap(menu, {"_APP_MODULES": names, "_mem_free": lambda: free.pop(0)})
        try:
            menu._load("sys")
            got.append([n in sys.modules for n in names])
        finally:
            unswap(menu, saved)
            for name in names:
                sys.modules.pop(name, None)
    check("a chat stays unless it must go", got, [[True, False], [False, False]])


def test_go_run_or_imported():
    # Executed rather than imported (mpremote run go.py, r on /go.py in
    # Files), go was never in sys.modules: dropping itself must not raise.
    class FakeMenu:
        runs = 0

        def run(self):
            FakeMenu.runs += 1

    saved = sys.modules.get("menu")
    sys.modules["menu"] = FakeMenu()
    root = pu.__file__.rsplit("/", 1)[0] if "/" in pu.__file__ else "."  # where the toolkit is
    try:
        sys.modules.pop("go", None)
        with open(root + "/go.py") as f:
            exec(f.read(), {"__name__": "__main__"})
        check("run as a script", FakeMenu.runs, 1)
        if sys.implementation.name == "micropython":  # CPython's import wants it kept
            import go  # noqa: F401

            check("import go opens it", FakeMenu.runs, 2)
            check("and drops itself", "go" in sys.modules, False)
    finally:
        if saved is None:
            sys.modules.pop("menu", None)
        else:
            sys.modules["menu"] = saved


def test_boot_files():
    # boot.py imports the default_style.py hook before it builds screen and
    # keyboard: a hook that fails to compile leaves both dead. main.py runs on
    # firmwares without a frozen one. Host only: the device has compiled the
    # hook at boot, and RAM is tight there.
    if sys.platform == "rp2":
        return

    class Fake:
        runs = 0
        ms = 0

        def run(self):
            Fake.runs += 1

        def ticks_ms(self):
            return self.ms

    class Kbd:
        def __init__(self):
            self.hardwarekeyBuf = bytearray()

        def keyCount(self):
            return 0

    root = pu.__file__.rsplit("/", 1)[0] if "/" in pu.__file__ else "."
    with open(root + "/main.py") as f:
        main = f.read()
    with open(root + "/default_style.py") as f:
        hook = f.read()
    init = Kbd.__init__
    clock, fake_pc = Fake(), Fake()
    fake_pc.PicoKeyboard = Kbd
    names = ("menu", "picocalc", "time")
    saved = [sys.modules.get(n) for n in names]
    cwd = os.getcwd()
    try:
        sys.modules["menu"] = Fake()
        exec(main, {"__name__": "__main__"})
        check("main.py opens the launcher", Fake.runs, 1)
        sys.modules["picocalc"], sys.modules["time"] = fake_pc, clock
        os.chdir(root)  # the hook looks for go.py in the current folder
        for ms, typed in ((150, b"import go\r"), (6000, b"")):
            clock.ms = ms
            Kbd.__init__ = init
            ns = {"__name__": "default_style"}
            exec(hook, ns)
            style = ns.get("syntax_style")
            check("pye's colours", isinstance(style, dict) and style.get("def"), "\x1b[37;44m")
            keys = (bytes(Kbd().hardwarekeyBuf), bytes(Kbd().hardwarekeyBuf))
            check("typed once at %d ms" % ms, keys, (typed, b""))
            check("__init__ put back at %d ms" % ms, Kbd.__init__ is init, True)
    finally:
        os.chdir(cwd)
        for n, m in zip(names, saved):
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m


def test_bug_report_names_each_module_once():
    # GitHub refuses a form with an option listed twice, and blank issues are off
    try:
        with open(HERE + "/../.github/ISSUE_TEMPLATE/bug_report.yml") as f:
            text = f.read()
    except OSError:  # the device
        return
    options = text.split("options:")[1].split("validations:")[0]
    options = [line.strip()[2:] for line in options.split("\n") if line.strip()]
    check("no option twice", [option for option in options if options.count(option) > 1], [])
    named = " ".join(options).split()
    modules = [name[:-3] for name in os.listdir(HERE + "/..") if name.endswith(".py")]
    check("every module, once", sorted([name for name in modules if named.count(name) != 1]), [])


run(globals())
