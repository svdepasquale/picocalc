"""Files: the SD card (/sd) first, then the flash (/) with the toolkit's own
files behind one row; read texts and books (reader.py), play a .wav
(music.py), edit with the firmware's editor (pye), run .py files, make files
and folders, delete, and exchange files with a computer (transfer.py).
It never asks the SD card for free space: the first statvfs() on a big card
scans the whole FAT (over a minute on 32 GB)."""

import gc
import os

from pico_utils import clear_screen as _clear_screen, ensure_screen as _ensure_screen
from pico_utils import format_bytes as _format_bytes
from pico_utils import confirm as _confirm, drawn as _drawn
from pico_utils import pick as _pick
from pico_utils import read_line as _read_line, screen_header as _screen_header
from pico_utils import wait_key as _wait_key
from pico_utils import console_resume as _console_resume, console_suspend as _console_suspend
from pico_utils import clean as _clean, sort_by as _sort_by
from pico_utils import BCYAN, BGREEN, BMAGENTA, BRED, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-22.1"
EDIT_MAX = 32768  # the editor holds the whole file in RAM, several times over
_DIR = 0x4000
_QUIT = ("q", "Q", "esc", "eof")
_KEYS = (
    (("Enter", "open"), ("←", "up"), ("e", "edit"), ("r", "run"), ("d", "delete")),
    (("n", "new"), ("m", "folder"), ("t", "transfer"), ("editor", "^S, Esc")),
)
_PROSE = ("txt", "md")  # wrapped at words; the rest is cut at the width
_SYSTEM = "System files"  # the row that opens the flash root's own files
SD = "/sd"

# ── paths and listing ───────────────────────────


def join(folder, name):
    return folder.rstrip("/") + "/" + name


def parent(path):
    return path.rstrip("/").rsplit("/", 1)[0] or "/"


def _ilistdir(folder):
    if hasattr(os, "ilistdir"):
        return os.ilistdir(folder)
    out = []  # CPython: same tuples from stat()
    for name in os.listdir(folder):
        st = os.stat(join(folder, name))
        out.append((name, st[0] & 0xF000, 0, st[6]))
    return out


def entries(folder):
    """[(name, is_dir, size)]: folders first (size 0), then files, by name."""
    out = []
    for item in _ilistdir(folder):
        is_dir = (item[1] & _DIR) != 0
        if is_dir:
            size = 0
        elif len(item) > 3:
            size = item[3]
        else:  # ports whose ilistdir has no size field (unix)
            size = os.stat(join(folder, item[0]))[6]
        out.append((item[0], is_dir, size))
    return _sort_by(out, lambda entry: (not entry[1], entry[0].lower()))


# ── text ────────────────────────────────────────


def is_binary(sample):
    """True when bytes don't look like text: a NUL, or over 10% control
    bytes other than tab, newlines and ESC (UTF-8 bytes count as text)."""
    sample = sample[:512]
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    bad = 0
    for byte in sample:
        if byte < 9 or (13 < byte < 32 and byte != 27):
            bad += 1
    return bad * 10 > len(sample)


def _short(path, limit=30):
    # shown on screen: a name on the card can hold control characters
    path = _clean(path)
    return path if len(path) <= limit else ".." + path[-(limit - 2) :]


def system_file(path):
    """True for a file directly in the flash root: the toolkit's modules, its
    settings and keys, and the files the PicoCalc starts with."""
    return path[:1] == "/" and path.count("/") == 1 and len(path) > 1 and path != "/sd"


# ── actions ─────────────────────────────────────


