try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for files, apps and scientific_calc.
# Run from the repo root with either interpreter:
#   python3 tests/test_tools.py
#   micropython tests/test_tools.py


# ── scientific_calc ─────────────────────────────

import scientific_calc as sc


def test_format_result():
    check("small int", sc._format_result(42), "42")
    check("integral float", sc._format_result(3.0), "3")
    check("2**100 fits 30", sc._format_result(2 ** 100, 30), "1.2676506002282294014967032e30")
    check("30! no cut digits", sc._format_result(sc._calc_factorial(30), 10), "2.65253e32")
    check("negative big", sc._format_result(-(10 ** 40), 12), "-1.000000e40")
    check("round up carries", sc._format_result(99999999999, 8), "1.000e11")
    check("inf", sc._format_result(float("inf")), "inf")
    check("-inf", sc._format_result(float("-inf")), "-inf")
    check("nan", sc._format_result(float("nan")), "nan")


def test_long_result_is_whole():
    # two lines of 38 cut 2^1000 before its exponent
    def body(fake, vt):
        import gfx

        gfx.begin()
        gfx.app()
        saved = swap(sc, {"_format_result": lambda value: "1.07150860718626732094842504906000181056140481e301", "_store": lambda e, r: None})
        drawn = []
        try:
            sc.print = lambda *a: drawn.append(a[0])
            sc._print_result("2**1000", 2)
        finally:
            del sc.print
            unswap(sc, saved)
        check("one line, the exponent in it", (len(drawn), "e301" in drawn[0]), (1, True))
        del fake.calls[:]
        saved = swap(sc, {"_store": lambda e, r: None})
        try:
            sc._print_result("6*7", 42)
        finally:
            unswap(sc, saved)
        check("a short one is big", [c[1] for c in fake.calls if c[0] == "text"], [b"= 42"])

    with_display(body)


def test_format_result_float32():
    # rp2 floats are float32: the values the device produces, shown as there.
    saved = sc._SINGLE
    try:
        sc._SINGLE = True
        check("1e11", sc._format_result(99999997952.0), "1e+11")
        check("100000000/3", sc._format_result(33333334.0), "3.333333e+07")
        check("exp(20)", sc._format_result(485165184.0), "4.851652e+08")
        check("integral below 1e7", sc._format_result(9999999.0), "9999999")
        check("1/3", sc._format_result(0.3333333432674408), "0.3333333")
        check("small negative", sc._format_result(-1.2345678e-05), "-1.234568e-05")
        check("history column: fewer digits", sc._format_result(33333334.0, 10), "3.3333e+07")
        check("ints stay exact", sc._format_result(2 ** 40), "1099511627776")
    finally:
        sc._SINGLE = saved


def test_calc_huge_ints():
    # str() of an int is quadratic (2**100000 took seconds on the device):
    # from 10**1000 on none is printed, nor kept in the history.
    saved = (sc._LAST, list(sc._HISTORY))
    try:
        big = 10 ** 1000
        check("too large", sc._format_result(big), "too large to show")
        check("negative too", sc._format_result(-big), "too large to show")
        check("170! still shown", sc._format_result(sc._calc_factorial(170), 12), "7.257416e306")
        check("2^1000 still shown", sc._format_result(2 ** 1000, 12), "1.071509e301")
        check("a carry to e10 still fits", [len(sc._fit_int(v, w)) for v, w in ((-(10**10 - 1), 10), (10**100 - 1, 50))], [10, 50])
        try:
            sc._calc_factorial(2.5)
            check("2.5! refused", "2", "ValueError")
        except ValueError:
            pass
        del sc._HISTORY[:]
        sc._store("10**1000", big)
        check("ans keeps it", sc._LAST == big, True)
        check("the history doesn't", sc._HISTORY, [])
    finally:
        sc._LAST = saved[0]
        sc._HISTORY[:] = saved[1]


