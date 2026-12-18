"""Apps from the SD card: every .py in /sd/apps (or /apps on flash) runs from
a list, as if it were main.py, and can be written and changed right here. A
header in the first lines names it:
    # picocalc-app: Name | what it does
LofiFren's three-field form (Name | Category | what it does) works too."""

import gc
import os
import sys

from pico_utils import clear_screen as _clear_screen, ensure_screen as _ensure_screen
from pico_utils import paint as _paint, pick as _pick, screen_header as _screen_header
from pico_utils import clean as _clean, sort_by as _sort_by, wait_key as _wait_key
from pico_utils import background_work as _background_work, holds_work as _holds_work
from pico_utils import read_line as _read_line
from pico_utils import _CONSOLE, GREY


MODULE_VERSION = "2026-12-18.1"
APP_DIRS = ("/sd/apps", "/apps")
HEADER = "# picocalc-app:"
HEADER_LINES = 5  # the header is looked for in the first lines only
_QUIT = ("q", "Q", "esc", "eof", "left", "backspace")
_KEYS = (("Enter", "run"), ("e", "edit"), ("n", "new"), ("q", "back"))
_TEMPLATE = """# picocalc-app: {0} | what it does
import pico_utils as pu

pu.screen_header("{0}")
print("Hello!")
"""


# ── discovery ───────────────────────────────────


def parse_header(line):
    """'# picocalc-app: Name | Category | about' -> (name, category, about);
    two fields are name and about. None when the line isn't a header."""
    line = line.strip()
    if not line.startswith(HEADER):
        return None
    parts = [part.strip() for part in line[len(HEADER) :].split("|")]
    if not parts[0]:
        return None
    if len(parts) == 1:
        return parts[0], "", ""
    if len(parts) == 2:
        return parts[0], "", parts[1]
    return parts[0], parts[1], parts[-1]


def _read_header(path):
    try:
        with open(path) as f:
            for _ in range(HEADER_LINES):
                line = f.readline()
                if not line:
                    break
                info = parse_header(line)
                if info:
                    return info
    except Exception:  # unreadable, or not UTF-8
        pass
    return None


def discover(dirs=APP_DIRS):
    """[(name, category, about, path)] for the .py files in `dirs`, by name.
    Skips dot files (macOS leaves ._name copies on FAT cards)."""
    found = []
    for folder in dirs:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for fname in names:
            if not fname.lower().endswith(".py") or fname.startswith("."):  # GAME.PY: an 8.3 name
                continue
            path = folder.rstrip("/") + "/" + fname
            info = _read_header(path) or (fname[:-3], "", "")
            # names and descriptions are shown: no control characters
            found.append((_clean(info[0]), _clean(info[1]), _clean(info[2]), path))
    return _sort_by(found, lambda app: app[0].lower())


# ── running ─────────────────────────────────────


def _print_error(error):
    # The traceback names the app's file and carries its message: printed
    # through clean(), like any text from the SD card.
    try:
        import io

        out = io.StringIO()
        sys.print_exception(error, out)
        print(_clean(out.getvalue()), end="")
    except AttributeError:  # CPython
        print(_clean("{}: {}".format(type(error).__name__, error)))


def _compile(path):
    gc.collect()
    with open(path) as f:
        source = f.read()
    try:
        return compile(source, path, "exec")
    except NameError:  # builds without compile(): exec() takes the text
        return source


def _take_screen():
    # The app gave gfx's console up (gfx.end(), or console_suspend() and an
    # error): the rest would be drawn by the firmware terminal. resume() is
    # not enough after end(), which drops the framebuffer too.
    import gfx

    if _CONSOLE[0] is not gfx.CON or gfx._FB[0] is None:
        gfx.begin()
        gfx.app()