def view(path):
    """Read a text file of any size, or play a .wav."""
    try:
        size = os.stat(path)[6]
        with open(path, "rb") as f:
            binary = is_binary(f.read(512))
        if not binary:
            import reader

            end = path.lower().rsplit(".", 1)[-1]
            reader.show_file(path, _clean(path.rsplit("/", 1)[-1]), end in _PROSE)
            return True
    except OSError as error:
        print("Can't read {}: {}".format(_short(path, 40), error))
        _wait_key()
        return False
    except MemoryError:
        gc.collect()
        print("Out of memory: can't show {}.".format(_short(path)))
        _wait_key()
        return False
    if path.lower().endswith(".wav"):
        return _play(path)
    _screen_header(_short(path))
    print("")
    print("Binary file, {}.".format(_format_bytes(size)))
    _wait_key()
    return False


def _play(path):
    # A track, its screen until the end or q; what plays in the background
    # has the speakers' DMA and stops first.
    try:
        import music

        music.background_stop()
        music.play(path)
        return True
    except (OSError, ValueError, MemoryError) as error:
        _screen_header(_short(path))
        print("")
        print("Can't play: {}".format(error))
    _wait_key()
    return False


def edit(path):
    """Open `path` in the firmware's editor; a new name makes a new file.
    Ctrl+S saves, Esc (or Ctrl+Q) quits."""
    try:
        import picocalc

        editor = picocalc.edit
    except (ImportError, AttributeError):
        print("No editor on this firmware.")
        _wait_key()
        return False
    try:
        size = os.stat(path)[6]
    except OSError:
        size = 0  # new file: the editor saves it
    if size > EDIT_MAX:
        print("Too big to edit here ({}): the editor keeps it all in RAM.".format(_format_bytes(size)))
        _wait_key()
        return False
    gc.collect()
    lent = _console_suspend()  # pye writes to the firmware terminal itself
    try:
        editor(path)
    finally:
        _ensure_screen()
        _clear_screen()
        _console_resume(lent)
    return True


def run(path):
    """Run a .py file the way the Apps list does."""
    import apps

    return apps.run_app(path, _clean(path.rsplit("/", 1)[-1]))


def delete(path, is_dir=False):
    """Remove a file or an empty folder after a y."""
    if is_dir:
        count = 0
        try:
            for _ in _ilistdir(path):  # counted as they come: no list of names
                count += 1
        except OSError:
            pass  # rmdir() says why
        if count:
            print("Folder not empty ({} item{}).".format(count, "" if count == 1 else "s"))
            _wait_key()
            return False
    if not is_dir and system_file(path):
        # the toolkit itself, its settings, the power-on hook: a y is too easy
        print("{} is part of the system.".format(_short(path, 40)))
        try:
            answer = _read_line("Delete it? Type yes then Enter: ")
        except KeyboardInterrupt:
            answer = None
        if answer != "yes":
            return False
    else:
        if not _confirm("Delete this folder?" if is_dir else "Delete this file?", _short(path, 40)):
            return False
    try:
        if is_dir:
            os.rmdir(path)
        else:
            os.remove(path)
    except OSError as error:
        print("Can't delete: {}".format(error))
        _wait_key()
        return False
    return True


def _ask_name(prompt):
    try:
        name = _read_line(prompt)
    except KeyboardInterrupt:  # Ctrl+C cancels, as Esc does
        print()
        return None
    if not name:
        return None
    name = name.strip()
    if not name or "/" in name or name in (".", ".."):
        print("Not a valid name.")
        _wait_key()
        return None
    return name


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _new_file(folder):
    name = _ask_name("New file name, then Enter: ")
    if name is None:
        return None
    path = join(folder, name)
    if _exists(path):
        print("Already there.")
        _wait_key()
        return None
    edit(path)
    return name if _exists(path) else None  # quit unsaved: the highlight stays


def _new_folder(folder):
    name = _ask_name("New folder name, then Enter: ")
    if name is None:
        return None
    try:
        os.mkdir(join(folder, name))
    except OSError as error:
        print("Can't make it: {}".format(error))
        _wait_key()
        return None
    return name


# ── browser ─────────────────────────────────────