def test_calc_degrees():
    # Degrees: zeros at multiples of 90 come out as zeros (float32's pi made
    # sin(180) -8.7e-08) and tan(90) is an error, not -22877332.
    import math

    saved = (sc.DEG_MODE, sc._LAST, list(sc._HISTORY))
    try:
        sc.DEG_MODE = True
        ns = sc._calc_namespace()  # what the prompt evaluates with
        check("sin(180)", ns["sin"](180), 0)
        check("cos(90)", ns["cos"](90), 0)
        check("sin(540)", ns["sin"](540), 0)
        check("tan(180)", ns["tan"](180), 0)
        check("sin(-90)", abs(ns["sin"](-90) + 1) < 1e-6, True)
        check("reduced before converting", abs(ns["sin"](360 * 10 ** 20 + 30) - 0.5) < 1e-6, True)
        check("tan(45)", abs(ns["tan"](45) - 1) < 1e-6, True)
        undefined = []
        for angle in (90, -90, 270, 450.0):
            try:
                ns["tan"](angle)
            except ValueError:
                undefined.append(angle)
        check("tan at odd multiples of 90", undefined, [90, -90, 270, 450.0])
        check("sin() at the REPL too", sc.sin(180), 0)
        sc.DEG_MODE = False
        check("radians untouched", ns["sin"](math.pi) != 0, True)
    finally:
        sc.DEG_MODE, sc._LAST = saved[:2]
        sc._HISTORY[:] = saved[2]


def test_calc_ans_chaining():
    saved = sc._LAST
    try:
        sc._LAST = 10
        check("+ chains", sc._prepare_expr("+5"), "ans+5")
        check("* chains", sc._prepare_expr("*2"), "ans*2")
        check("- stays negative", sc._prepare_expr("-5"), "-5")
        check("^2 chains as a power", sc._prepare_expr("^2"), "ans**2")
        sc._LAST = None
        check("no ans yet", sc._prepare_expr("+5"), "+5")
        check("^ is a power, not XOR", eval(sc._prepare_expr("2^10")), 1024)
        check("10^3", eval(sc._prepare_expr("10^3")), 1000)
    finally:
        sc._LAST = saved


def test_calc_prompt():
    # What the calc's help lists works at its prompt: deg, rad, history...
    # as commands; ln, store() and recall() in expressions.
    saved = (sc.safe_input, sc._calc_help, sc.clip, sc._LAST, list(sc._HISTORY), dict(sc._VARS), sc.DEG_MODE)
    script = ["2^10", "^2", "deg", "sin(90)", 'store("r", 7)', "r*2", "ln(1)", 'recall("r")']
    script += ["nope + 1", "history", "last", "variables()", "h", "rad()", "q"]
    helps = []
    limits = []
    real_clip = sc.clip
    try:
        sc._LAST = None
        del sc._HISTORY[:]
        sc._VARS.clear()
        sc.safe_input = lambda prompt: script.pop(0)
        sc._calc_help = lambda: helps.append(1)
        sc.clip = lambda text, limit: limits.append(limit) or real_clip(text, limit)
        sc.calc()
        check("results kept", [item["result"] for item in sc._HISTORY], [1024, 1048576, 1, 14, 0])
        check("store() at the prompt", sc._VARS, {"r": 7})
        check("the calc's own help", helps, [1])
        check("deg and rad() switch", sc.DEG_MODE, False)
        check("errors clipped to the screen", sc.DISPLAY_WIDTH - 5 in limits, True)
        check("every line read", script, [])
    finally:
        sc.safe_input, sc._calc_help, sc.clip, sc._LAST = saved[:4]
        sc._HISTORY[:] = saved[4]
        sc._VARS.clear()
        sc._VARS.update(saved[5])
        sc.DEG_MODE = saved[6]


# apps from the SD card

import gfx  # the console run_app() puts back, in test_app_puts_back_cwd_and_console


def test_app_header():
    import apps

    check("two fields", apps.parse_header("# picocalc-app: Tetris | Blocks"), ("Tetris", "", "Blocks"))
    check("three fields", apps.parse_header("# picocalc-app: Tetris | Games | Blocks "), ("Tetris", "Games", "Blocks"))
    check("name only", apps.parse_header("# picocalc-app:Hello"), ("Hello", "", ""))
    check("no name", apps.parse_header("# picocalc-app:  | x"), None)
    check("plain comment", apps.parse_header("# hello"), None)