def run_app(path, name=None):
    """Run one app file as __main__. q in the app, an error, sys.exit() or
    Ctrl+C come back here; modules it imported are dropped afterwards (not
    one left holding a service or the tick), the working directory and the
    launcher's screen console are put back."""
    folder = path.rsplit("/", 1)[0] or "/"
    added = folder not in sys.path
    if added:
        sys.path.append(folder)  # sibling imports; never shadows the toolkit
    loaded = set(sys.modules)
    cwd = os.getcwd()  # the toolkit and its config files are found through it
    console = _CONSOLE[0] is not None  # run from the launcher
    _clear_screen()
    ended = "end of"
    failure = None
    try:
        exec(_compile(path), {"__name__": "__main__", "__file__": path})
    except (SystemExit, KeyboardInterrupt):
        pass
    except MemoryError:
        ended = "stopped"
    except Exception as error:
        failure = error
        ended = "error in"
    finally:
        work = _background_work()  # a module the app left running stays (the music)
        for module in list(sys.modules):
            if module not in loaded and not _holds_work(sys.modules[module], work):
                del sys.modules[module]
        if added and folder in sys.path:
            sys.path.remove(folder)
        os.chdir(cwd)
        gc.collect()
        _ensure_screen()
        if console:
            _take_screen()
    # Reported only now: taking the screen back clears it.
    if failure is not None:
        print("")
        _print_error(failure)
        failure = None
    elif ended == "stopped":
        print("Out of memory.")
    _wait_key(_paint("-- {} {}: any key --".format(ended, name or path), GREY))
    return ended == "end of"


def file_name(name):
    """The file for an app called `name`: letters, digits and _ only."""
    out = "".join([c if c.isalpha() or c.isdigit() else "_" for c in name.strip().lower() if ord(c) < 128])
    return out[:24] + ".py" if out.replace("_", "") else None


def new(name):
    """Start an app from a few lines in the first folder there is: its path,
    None (and why) when it can't."""
    name = _clean(name).replace('"', "").replace("\\", "").replace("|", "").replace("{", "").replace("}", "").strip()
    fname = file_name(name)
    if fname is None:
        print("It needs a letter or a digit.")
        return None
    for folder in APP_DIRS:
        try:
            if fname in [n.lower() for n in os.listdir(folder)]:  # FAT: Hello.py is hello.py
                print("There is already a", fname)
                return None
        except OSError:
            try:
                os.mkdir(folder)
            except OSError:
                continue  # no card
        path = folder + "/" + fname
        try:
            with open(path, "w") as f:
                f.write(_TEMPLATE.format(name))
        except OSError:
            continue
        return path
    print("No place to write it.")
    return None


def _new_screen():
    _screen_header("New app")
    print("")
    name = _read_line("Its name, then Enter: ", max_len=24)
    if not name:
        return None
    print("")
    path = new(name)
    if path is None:
        _wait_key()
    else:
        _edit(path)
    return path


def _edit(path):
    import files

    files.edit(path)


def launcher():
    """List the apps; Enter (or the row's number) runs one, e edits it, n
    starts a new one, q goes back."""
    pos = 0
    edited = None  # its name, so its row, may have changed
    while True:
        found = discover()
        for i, item in enumerate(found):
            if item[3] == edited:
                pos = i
        edited = None
        if not found:
            _screen_header("Apps")
            print("")
            print("No apps yet: put .py files in /sd/apps.")
            print("Optional first line:")
            print("  # picocalc-app: Name | what it does")
            print("")
            print("Or press n to write one here.")
            if _wait_key(keys=(("n", "new"), ("any key", "back"))) != "n":
                return None
            edited = _new_screen()
            continue
        labels = []
        hints = []
        for name, category, about, path in found:
            labels.append(name + ("  " + about if about else ""))
            hints.append(category or ("SD" if path.startswith("/sd/") else "flash"))
        key, pos = _pick("Apps", labels, hints, _KEYS, min(pos, len(found) - 1))
        if key in ("enter", "right"):
            run_app(found[pos][3], found[pos][0])
        elif key == "e":
            edited = found[pos][3]
            _edit(edited)
        elif key == "n":
            edited = _new_screen()
        elif key in _QUIT:
            _clear_screen()
            return None


def ls():
    """Print the apps found, with their files."""
    found = discover()
    if not found:
        print("No apps in", ", ".join(APP_DIRS))
    for name, category, about, path in found:
        print(name, "-", about or category or "", "(" + _clean(path) + ")")
    return len(found)


# ── standard ────────────────────────────────────


def ver():
    print("apps:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Apps (.py in /sd/apps or /apps) --")
    print("launcher()  l()   Pick one and run it")
    print("run_app(path) r() Run one file as __main__")
    print("new(name)         Start one, returns its path")
    print("ls()              List what was found")
    print("Header: # picocalc-app: Name | about")


def h():
    return help()


l = launcher
r = run_app