def _mark(icons, name, is_dir):
    # (small icon, its colour) of a row
    if is_dir is None:
        return icons.S_CODE, GREY
    if is_dir:
        return icons.S_FOLDER, BYELLOW
    end = name.lower().rsplit(".", 1)[-1]
    if end == "wav":
        return icons.S_NOTE, BRED
    if end in ("py", "mpy"):
        return icons.S_CODE, BGREEN
    if end == "json":
        return icons.S_FILE, BMAGENTA
    return icons.S_FILE, BCYAN if end in ("txt", "md") else WHITE


def _has_card():
    return _exists(SD)


def _items(folder, system):
    # What the list shows of a folder: in the flash root the toolkit's files
    # are one row, opened on their own (system)
    items = entries(folder)
    if folder != "/":
        return items
    if system:
        return [item for item in items if not item[1]]
    count = sum(1 for item in items if not item[1])
    items = [item for item in items if item[1]]
    if count:
        items.append((_SYSTEM, None, count))
    return items


def _transfer():
    import transfer

    transfer.serve()


def _hint(item):
    if item[1] is None:
        return "{} files".format(item[2])
    return "folder" if item[1] else _format_bytes(item[2])


def browse(path=None):
    """File browser from `path` (the SD card, or the flash without one); q
    goes back."""
    if path is None:
        path = SD if _has_card() else "/"
    folder = path if path.startswith("/") else join(os.getcwd(), path)
    system = False  # the flash root's own files are listed
    want = None  # name to highlight after a change of folder or a new item
    pos = 0
    while True:
        try:
            items = _items(folder, system)
        except OSError as error:
            print("Can't list {}: {}".format(_short(folder, 40), error))
            _wait_key()
            up = parent(folder)
            if up == folder:  # "/" itself: a relative start looped here forever
                return None
            folder, want = up, None
            continue
        if want is not None:
            pos = 0
            for i, item in enumerate(items):
                if item[0] == want:
                    pos = i
            want = None
        labels = [_clean(item[0]) + "/" if item[1] else _clean(item[0]) for item in items]
        hints = [_hint(item) for item in items]
        marks = None
        if _drawn() is not None:
            import icons

            marks = [_mark(icons, name, is_dir) for name, is_dir, size in items]
        title = _SYSTEM if system else "PicoCalc" if folder == "/" else _short(folder)
        key, index = _pick(title, labels, hints, _KEYS, pos, marks)
        pos = index or 0
        if key in _QUIT:
            _clear_screen()
            return None
        if key in ("left", "backspace"):
            if system:
                system, want = False, _SYSTEM
            elif folder != "/":
                want = folder.rstrip("/").rsplit("/", 1)[-1]
                folder = parent(folder)
            continue
        if key == "t":
            _transfer()
            continue
        if key in ("n", "m"):
            want = _new_file(folder) if key == "n" else _new_folder(folder)
            if want is not None and folder == "/":
                system = key == "n"  # a new file in the root is among them
            continue
        if index is None:
            continue
        name, is_dir, size = items[index]
        if is_dir is None:
            if key in ("enter", "right"):
                system, pos = True, 0
            continue
        target = join(folder, name)
        if key in ("enter", "right"):
            if is_dir:
                folder, pos, system = target, 0, False
            else:
                view(target)
        elif key == "e" and not is_dir:
            edit(target)
        elif key == "r" and name.lower().endswith(".py"):  # FAT lists 8.3 names in capitals
            run(target)
        elif key == "d":
            if delete(target, is_dir):
                pos = max(0, index - 1)


# ── standard ────────────────────────────────────


def ver():
    print("files:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Files --")
    print("browse(path)      b()  Browser: Enter opens,")
    print("                       <- goes up, e/r/d/n/m/t")
    print("view(path)        v()  Read a text, play a .wav")
    print("edit(path)        e()  Firmware editor:")
    print("                       Ctrl+S save, Esc quit")
    print("No SD free space here: statvfs on a big card")
    print("takes a minute.")


def h():
    return help()


b = browse
v = view
e = edit