def test_app_discover_and_run():
    import apps

    folder = HERE + "/_tmp_apps"
    rm_tree(folder)
    os.mkdir(folder)
    try:
        write_file(folder + "/zeta.py", "# picocalc-app: Alpha | Games | fun\nimport pico_utils\npico_utils._APP_RAN = __name__\n")
        write_file(folder + "/beta.py", "import _tmp_helper\n_tmp_helper.go()\n")
        write_file(folder + "/_tmp_helper.py", "import pico_utils\ndef go():\n    pico_utils._APP_RAN = 'helper'\n")
        write_file(folder + "/._beta.py", "junk")
        write_file(folder + "/notes.txt", "x")
        write_file(folder + "/boom.py", "1/0\n")
        write_file(folder + "/leave.py", "import sys\nsys.exit()\n")
        write_file(folder + "/GAME.PY", "x = 1\n")  # how FAT lists an 8.3 name
        found = apps.discover((folder,))
        names = [app[0] for app in found]
        check("sorted, dot files and non-py skipped", names, ["_tmp_helper", "Alpha", "beta", "boom", "GAME", "leave"])
        check("header fields", found[1][:3], ("Alpha", "Games", "fun"))
        keys_from(b" ")
        check("runs as main", apps.run_app(folder + "/zeta.py"), True)
        check("saw __main__", getattr(pu, "_APP_RAN", None), "__main__")
        keys_from(b" ")
        apps.run_app(folder + "/beta.py")
        check("sibling import", getattr(pu, "_APP_RAN", None), "helper")
        check("its modules dropped", "_tmp_helper" in sys.modules, False)
        check("path restored", folder in sys.path, False)
        keys_from(b" ")
        check("error comes back", apps.run_app(folder + "/boom.py"), False)
        keys_from(b" ")
        check("sys.exit comes back", apps.run_app(folder + "/leave.py"), True)
        write_file(folder + "/_tmp_ticker.py", "import pico_utils\ndef tick():\n    pass\npico_utils.set_tick(tick)\n")
        write_file(folder + "/keeps.py", "import _tmp_ticker, _tmp_helper\n")
        keys_from(b" ")
        try:
            apps.run_app(folder + "/keeps.py")
            kept = ("_tmp_ticker" in sys.modules, "_tmp_helper" in sys.modules)
            check("a module holding the tick stays", kept, (True, False))
        finally:
            pu.set_tick(None)
            sys.modules.pop("_tmp_ticker", None)
            sys.modules.pop("_tmp_helper", None)
        check("missing dir", apps.discover((folder + "/nope",)), [])
    finally:
        pu._key_byte = REAL_KEY_BYTE
        if hasattr(pu, "_APP_RAN"):
            del pu._APP_RAN
        rm_tree(folder)


def test_app_new():
    import apps

    folder = HERE + "/_tmp_apps"
    rm_tree(folder)
    saved = swap(apps, {"APP_DIRS": (HERE + "/_tmp_none/apps", folder)})
    try:
        check("file names", [apps.file_name(n) for n in ("My App 2", "../x", "\u00e0", "")], ["my_app_2.py", "___x.py", None, None])
        path = apps.new('My "App" {0}')
        check("made, with its folder", path, folder + "/my_app_0.py")
        check("the list knows it", [app[0] for app in apps.discover((folder,))], ["My App 0"])
        with open(path) as f:
            compile(f.read(), path, "exec")
        check("never over another", apps.new("my app 0"), None)
        write_file(folder + "/Hello.py", "mine")
        check("nor one in capitals: the card takes them as one", apps.new("hello"), None)
        check("a name with nothing in it", apps.new("!!"), None)
        # the one just written is the one selected, wherever its name puts it
        picked = []
        keys = ["n", "q"]
        more = {"_pick": lambda title, labels, hints, footer, pos: (picked.append(labels[pos]), (keys.pop(0), pos))[1], "_clear_screen": lambda: None}
        more.update({"_screen_header": lambda *a: None, "_read_line": lambda *a, **k: "Zed", "_edit": lambda path: None})
        real = apps.discover
        more["discover"] = lambda: real((folder,))
        before = swap(apps, more)
        try:
            apps.launcher()
        finally:
            unswap(apps, before)
        check("the new one is selected", [name.split("  ")[0] == "Zed" for name in picked], [False, True])
    finally:
        unswap(apps, saved)
        rm_tree(folder)


