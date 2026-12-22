"""A text to read up and down: a line, a page, the start, the end. It comes as
a list of lines (Lines) or as a text file of any size (File), read a block at
a time from where the page is, so a book costs no more RAM than a note."""

import gc
import os

from pico_utils import DISPLAY_WIDTH, PAGE_LINES
from pico_utils import clean as _clean, drawn as _drawn, footer as _footer
from pico_utils import load_json, save_json
from pico_utils import poll_key as _poll_key, read_key as _read_key, read_line as _read_line
from pico_utils import screen_header as _screen_header, update_header as _update_header
from pico_utils import ticks_ms as _ticks_ms, ticks_diff as _ticks_diff
from pico_utils import BLUE, GREY


MODULE_VERSION = "2026-12-22.1"
PIECE = 2048  # bytes wrapped at once: a page of 22 rows is 1,144 characters
BLOCK = 3 * PIECE  # bytes read from the file at once
PARAGRAPH = 4 * PIECE  # how far back the start of a paragraph is looked for
PLACES_FILE = "/sd/reading.json"  # where each long text was left: path -> byte
PLACES_MAX = 40
LONG = 8192  # bytes: a file on the card from this size on reopens at its place
SAVE_MS = 120000  # the place is saved this often while the pages turn
_QUIT = ("q", "Q", "esc", "eof", "left")
_WORD = [""]  # the last word looked for


# ── sources ─────────────────────────────────────
# A position is whatever the source counts in (lines, bytes), 0 to end.


class Lines:
    """Lines already wrapped to the screen."""

    find = None

    def __init__(self, lines):
        self.lines = lines or ["(empty)"]
        self.end = len(self.lines)

    def page(self, pos, rows):
        """Up to `rows` lines from pos, and the position after each."""
        lines = self.lines[pos : pos + rows]
        return lines, [pos + i + 1 for i in range(len(lines))]

    def back(self, pos, count):
        """The position `count` lines before pos."""
        return max(0, pos - count)

    def line(self, pos):
        return pos

    def keep(self, pos, now=True):
        pass


def _decode(raw):
    # (text, True when a byte is a character): other than UTF-8 (Latin-1...)
    # shows its bytes from 0x80 as "?"
    try:
        text = str(raw, "utf-8")
        return text, len(text) == len(raw)
    except UnicodeError:
        buf = bytearray(raw)
        for i in range(len(buf)):
            if buf[i] > 127:
                buf[i] = 63
        return str(buf, "utf-8"), True


def _whole(data):
    # How many of the bytes end with a whole UTF-8 character: a piece can
    # cut one, and its paragraph would show without its accents
    size = len(data)
    for back in (1, 2, 3):
        if back > size:
            break
        byte = data[size - back]
        if byte & 0xC0 == 0x80:
            continue
        if byte >= 0xC0 and (2 if byte < 0xE0 else 3 if byte < 0xF0 else 4) > back:
            return size - back
        break
    return size


def _cut(text, start, width, words):
    # Where the line that begins at `start` ends: after a space when it can
    end = start + width
    part = text[start:end]
    # a tab is drawn as four characters, … and € as three
    wide = 3 * part.count("\t") + 2 * (part.count("…") + part.count("€"))
    if wide:
        end = max(start + 1, end - wide)
    if end >= len(text):
        return len(text)
    if words:
        if text[end] == " ":
            return end + 1
        space = text.rfind(" ", start, end)
        if space > start and text[start:space].strip():
            return space + 1
    return end


def split(data, width=DISPLAY_WIDTH, words=True, most=10000):
    """The screen lines of some UTF-8 bytes, about `most` at most: [(line,
    bytes up to its end)]."""
    out = []
    size = len(data)
    i = 0
    while i < size and len(out) < most:
        j = data.find(b"\n", i)
        stop = size if j < 0 else j
        raw = data[i:stop]
        if raw.endswith(b"\r"):
            raw = raw[:-1]
        text, single = _decode(raw)
        start = 0
        at = i
        while True:
            end = _cut(text, start, width, words)
            part = text[start:end]
            line = part.rstrip(" ") if words else part  # a space past a full row scrolled the page
            if end >= len(text):
                out.append((line, min(size, stop + 1)))
                break
            at += len(part) if single else len(part.encode())
            out.append((line, at))
            if len(out) > most:
                return out
            start = end
        i = stop + 1
    return out


