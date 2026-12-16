"""Files: browse flash (/) and the SD card (/sd), view text, edit with the
firmware's editor (pye), run .py files, make files and folders, delete.
It never asks the SD card for free space: the first statvfs() on a big card
scans the whole FAT (over a minute on 32 GB)."""

import gc
import os

from pico_utils import DISPLAY_WIDTH, PAGE_LINES
from pico_utils import clear_screen as _clear_screen, ensure_screen as _ensure_screen
from pico_utils import format_bytes as _format_bytes, footer as _footer
from pico_utils import confirm as _confirm, drawn as _drawn
from pico_utils import paint as _paint, pick as _pick, read_key as _read_key
from pico_utils import read_line as _read_line, screen_header as _screen_header
from pico_utils import wait_key as _wait_key
from pico_utils import console_resume as _console_resume, console_suspend as _console_suspend
from pico_utils import clean as _clean, sort_by as _sort_by
from pico_utils import BCYAN, BGREEN, BMAGENTA, BRED, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-16.1"
VIEW_MAX = 32768  # bytes the viewer reads from one file
EDIT_MAX = 32768  # the editor holds the whole file in RAM, several times over
_DIR = 0x4000
_QUIT = ("q", "Q", "esc", "eof")
_KEYS = (
    (("Enter", "open"), ("←", "up"), ("e", "edit"), ("r", "run"), ("d", "delete")),
    (("n", "new file"), ("m", "new folder"), ("editor", "^S save, Esc quit")),
)
# Control bytes the terminal would act on instead of drawing (SO and SI too):
# every one but tab, line feed and carriage return, which text_lines lays out.
_CONTROL = tuple(chr(code) for code in range(32) if code not in (9, 10, 13)) + ("\x7f",)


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


def _utf8_end(data):
    # Length without a multi-byte character cut off by a capped read.
    end = len(data)
    for back in (1, 2, 3):
        if back > end:
            break
        byte = data[end - back]
        if byte & 0xC0 == 0x80:  # continuation byte: look for the lead
            continue
        if byte >= 0xC0 and (2 if byte < 0xE0 else 3 if byte < 0xF0 else 4) > back:
            return end - back
        break
    return end


def decode(data):
    """Bytes to text; a cut multi-byte character at the end is dropped,
    other invalid UTF-8 shows as '?'."""
    end = _utf8_end(data)
    try:
        return str(data if end == len(data) else data[:end], "utf-8")
    except UnicodeError:
        pass
    # Not UTF-8 (Latin-1...): bytes from 0x80 as "?", one pass, one decode.
    # A join over the bytes built a list as long as the file: ~460 KB of
    # heap for 32 KB of text.
    buf = bytearray(data)
    for i in range(len(buf)):
        if buf[i] > 127:
            buf[i] = 63
    return str(buf, "utf-8")


def text_lines(text, width=DISPLAY_WIDTH):
    """Screen lines: hard-wrapped at `width`, indentation and blank lines
    kept, tabs as 4 spaces, terminal control bytes as '?'."""
    for ch in _CONTROL:
        if ch in text:
            text = text.replace(ch, "?")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    if text.endswith("\n"):
        text = text[:-1]
    out = []
    for line in text.split("\n"):
        if len(line) <= width:
            out.append(line)
            continue
        # cut by index: line = line[width:] copied the rest at every cut (a
        # 32 KB line, ~10 MB of short-lived strings and many collections)
        for i in range(0, len(line), width):
            out.append(line[i : i + width])
    return out


def _short(path, limit=30):
    # shown on screen: a name on the card can hold control characters
    path = _clean(path)
    return path if len(path) <= limit else ".." + path[-(limit - 2) :]


def system_file(path):
    """True for a file directly in the flash root: the toolkit's modules, its
    settings and keys, and the files the PicoCalc starts with."""
    return path[:1] == "/" and path.count("/") == 1 and len(path) > 1 and path != "/sd"


# ── actions ─────────────────────────────────────


def pager(title, lines):
    """Page through `lines`: Space/Enter/arrows move a page, q closes."""
    rows = max(3, PAGE_LINES)
    top = 0
    total = len(lines)
    while True:
        place = "{}-{}/{}".format(top + 1 if total else 0, min(top + rows, total), total)
        _screen_header(title, True, place)
        for line in lines[top : top + rows]:
            print(line)
        _footer((("Space ↓", "page"), ("↑", "back"), ("q", "close")))
        try:
            key = _read_key()
        except KeyboardInterrupt:
            key = "esc"
        if key in _QUIT or key == "left":
            return
        if key in (" ", "enter", "down", "right", "pgdn") and top + rows < total:
            top += rows
        elif key in ("up", "pgup", "b") and top > 0:
            top = max(0, top - rows)


def view(path):
    """Show a text file (its first VIEW_MAX bytes)."""
    try:
        size = os.stat(path)[6]
        with open(path, "rb") as f:
            binary = is_binary(f.read(512))  # all it looks at
            if not binary:
                f.seek(0)
                gc.collect()
                lines = text_lines(decode(f.read(VIEW_MAX)))
    except OSError as error:
        print("Can't read {}: {}".format(_short(path, 40), error))
        _wait_key()
        return False
    except MemoryError:
        gc.collect()
        print("Out of memory: can't show {}.".format(_short(path)))
        _wait_key()
        return False
    if binary:
        _screen_header(_short(path))
        print("")
        print("Binary file, {}.".format(_format_bytes(size)))
        _wait_key()
        return False
    if size > VIEW_MAX:
        lines.append(_paint("[first {} of {}]".format(_format_bytes(VIEW_MAX), _format_bytes(size)), GREY))
    pager(_short(path), lines)
    return True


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


def browse(path="/"):
    """File browser from `path`; q goes back."""
    folder = path if path.startswith("/") else join(os.getcwd(), path)
    want = None  # name to highlight after a change of folder or a new item
    pos = 0
    while True:
        try:
            items = entries(folder)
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
        labels = [_clean(name) + "/" if is_dir else _clean(name) for name, is_dir, size in items]
        hints = ["folder" if is_dir else _format_bytes(size) for name, is_dir, size in items]
        marks = None
        if _drawn() is not None:
            import icons

            marks = [_mark(icons, name, is_dir) for name, is_dir, size in items]
        key, index = _pick(_short(folder), labels, hints, _KEYS, pos, marks)
        pos = index or 0
        if key in _QUIT:
            _clear_screen()
            return None
        if key in ("left", "backspace"):
            if folder != "/":
                want = folder.rstrip("/").rsplit("/", 1)[-1]
                folder = parent(folder)
            continue
        if key == "n":
            want = _new_file(folder)
            continue
        if key == "m":
            want = _new_folder(folder)
            continue
        if index is None:
            continue
        name, is_dir, size = items[index]
        target = join(folder, name)
        if key in ("enter", "right"):
            if is_dir:
                folder, pos = target, 0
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
    print("browse(path='/')  b()  Browser: Enter opens,")
    print("                       <- goes up, e/r/d/n/m")
    print("view(path)        v()  Show a text file")
    print("edit(path)        e()  Firmware editor:")
    print("                       Ctrl+S save, Esc quit")
    print("No SD free space here: statvfs on a big card")
    print("takes a minute.")


def h():
    return help()


b = browse
v = view
e = edit