def test_app_error_printed_clean():
    # an app's traceback names its file and carries its message: both are
    # text from the SD card, so no escape reaches the screen
    import apps

    out = []
    saved = swap(apps, {"print": lambda *args, **kw: out.append(" ".join(str(a) for a in args))})
    try:
        apps._print_error(ValueError("\x1b[40;1H\x1bc boom"))
    finally:
        unswap(apps, saved)
    check("cleaned", ("\x1b" in "".join(out), "boom" in "".join(out)), (False, True))


def test_app_puts_back_cwd_and_console():
    # Apps may chdir (the toolkit and its config files are found through the
    # cwd) or give the screen back to the terminal (gfx.end(), or
    # console_suspend() and an error): run_app restores both.
    import apps

    folder = HERE + "/_tmp_apps"
    rm_tree(folder)
    os.mkdir(folder)
    cwd = os.getcwd()
    saved_print = apps._print_error
    try:
        write_file(folder + "/away.py", "import os\nos.chdir(" + repr(folder) + ")\n")
        write_file(folder + "/ender.py", "import gfx\ngfx.end()\n")
        write_file(folder + "/lender.py", "import pico_utils\npico_utils.console_suspend()\n1/0\n")
        write_file(folder + "/plain.py", "x = 1\n")
        keys_from(b" ")
        apps.run_app(folder + "/away.py")
        check("cwd put back", os.getcwd(), cwd)
        os.chdir(cwd)  # HERE is relative on MicroPython: keep the rest independent

        def body(fake, vt):
            gfx.begin()
            gfx.app()
            keys_from(b" ")
            apps.run_app(folder + "/ender.py")
            check("console back after gfx.end()", (pu._CONSOLE[0] is gfx.CON, gfx._FB[0] is fake), (True, True))
            seen = []
            apps._print_error = lambda error: seen.append(pu._CONSOLE[0] is gfx.CON)
            keys_from(b" ")
            check("error after a suspend", apps.run_app(folder + "/lender.py"), False)
            check("error shown once the console is back", seen, [True])
            gfx.end()
            keys_from(b" ")
            apps.run_app(folder + "/plain.py")
            check("from the REPL: no console", (pu._CONSOLE[0], gfx._FB[0]), (None, None))

        with_display(body)
    finally:
        pu._key_byte = REAL_KEY_BYTE
        apps._print_error = saved_print
        os.chdir(cwd)
        rm_tree(folder)


# files


def test_sort_by_makes_each_key_once():
    # MicroPython's sort calls its key at every comparison and pivots on the
    # last item: 300 names already in order took 45,149 key calls
    calls = [0]

    def key(name):
        calls[0] += 1
        return name.lower()

    names = ["Track {:03d}".format(i) for i in range(300)]
    check("in order", pu.sort_by(names, key), names)
    check("one key call each", calls[0], 300)
    check("reversed", pu.sort_by(names[::-1], key), names)
    check("ties keep their order", pu.sort_by(["b", "a", "B", "A"], lambda s: s.lower()), ["a", "A", "b", "B"])
    check("no key: the items", pu.sort_by(["b", "c", "a"]), ["a", "b", "c"])
    check("empty", pu.sort_by([], key), [])


def test_files_browse_from_a_bad_path_ends():
    # parent("nope") is "nope": a relative start that failed to list looped
    import files

    calls = [0]

    def no_list(folder):
        calls[0] += 1
        if calls[0] > 20:
            raise RuntimeError("looped")
        raise OSError(2, "no such folder")

    saved = swap(files, {"entries": no_list, "_wait_key": lambda *args: None, "print": lambda *args, **kw: None})
    try:
        try:
            got = files.browse("nope")
        except RuntimeError as error:
            got = str(error)
        check("climbs to / and ends", (got, calls[0] < 20), (None, True))
    finally:
        unswap(files, saved)