class File:
    """A text file, wrapped at words (or cut at the width: code)."""

    def __init__(self, path, words=True):
        self.path = path
        self.words = words
        self.end = os.stat(path)[6]
        self.file = open(path, "rb")
        self.at = 0
        self.held = b""
        self.saved = _ticks_ms()

    def close(self):
        self.file.close()

    def _block(self, start, size):
        # The file's bytes from `start`, `size` at most, read when not held
        size = min(size, self.end - start)
        off = start - self.at
        if off < 0 or off + size > len(self.held):
            # going back: from a piece before, the next lines up are in it
            self.at = max(0, start - PIECE) if off < 0 else start
            off = start - self.at
            self.held = b""
            self.file.seek(self.at)
            self.held = self.file.read(max(BLOCK, off + size))
        return self.held[off : off + size]

    def page(self, pos, rows):
        lines = []
        after = []
        while len(lines) < rows and pos < self.end:
            data = self._block(pos, PIECE)
            if not data:  # the file got shorter
                break
            more = pos + len(data) < self.end
            if more:
                data = data[: _whole(data) or len(data)]
            got = split(data, DISPLAY_WIDTH, self.words, rows - len(lines) + 1)
            if more and len(got) > 1 and got[-1][1] == len(data) and data[-1] != 10:
                got.pop()  # the last line goes on in the next piece
            for line, used in got:
                lines.append(_clean(line.replace("\t", "    ")))
                after.append(pos + used)
                if len(lines) == rows:
                    break
            pos = after[-1]
        return lines, after

    def back(self, pos, count):
        span = PIECE
        while count > 0 and pos > 0:
            start = max(0, pos - span)
            data = self._block(start, pos - start)
            if not data:
                return start
            if start:
                # from the start of a paragraph, so that the lines are the
                # ones seen going down; of a word in a paragraph without end
                skip = data.find(b"\n", 0, len(data) - 1) + 1
                if not skip:
                    if span < PARAGRAPH:
                        span *= 2
                        continue
                    skip = data.find(b" ", 0, len(data) - 1) + 1
                while skip < len(data) - 1 and data[skip] & 0xC0 == 0x80:
                    skip += 1
                data = data[skip:]
                start += skip
            got = split(data, DISPLAY_WIDTH, self.words)
            if len(got) > count:
                return start + got[-count - 1][1]
            count -= len(got)
            pos = start
            span = PIECE
        return pos

    def line(self, pos):
        """The start of the line that holds pos."""
        start = self.back(pos, 1)  # it, or the one before
        for after in self.page(start, 3)[1]:
            if after <= pos:
                start = after
        return start

    def find(self, word, pos):
        """The line with `word` (capitals or not) from pos on, None if there
        is none or q stopped it."""
        word = word.encode().lower()
        while pos < self.end:
            if _poll_key() in _QUIT:
                return None
            data = self._block(pos, 2 * PIECE)
            at = data.lower().find(word)
            if at >= 0:
                return self.line(pos + at)
            if len(data) <= len(word):
                return None
            pos += len(data) - len(word) + 1
        return None

    def keep(self, pos, now=True):
        """Write down the place in a long text on the card (now=False: if
        the last time was a while ago)."""
        if self.end < LONG or not self.path.startswith("/sd/"):
            return
        if not now and _ticks_diff(_ticks_ms(), self.saved) < SAVE_MS:
            return
        self.saved = _ticks_ms()
        places = load_json(PLACES_FILE)
        if not isinstance(places, dict):
            places = {}
        if places.get(self.path) == pos or (pos == 0 and self.path not in places):
            return
        for name in list(places):
            if len(places) < PLACES_MAX or self.path in places:
                break
            del places[name]
        places[self.path] = pos
        save_json(PLACES_FILE, places)

    def place(self):
        """Where it was left, 0 if it never was."""
        if self.end < LONG or not self.path.startswith("/sd/"):
            return 0
        places = load_json(PLACES_FILE)
        pos = places.get(self.path) if isinstance(places, dict) else None
        if type(pos) is not int or not 0 < pos < self.end:
            return 0
        return self.line(pos)  # a line's start, also if the file changed


# ── the view ────────────────────────────────────