def test_files_paths_and_listing():
    import files

    check("join root", files.join("/", "a.py"), "/a.py")
    check("join dir", files.join("/sd/", "b"), "/sd/b")
    check("parent", files.parent("/sd/apps"), "/sd")
    check("parent of top", files.parent("/sd"), "/")
    check("parent of root", files.parent("/"), "/")
    folder = HERE + "/_tmp_files"
    rm_tree(folder)
    os.mkdir(folder)
    try:
        write_file(folder + "/b.txt", "12345")
        write_file(folder + "/A.txt", "")
        os.mkdir(folder + "/zdir")
        check("dirs first, then by name", files.entries(folder), [("zdir", True, 0), ("A.txt", False, 0), ("b.txt", False, 5)])
        keys_from(b"n")
        check("delete needs y", files.delete(folder + "/b.txt"), False)
        keys_from(b"y")
        check("delete file", files.delete(folder + "/b.txt"), True)
        keys_from(b"y")
        check("delete empty dir", files.delete(folder + "/zdir", True), True)
        check("left", [e[0] for e in files.entries(folder)], ["A.txt"])
    finally:
        pu._key_byte = REAL_KEY_BYTE
        rm_tree(folder)


def _ctrl_c(fn, *args):
    # fn(*args) with Ctrl+C typed: what it returns, or that it let it through.
    keys_from(b"\x03")
    try:
        return fn(*args)
    except KeyboardInterrupt:
        return "KeyboardInterrupt"


def test_files_prompts_and_delete():
    # Ctrl+C at a prompt cancels instead of leaving Files; a folder with
    # something in it is said so before any y/n.
    import files

    folder = HERE + "/_tmp_files"
    rm_tree(folder)
    os.mkdir(folder)
    saved = files.edit
    try:
        write_file(folder + "/a.txt", "x")
        check("Ctrl+C at y/n", _ctrl_c(files.delete, folder + "/a.txt"), False)
        check("still there", files._exists(folder + "/a.txt"), True)
        check("Ctrl+C at a name", _ctrl_c(files._ask_name, "Name, then Enter: "), None)
        files.edit = lambda path: True  # quit the editor without saving
        keys_from(b"new.txt\r")
        check("nothing saved, nothing to highlight", files._new_file(folder), None)
        files.edit = lambda path: write_file(path, "")
        keys_from(b"new.txt\r")
        check("saved: highlighted", files._new_file(folder), "new.txt")
        os.mkdir(folder + "/full")
        write_file(folder + "/full/f.txt", "x")
        keys_from(b"y")
        check("folder not empty", (files.delete(folder + "/full", True), files._exists(folder + "/full")), (False, True))
    finally:
        pu._key_byte = REAL_KEY_BYTE
        files.edit = saved
        rm_tree(folder)


def test_files_text():
    import files

    check("text", files.is_binary(b"def f():\n\treturn 1\n"), False)
    check("utf-8 is text", files.is_binary("città".encode()), False)
    check("nul is binary", files.is_binary(b"ab\x00cd"), True)
    check("control bytes", files.is_binary(bytes(range(1, 9)) * 4), True)
    check("empty", files.is_binary(b""), False)


def test_files_view():
    import files
    import reader

    folder = HERE + "/_tmp_files"
    rm_tree(folder)
    os.mkdir(folder)
    shown = []

    def show(path, title, words):
        if title == "big.txt":
            raise MemoryError
        shown.append((title, words))

    saved = swap(reader, {"show_file": show})
    saved_files = swap(files, {"print": lambda *args, **kw: None})
    try:
        for name in ("t.txt", "README.MD", "a.py", "big.txt"):
            write_file(folder + "/" + name, "text\n")
        check("a text, at words", files.view(folder + "/t.txt"), True)
        files.view(folder + "/README.MD")
        files.view(folder + "/a.py")
        check("code cut at the width", shown, [("t.txt", True), ("README.MD", True), ("a.py", False)])
        with open(folder + "/b.bin", "wb") as f:
            f.write(b"\x00" * 600 + b"text")
        keys_from(b" ")
        check("binary not shown", (files.view(folder + "/b.bin"), len(shown)), (False, 3))
        keys_from(b" ")
        check("out of memory stays in Files", files.view(folder + "/big.txt"), False)
        keys_from(b" ")
        check("gone", files.view(folder + "/none.txt"), False)
    finally:
        pu._key_byte = REAL_KEY_BYTE
        unswap(files, saved_files)
        unswap(reader, saved)
        rm_tree(folder)