def _percent(source, pos):
    return "{}%".format(min(100, pos * 100 // source.end) if source.end else 100)


class _Page:
    # The rows on the screen: all of them, or one line more at the bottom

    def __init__(self, title, keys):
        self.title = title
        self.keys = keys
        self.note = None
        self.gfx = _drawn()
        self.rows = PAGE_LINES
        self.lines = None

    def _frame(self, note):
        _screen_header(self.title, True, note)
        _footer(*self.keys)
        if self.gfx is not None:
            con = self.gfx.CON
            self.rows = con.bottom - con.top + 1
        self.note = note

    def open(self, note):
        if self.gfx is not None:
            self._frame(note)

    def _row(self, row, line):
        print("\x1b[{};1H\x1b[0m\x1b[K{}".format(row, line), end="")

    def show(self, source, pos, lines, note):
        gfx = self.gfx
        if gfx is None:
            _screen_header(self.title, True, note)
            for line in lines:
                print(line)
            _footer(*self.keys)
            return
        top = gfx.CON.top
        old = self.lines
        if old is not None and len(old) == len(lines) == self.rows and old[1:] == lines[:-1]:
            print("\x1b[{};1H\n".format(top + self.rows - 1), end="")  # up one row
            self._row(top + self.rows - 1, lines[-1])
        else:
            for i in range(self.rows):
                self._row(top + i, lines[i] if i < len(lines) else "")
        self.lines = lines
        if note != self.note:
            self.note = note
            _update_header(self.title, True, note)
        self._mark(source, pos, lines)

    def _mark(self, source, pos, lines):
        # where the page is, at the right edge
        gfx = self.gfx
        y = gfx.LIST_Y
        high = self.rows * gfx.CHAR_H - 4
        if pos == 0 and len(lines) < self.rows:
            return
        size = max(12, high * self.rows // max(self.rows, source.end // DISPLAY_WIDTH + 1))
        if type(source) is Lines:
            size = max(12, high * self.rows // source.end) if source.end > self.rows else high
        gfx.fill_rect(gfx.WIDTH - 2, y, 2, high, BLUE)
        gfx.fill_rect(gfx.WIDTH - 2, y + (high - size) * pos // max(1, source.end), 2, size, GREY)


def show(title, source, keys=(), pos=0):
    """Read `source` (Lines, File) from pos on. keys: (key, label) pairs that
    leave the view. Returns (the key that left it, the position)."""
    stops = tuple(key for key, _ in keys)
    hints = (("↑↓", "line"), ("Space", "page"), ("b", "back"))
    if source.find is not None:
        hints += (("/", "find"),)
    hints += tuple(keys) + (("q", "close"),)
    page = _Page(title, (hints,))
    page.open("")
    rows = page.rows
    pos = max(0, min(pos, source.end))
    said = None  # shown once where the percent is
    lines = after = None
    while True:
        if lines is None:
            lines, after = source.page(pos, rows)
        if len(lines) < rows and pos > 0:
            # past the last full page: it, instead
            last = source.back(source.end, rows)
            if pos > last:
                pos = last
                lines, after = source.page(pos, rows)
        end = after[-1] if after else source.end
        page.show(source, pos, lines, said or _percent(source, end))
        said = None
        source.keep(pos, False)
        while True:
            try:
                key = _read_key()
            except KeyboardInterrupt:
                key = "esc"
            new = None
            if key in stops:
                source.keep(pos)
                return key, pos
            if key in _QUIT:
                source.keep(pos)
                return "q", pos
            if key in ("down", "j"):
                new = after[0] if end < source.end else None
            elif key in (" ", "enter", "pgdn", "right"):
                new = end if end < source.end else None
            elif key in ("up", "k"):
                new = source.back(pos, 1)
            elif key in ("pgup", "b", "backspace"):
                new = source.back(pos, rows)
            elif key == "home":
                new = 0
            elif key == "end":
                new = source.back(source.end, rows)
            elif key and len(key) == 1 and "0" <= key <= "9":
                new = source.line(source.end * int(key) // 10)  # tenths
            elif key == "/" and source.find is not None:
                new = _find(source, after[0] if after else pos, page)
                page.lines = None  # the prompt is over the last one
                if new is None:
                    said = "not found"
                    new = pos
                    break
            if new is not None and new != pos:
                break
        if len(lines) == rows and new == after[0] and end < source.end:
            # a line down or up: the rest of the page is known
            line, at = source.page(end, 1)
            lines, after = lines[1:] + line, after[1:] + at
        elif len(lines) == rows and key in ("up", "k"):
            line, at = source.page(new, 1)
            lines, after = line + lines[:-1], at + after[:-1]
        else:
            lines = None
        pos = new


def _find(source, pos, page):
    # A word, from the line after the top one; None when there is none
    if page.gfx is not None:
        print("\x1b[{};1H\x1b[0m\x1b[K".format(page.gfx.CON.bottom), end="")
    try:
        word = _read_line("Find{}: ".format(" (" + _WORD[0] + ")" if _WORD[0] else ""), None, 30)
    except KeyboardInterrupt:
        word = None
    if word is None:
        return None
    word = word.strip() or _WORD[0]
    if not word:
        return None
    _WORD[0] = word
    return source.find(word, pos)


def show_lines(title, lines, keys=(), pos=0):
    """Read a list of wrapped lines: show() over Lines."""
    return show(title, Lines(lines), keys, pos)


def show_file(path, title, words=True, keys=()):
    """Read a text file of any size; a long one on the card opens where it
    was left. Returns the key that left it. OSError when it can't be read."""
    gc.collect()
    source = File(path, words)
    try:
        return show(title, source, keys, source.place())[0]
    finally:
        source.close()


# ── standard ────────────────────────────────────


def ver():
    print("reader:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Reader --")
    print("show_file(path, title)  A text file")
    print("show_lines(title, lines)")
    print("↑↓ a line, Space/b a page, 0-9 tenths,")
    print("Home/End, / find, q close. A long text on")
    print("the card reopens where it was left.")


def h():
    return help()