def test_files_plays_a_wav():
    import files
    import music

    folder = HERE + "/_tmp_files"
    rm_tree(folder)
    os.mkdir(folder)
    done = []
    said = []
    fails = []

    def play_file(path, name):
        done.append((path.rsplit("/", 1)[-1], name))
        if fails:
            raise fails.pop(0)
        return "end"

    saved_music = swap(music, {"play_file": play_file, "background_stop": lambda: done.append("quiet")})
    saved = swap(files, {"print": lambda *args, **kw: said.append(args[0]), "_wait_key": lambda: said.append("key"), "_screen_header": lambda *a: None})
    try:
        for name in ("a.wav", "B.WAV", "c.mp3"):
            with open(folder + "/" + name, "wb") as f:
                f.write(b"RIFF" + bytes(60))
        check("played", files.view(folder + "/a.wav"), True)
        check("the background makes way first; nothing to say", (done, said), (["quiet", ("a.wav", "a.wav")], []))
        check("in capitals too", (files.view(folder + "/B.WAV"), done[-1]), (True, ("B.WAV", "B.WAV")))
        fails[:] = [ValueError("not PCM"), OSError(5), MemoryError("no room")]
        check("one it can't play stays in Files", [files.view(folder + "/a.wav") for _ in range(3)], [False] * 3)
        check("and says why", [line for line in said if line], ["Can't play: not PCM", "key", "Can't play: " + str(OSError(5)), "key", "Can't play: no room", "key"])
        del said[:]
        check("other sounds are binary files", (files.view(folder + "/c.mp3"), said[-2:]), (False, ["Binary file, 64B.", "key"]))
        del done[:]
        music.play("/sd/x\x1b[2J.wav")
        check("a name from the card is cleaned", done, [("x\x1b[2J.wav", "x[2J.wav")])
    finally:
        unswap(files, saved)
        unswap(music, saved_music)
        rm_tree(folder)


def test_files_flash_root():
    # the toolkit's own files are one row; the card comes first
    import files

    root = [("lib", True, 0), ("sd", True, 0), ("ai_config.json", False, 90), ("menu.mpy", False, 900)]
    picks = []

    def pick(title, labels, hints, footer, pos, marks):
        picks.append((title, labels, hints[-1] if hints else ""))
        key, label = script.pop(0)
        return key, labels.index(label) if label else pos if labels else None

    saved = swap(files, {"entries": lambda folder: root if folder == "/" else [("music", True, 0)], "_pick": pick, "_has_card": lambda: True, "_clear_screen": lambda: None, "view": lambda path: picks.append(path)})
    try:
        script = [("left", None), ("enter", "System files"), ("enter", "menu.mpy"), ("left", None), ("q", None)]
        files.browse()
    finally:
        unswap(files, saved)
    check("the card first", picks[0][0], "/sd")
    check("then the flash, its files in one row", picks[1], ("PicoCalc", ["lib/", "sd/", "System files"], "2 files"))
    check("which opens them", picks[2][:2], ("System files", ["ai_config.json", "menu.mpy"]))
    check("as files of the root", picks[3], "/menu.mpy")
    check("and goes back", picks[5][0], "PicoCalc")


def test_files_system_files_and_names():
    import files

    check("flash root module", files.system_file("/menu.py"), True)
    check("flash root config", files.system_file("/settings.json"), True)
    check("sd file", files.system_file("/sd/a.txt"), False)
    check("sub folder", files.system_file("/lib/x.py"), False)
    check("relative", files.system_file("tests/x.py"), False)
    check("short cleans", files._short("/sd/a\x1b[2Jb"), "/sd/a[2Jb")

run(globals())
