"""Draw straight into the PicoCalc framebuffer. While gfx owns the screen
(begin() to end(), the launcher's session), whatever the apps print is drawn
here too, by the screen console below, instead of the firmware terminal.

Text is 6x12, titles 8x16 (fonts.py), big digits 16x32 and 32x64 (digits.py,
loaded when first drawn), icons 24x24 and 12x12 (icons.py), all through two
native routines (gfx_native.py). The pieces every app shares are here too:
the header, the footer with the keys, cards, bars, switches, lists."""

import sys
from array import array

import fonts as _fonts
import icons as _icons
import pico_utils as _pu
from pico_utils import _terminal as _pu_terminal
from pico_utils import clear_screen as _clear_screen, status_parts as _status_parts
from pico_utils import to_cp437 as _to_cp437
from pico_utils import BCYAN, BGREEN, BLACK, BLUE, BRED, BWHITE, BYELLOW, GREY, WHITE
from pico_utils import CON_COLS, CON_ROW_H, CON_ROWS

MODULE_VERSION = "2026-12-16.2"

WIDTH = 320
HEIGHT = 320
CHAR_W = 6  # the 6x12 font
CHAR_H = 12
COLUMNS = WIDTH // CHAR_W
TITLE_H = 12  # the games' title bar (games.title)
HEADER_H = 24  # the apps' header: over the console's row 3
FOOTER_H = 20  # the keys: under the console's row 24
_ROW_BYTES = WIDTH // 2  # 4 bpp

# Every call costs: ~11 us a Python call, ~15-20 us a builtin, 103 us str()
# of a str (measured 2026-10-06). Hence the display kept from begin() to
# end() and text passed as bytes where it is drawn often (cp() once).
_FB = [None]  # the display: fill_rect(), hline(), vline() in C
_RAW = [None]  # its bytes, for the native routines (None on a test's fake)


# ── font codes ──────────────────────────────────

SPECIAL = 1  # line and block codes, drawn as lines and rectangles
SLOW = 2  # a character that folds to several (…, €): converted in Python

# ─ and the blocks (█ ░ ▒ ▓ ▀ ▄ ▌ ▐): the other box characters are glyphs.
_SPECIALS = b"\xb0\xb1\xb2\xc4\xdb\xdc\xdd\xde\xdf"


def _tables():
    # to_codes()' tables, from pico_utils' CP437 mapping and folds: [0:128]
    # codes for U+0080..U+00FF, [128:384] flags per code, then the code
    # points above U+00FF (uint16, little-endian, sorted) and their codes.
    latin = bytearray(b"?" * 128)
    wide = {}
    for src, dst in zip(_pu._CP437_SRC, _pu._CP437_DST):
        if ord(src) < 0x100:
            latin[ord(src) - 0x80] = ord(dst)
        else:
            wide[ord(src)] = ord(dst)
    for src, dst in _pu._FOLDS.items():
        code = ord(dst) if len(dst) == 1 else 0
        if ord(src) < 0x100:
            latin[ord(src) - 0x80] = code
        else:
            wide[ord(src)] = code
    wide[ord("←")] = 0x1B  # an escape for the terminal, a glyph here
    keys = sorted(wide)
    kinds = bytearray(256)
    for code in _SPECIALS:
        kinds[code] = SPECIAL
    packed = bytearray(latin) + kinds
    for k in keys:
        packed += bytes((k & 0xFF, k >> 8))
    packed += bytes(wide[k] for k in keys)
    return packed, len(keys), kinds


_TABLES, _NKEYS, _KINDS = _tables()


def _scan_py(buf, start, end):
    high = 0
    for i in range(start, end):
        if buf[i] < 0x20:
            return (i << 1) | high
        if buf[i] >= 0x80:
            high = 1
    return (end << 1) | high


def _to_codes_py(src, dst, tables, nkeys):
    codes = _codes_py(_decode(src))
    dst[: len(codes)] = codes
    return len(codes) | (_kinds_of_py(codes, 0, len(codes), tables[128:384]) << 16)


def _kinds_of_py(buf, start, end, kinds):
    flags = 0
    for i in range(start, end):
        flags |= kinds[buf[i]]
    return flags


def _move_up_py(buf, dst, src, nbytes):
    # Front to back in blocks no longer than the shift: they never overlap.
    view = memoryview(buf)
    step = src - dst
    done = 0
    while done < nbytes:
        size = min(step, nbytes - done)
        view[dst + done : dst + done + size] = view[src + done : src + done + size]
        done += size


def _row6_py(fb, codes, font, q):
    at, n = q[0], q[1]
    for i in range(n):
        g = (max(codes[i], 16) - 16) * 12 if codes[i] >= 16 else 192
        for line in range(12):
            r = font[g + line]
            d = at + i * 3 + line * 160
            for k in range(3):
                fb[d + k] = q[2 + (r >> (6 - 2 * k) & 3)]


def _glyphs_py(fb, codes, font, q):
    x, y0, fg, bg, w, h, first, count, size, n = q
    line = (w + 7) >> 3
    for i in range(n):
        c = codes[i] - first
        if not 0 <= c < count:
            c = 32 - first
        if 0 <= c < count and x >= 0 and x + w * size <= 320:
            for j in range(h):
                for b in range(w):
                    lit = font[c * h * line + j * line + (b >> 3)] & (0x80 >> (b & 7))
                    v = fg if lit else bg
                    if v < 0:
                        continue
                    for k in range(size):
                        y = y0 + j * size + k
                        if not 0 <= y < 320:
                            continue
                        for z in range(y * 320 + x + b * size, y * 320 + x + b * size + size):
                            o = fb[z >> 1]
                            fb[z >> 1] = (o & 0xF0) | v if z & 1 else (o & 0x0F) | (v << 4)
        x += w * size


try:
    from gfx_native import glyphs as _glyphs, kinds_of as _kinds_of, move_up as _move_up
    from gfx_native import row6 as _row6, scan as _scan, to_codes as _to_codes

    NATIVE = True
except Exception:  # no native code on this port: SyntaxError, ImportError
    _scan, _to_codes, _kinds_of, _move_up = _scan_py, _to_codes_py, _kinds_of_py, _move_up_py
    _row6, _glyphs = _row6_py, _glyphs_py
    NATIVE = False


def _decode(data):
    try:
        return str(data, "utf-8")
    except Exception:
        return "".join(chr(b) if b < 0x80 else "?" for b in data)


def _codes_py(text):
    # 0x1B is an escape for the terminal (pico_utils folds ← to <), a glyph here
    return bytes(map(ord, _to_cp437(text.replace("←", "\x1b"))))


def cp(text):
    """Text as bytes in the font's codes (CP437). Bytes pass through; codes
    below 16 draw as spaces."""
    kind = type(text)
    if kind is bytes:
        return text
    if kind is not str:
        text = str(text)
    data = text.encode()
    if len(data) == len(text):
        return data
    return _codes_py(text)


# ── target ──────────────────────────────────────


def surface():
    # picocalc.display: a framebuf.FrameBuffer, 4 bpp, colours 0-15 = the
    # terminal palette (SGR 38;5;n draws nibble n). Looked up at each
    # begin(): every run of boot.py builds a new one. None away from the
    # PicoCalc.
    mod = sys.modules.get("picocalc")
    if mod is None:
        return None
    return getattr(mod, "display", None)


def available():
    return surface() is not None


_terminal = _pu_terminal


def _term_write(text):
    term = _terminal()
    if term is not None and hasattr(term, "wr"):
        term.wr(text)


def begin():
    """Take the screen from the terminal. Paint all of it next: drawing works
    from here to end(), and what is printed meanwhile goes to the console."""
    # The firmware cursor blinks from a 250 ms timer interrupt that draws over
    # whatever is at its cell, and hiding it repaints the terminal's own
    # (stale) cell there: hence the full paint. Home: should the terminal ever
    # print again, it starts on row 1, never on row 40 (pico_utils._set_margins).
    fb = surface()
    _FB[0] = fb
    try:
        _RAW[0] = memoryview(fb) if fb is not None else None
    except TypeError:  # a test's fake display
        _RAW[0] = None
    _pu._CONSOLE[0] = CON if fb is not None else None
    CON.reset()
    CON.cursor = False
    _term_write("\x1b[?25l\x1b[H")


def end():
    """Give the screen back to the terminal: cleared, cursor on."""
    _pu._CONSOLE[0] = None
    fb = _FB[0]
    _FB[0] = _RAW[0] = None
    if fb is not None:
        # The terminal clears its 53 columns: 318 of the 320 pixels.
        fb.fill_rect(0, 0, WIDTH, HEIGHT, BLACK)
    _clear_screen()
    _term_write("\x1b[?25h")


def app():
    """A clean screen for an app run from the launcher: what it prints is
    drawn by the console from the top."""
    CON.clear()


def suspend():
    """Hand the screen to the firmware terminal for a program that writes to
    it directly (the pye editor). True if there was a console to resume."""
    if _pu._CONSOLE[0] is None or _FB[0] is None:
        return False
    _pu._CONSOLE[0] = None
    _FB[0].fill_rect(0, 0, WIDTH, HEIGHT, BLACK)
    _clear_screen()
    _term_write("\x1b[?25h")
    return True


def resume():
    if _FB[0] is None:  # end() came in between: begin() takes the screen again
        return
    _term_write("\x1b[?25l\x1b[H")
    _pu._CONSOLE[0] = CON
    CON.clear()


# ── drawing ─────────────────────────────────────


def fill_rect(x, y, w, h, color):
    fb = _FB[0]
    if fb is not None:
        fb.fill_rect(x, y, w, h, color)


def hline(x, y, w, color):
    fb = _FB[0]
    if fb is not None:
        fb.hline(x, y, w, color)


def vline(x, y, h, color):
    fb = _FB[0]
    if fb is not None:
        fb.vline(x, y, h, color)


def clear(color=BLACK):
    fill_rect(0, 0, WIDTH, HEIGHT, color)


# glyphs()' parameters, one array for every call
_Q = array("i", (0,) * 10)


def _draw(font, codes, x, y, fg, bg=-1, size=1):
    # Codes of a font (width, height, first code, data) at x, y.
    raw = _RAW[0]
    if raw is None:
        fb = _FB[0]
        if fb is not None:
            fb.text(codes, x, y, fg)  # a test's fake display records it
        return
    w, h, first, data = font
    q = _Q
    q[0] = x
    q[1] = y
    q[2] = fg
    q[3] = bg
    q[4] = w
    q[5] = h
    q[6] = first
    q[7] = len(data) // (h * ((w + 7) >> 3))
    q[8] = size
    q[9] = len(codes)
    _glyphs(raw, codes, data, q)


def _special(fb, code, x, y, w, fg):
    # Line and block characters as lines and rectangles: they join up across
    # cells, where the 5-column glyphs leave gaps. Blocks are 8 pixels high,
    # so bars on two rows stay apart.
    if code == 0xC4:  # ─
        fb.hline(x, y + 5, w, fg)
    elif code == 0xDF:  # ▀
        fb.fill_rect(x, y, w, 6, fg)
    elif code == 0xDC:  # ▄
        fb.fill_rect(x, y + 6, w, 6, fg)
    elif code in (0xDD, 0xDE):  # ▌ ▐: per cell
        for cx in range(x + (3 if code == 0xDE else 0), x + w, CHAR_W):
            fb.fill_rect(cx, y, 3, CHAR_H, fg)
    else:  # █ ░ ▒ ▓
        fb.fill_rect(x, y + 2, w, 8, fg)


def _draw_codes(fb, codes, x, y, fg, flags, left=False, right=False):
    # Draw CP437 codes with their top left at x, y. flags (to_codes/kinds_of)
    # say whether some are lines or blocks. left/right: a line of ─ that
    # starts or ends the run reaches the screen's edge.
    font = _fonts.SMALL
    if not flags:
        _draw(font, codes, x, y, fg)
        return
    n = len(codes)
    kinds = _KINDS
    start = i = 0
    while i < n:
        code = codes[i]
        if not kinds[code]:
            i += 1
            continue
        if i > start:
            _draw(font, codes[start:i], x + start * CHAR_W, y, fg)
        j = i + 1
        while j < n and codes[j] == code:
            j += 1
        x0 = x + i * CHAR_W
        x1 = x + j * CHAR_W
        if code == 0xC4:
            if left and i == 0:
                x0 = 0
            if right and j == n:
                x1 = WIDTH
        _special(fb, code, x0, y, x1 - x0, fg)
        i = start = j
    if start < n:
        _draw(font, codes[start:] if start else codes, x + start * CHAR_W, y, fg)


def text(s, x, y, fg=WHITE, bg=None):
    """Draw s in 6x12 with its top left at pixel x, y; returns the x after it.
    Only the glyphs' pixels: bg fills the text's cells first."""
    if type(s) is not bytes:
        s = cp(s)
    fb = _FB[0]
    if fb is not None:
        if bg is not None:
            fb.fill_rect(x, y, len(s) * CHAR_W, CHAR_H, bg)
        _draw_codes(fb, s, x, y, fg, _kinds_of(s, 0, len(s), _KINDS))
    return x + len(s) * CHAR_W


def light():
    """True if the colours in use are dark on light (the Paper theme)."""
    try:
        import picocalcdisplay

        lut = picocalcdisplay.getLUTview()
        return bytes(lut)[0] > bytes(lut)[30]  # red and green of 0 and 15
    except Exception:
        return False


def _title_cp(s):
    return cp(s).replace(b"\xfa", b"-")  # a middle dot


def title(s, x, y, fg=BWHITE, size=1):
    """Draw s in 8x16 (`size` times bigger); returns the x after it. Text with
    a sign that font lacks (its codes stop at 0xAF: no degree sign) is drawn
    in 6x12."""
    s = _title_cp(s)
    if size == 1 and s and max(s) > 0xAF:
        text(s, x, y + 2, fg)
        return x + len(s) * CHAR_W
    _draw(_fonts.TITLE, s, x, y, fg, -1, size)
    return x + len(s) * 8 * size


def right(s, x, y, fg=WHITE):
    """6x12 text that ends at pixel x; returns where it starts."""
    s = cp(s)
    x -= len(s) * CHAR_W
    text(s, x, y, fg)
    return x


def center(s, y, fg=WHITE, x=0, w=WIDTH):
    s = cp(s)
    text(s, x + max(0, (w - len(s) * CHAR_W) // 2), y, fg)


def digits(s, x, y, fg=BWHITE, big=False, bg=BLACK, size=1):
    """Draw a number in 16x32, or 32x64 with big (digits and ':' only). Each
    cell is painted whole, bg included: a clock's digits change in place."""
    import digits as _digits

    w, h, chars, data = _digits.BIG if big else _digits.MID
    codes = bytes([chars.find(ch) + 1 for ch in str(s)])  # 0: a space
    _draw((w, h, 1, data), codes, x, y, fg, bg, size)
    for i in range(len(codes)):
        if not codes[i] and bg >= 0:
            fill_rect(x + i * w * size, y, w * size, h * size, bg)
    return x + len(codes) * w * size


def icon(n, x, y, fg=WHITE, size=1):
    """A 24x24 icon of icons.py."""
    _draw(_icons.ICONS, bytes((n,)), x, y, fg, -1, size)


def small_icon(n, x, y, fg=WHITE):
    """A 12x12 icon of icons.py (S_WIFI...)."""
    _draw(_icons.SMALL, bytes((n,)), x, y, fg)


# ── widgets ─────────────────────────────────────


def card(x, y, w, h, color=BLUE):
    """A filled rectangle with its corners rounded by two pixels."""
    fb = _FB[0]
    if fb is not None:
        fb.fill_rect(x + 2, y, w - 4, h, color)
        fb.fill_rect(x, y + 2, w, h - 4, color)
        fb.fill_rect(x + 1, y + 1, w - 2, h - 2, color)


def frame(x, y, w, h, color, inside=BLACK):
    """A card with a 1-pixel border."""
    card(x, y, w, h, color)
    card(x + 1, y + 1, w - 2, h - 2, inside)


def meter(x, y, w, fraction, color=BCYAN, h=6, back=GREY):
    """A level bar: fraction (0-1) of w filled. Over a fuller one, clear its
    place first: the empty part is only a line."""
    fraction = 0 if fraction < 0 else 1 if fraction > 1 else fraction
    full = int(w * fraction + 0.5)
    fb = _FB[0]
    if fb is not None:
        fb.fill_rect(x, y, full, h, color)
        fb.fill_rect(x + full, y + h // 2 - 1, w - full, 2, back)


def switch(x, y, on, back=BLACK):
    """An on/off switch, 24x12."""
    card(x, y, 24, 12, BGREEN if on else GREY)
    card(x + (13 if on else 1), y + 1, 10, 10, back)


def key_cap(key, x, y, back=BLUE):
    """A key drawn as a cap, 14 pixels high; returns the x after it."""
    key = cp(key)
    w = len(key) * CHAR_W + 7
    card(x, y, w, 14, GREY)
    card(x + 1, y + 1, w - 2, 11, back)
    text(key, x + 4, y, BYELLOW)
    return x + w


def keys_width(pairs):
    return sum((len(k) + len(v)) * CHAR_W + 20 for k, v in pairs) - 9


def key_bar(pairs, x, y, fg=WHITE, back=BLACK):
    """"key label  key label", the keys as caps 14 pixels high."""
    for key, label in pairs:
        x = key_cap(key, x, y, back) + 4
        x = text(label, x, y, fg) + 9
    return x


def _battery(x, y, level, charging):
    # 20x10, filled to the level
    color = BGREEN if charging or level > 40 else BYELLOW if level > 15 else BRED
    frame(x, y, 18, 10, WHITE, BLUE)
    fill_rect(x + 18, y + 3, 2, 4, WHITE)
    fill_rect(x + 2, y + 2, max(1, 14 * level // 100), 6, color)


def status(x=WIDTH - 8, y=6, clock=True):
    """Time, Wi-Fi and battery in one line that ends at x; returns where it
    starts."""
    now, wifi, battery, extra = _status_parts()
    if battery is not None:
        level, charging = battery
        x = right("{}%".format(level), x, y, WHITE)
        _battery(x - 24, y + 1, level, charging)
        x -= 24
        if charging:
            x -= 11
            small_icon(_icons.S_BOLT, x, y, BYELLOW)
        x -= 8
    if wifi:
        small_icon(_icons.S_WIFI, x - 12, y, WHITE)
        x -= 20
    if clock and now:
        x = right(now, x, y, BWHITE) - 8
    if extra:
        small_icon(_icons.S_NOTE, x - 12, y, BCYAN)
        x -= 18
    return x


def header(name, info=True, note=""):
    """The apps' header: name left (note: a counter after it, softer),
    time/Wi-Fi/battery right."""
    fill_rect(0, 0, WIDTH, HEADER_H, BLUE)
    fill_rect(0, 0, 3, HEADER_H, BCYAN)
    room = (status() if info else WIDTH) - 18
    name = cp(name)
    if len(name) * 8 <= room:
        x = title(name, 10, 4) + 10
        if note and x + len(note) * CHAR_W <= room + 10:
            text(note, x, 7, GREY)
        return
    cols = room // CHAR_W
    if len(name) > cols:
        name = name[: max(0, cols - 2)] + b".."
    text(name, 10, 6, BWHITE)


def footer(rows):
    """The keys at the bottom: one row of (key, label) pairs, or more. Returns
    the y where it starts."""
    rows = [tuple((cp(k), cp(v)) for k, v in row) for row in rows]
    y = HEIGHT - FOOTER_H - 17 * (len(rows) - 1)
    fill_rect(0, y, WIDTH, HEIGHT - y, BLACK)
    hline(0, y, WIDTH, BLUE)
    at = y + 4
    for row in rows:
        key_bar(row, 6, at, GREY)
        at += 17
    return y


# ── lists ───────────────────────────────────────

LIST_Y = HEADER_H + 5
LIST_ROW = 18
LIST_ROWS = 15  # (320 - header - footer) / row


def list_row(y, label, hint="", number="", selected=False, mark=None, wide=WIDTH):
    """One row of a list: number, icon (mark: a 12x12 icon and its colour),
    label, then the hint right-aligned: text, or a value drawn as a slider
    ("bar", 0-1, text) or a switch ("switch", on, text)."""
    fill_rect(0, y, wide - 2, LIST_ROW, BLACK)  # the last two are scroll_mark()'s
    if selected:
        card(4, y, wide - 8, LIST_ROW, BCYAN)
    fg = BLACK if selected else WHITE
    soft = BLACK if selected else GREY
    y += 3
    if number:
        text(number, 10, y, soft)
    x = 24
    if mark is not None:
        small_icon(mark[0], x, y, BLACK if selected else mark[1])
        x += 18
    end = wide - 12
    if type(hint) is tuple:
        kind, value, words = hint
        if kind == "switch":
            switch(end - 24, y, value, BCYAN if selected else BLACK)
            end -= 32
        elif kind == "swatch":
            end = min(right(words, end, y, soft), end - 7 * CHAR_W) - 8
            card(end - 64, y - 1, 64, 13, BLACK)
            for i in range(6):
                fill_rect(end - 60 + i * 10, y + 2, 7, 7, 9 + i)
            end -= 72
        else:  # the sliders of a list start at one x, up to 7 characters
            end = min(right(words, end, y, soft), end - 7 * CHAR_W) - 8
            meter(end - 80, y + 3, 80, value, BLACK if selected else BCYAN, 6, soft)
            end -= 88
    elif hint:
        end = right(hint, end, y, soft) - 8
    label = cp(label)
    cols = max(0, (end - x) // CHAR_W)
    if len(label) > cols:
        label = label[: max(0, cols - 2)] + b".."
    text(label, x, y, fg)


def scroll_mark(top, rows, count, wide=WIDTH):
    """The list's position at the screen's right edge, when it scrolls."""
    if count > rows:
        h = rows * LIST_ROW
        size = max(10, h * rows // count)
        fill_rect(wide - 2, LIST_Y, 2, h, BLUE)
        fill_rect(wide - 2, LIST_Y + (h - size) * top // (count - rows), 2, size, GREY)


def message(lines, color=WHITE, n=None, tint=BCYAN):
    """A note in the middle of an app's screen: an icon over lines of text."""
    y = 110 - 7 * len(lines)
    if n is not None:
        icon(n, WIDTH // 2 - 24, y - 20, tint, 2)
        y += 44
    for line in lines:
        center(line, y, color)
        y += 15
    return y


def box(lines, keys=(), color=BCYAN, n=None):
    """A framed box in the middle of the screen: (text, colour) lines, then a
    row of (key, label) hints. Returns its (x, y, w, h)."""
    rows = [(cp(t), c) for t, c in lines]
    pairs = tuple((cp(k), cp(v)) for k, v in keys)
    width = max([len(t) * CHAR_W for t, _ in rows] + [keys_width(pairs) if pairs else 0])
    w = min(WIDTH - 8, width + 36)
    h = len(rows) * 16 + (24 if pairs else 0) + 24 + (30 if n is not None else 0)
    x = (WIDTH - w) // 2
    y = (HEIGHT - h) // 2
    card(x - 3, y - 3, w + 6, h + 6, BLACK)
    frame(x, y, w, h, color, BLUE)
    ty = y + 13
    if n is not None:
        icon(n, WIDTH // 2 - 12, ty - 2, color)
        ty += 30
    for words, c in rows:
        center(words, ty, c)
        ty += 16
    if pairs:
        key_bar(pairs, (WIDTH - keys_width(pairs)) // 2, ty + 6, WHITE, BLUE)
    return x, y, w, h


# ── console ─────────────────────────────────────
# pico_utils' screen writer hands everything printed to Console.write()
# while gfx owns the screen: apps, prompts, input() echo, tracebacks. It
# understands the VT100 the toolkit and MicroPython's readline send: SGR
# colours (0, 1, 7, 22, 27, 30-37, 39, 40-47, 49, 90-97, 100-107, 38;5;n,
# 48;5;n), cursor position and moves (H f A B C D G d, ESC 7/8, s u), erase
# in line and display (K J), ?25 l/h for its own cursor; CR, LF (as CR LF),
# BS, TAB. Other sequences are dropped. 26 rows of 12 pixels, 52 columns, wrap
# at the edge. Row 1 never scrolls; under an app's header (rows 1 and 2) and
# over the keys nothing does: rows 3-24.

_X0 = 4  # left of column 1: even, as row6() wants
_Y0 = 4  # over row 1: text does not touch the header


_FONT6 = _fonts.SMALL[3]
_WIDE = _pu.DISPLAY_WIDTH  # the apps' line width: a run reaching it spans the screen


class Console:
    # The hot path counts calls: on this device each costs 10-20 us, more
    # than drawing the text (gfx timings), so row geometry is kept, not
    # recomputed, and ASCII skips the conversion.

    def __init__(self):
        self.out = bytearray(128)
        self.q = array("i", (0,) * 6)  # row6()'s parameters
        self.ink = -1  # the colours its pairs of pixels are made for
        self.reset()

    def reset(self):
        self.top = 2  # the rows that scroll
        self.bottom = CON_ROWS
        self._goto(1)
        self.col = 1  # CON_COLS + 1: a wrap is due before the next character
        self.fg = WHITE
        self.bg = BLACK
        self.bold = False
        self.rev = False
        self.saved = (1, 1)
        self.carry = b""
        self.cursor = True  # shown while input waits (?25l hides it)
        self.keys = None  # the footer's rows
        self.beam = None  # (x, y, colour under it) while the cursor is drawn

    def clear(self):
        fb = _FB[0]
        if fb is not None:
            fb.fill_rect(0, 0, WIDTH, HEIGHT, BLACK)
        self.reset()

    def ready(self):
        return _FB[0] is not None

    def header(self, name, info=True, note=""):
        """An app's clean screen: its header, the cursor on row 3, the last
        rows kept for the keys."""
        if _FB[0] is None:
            return False
        self.clear()
        header(name, info, note)
        self.top = 3
        self.bottom = CON_ROWS
        self._goto(3)
        return True

    def headline(self, lines, fg):
        """Lines in 8x16 at the cursor, which goes on under them. False if
        that font lacks one of their signs: they are for printing then."""
        if _FB[0] is None or any(max(_title_cp(line) or b" ") > 0xAF for line in lines):
            return False
        if self.beam is not None:
            self._beam_off(_FB[0])
        rows = (len(lines) * 16 + CON_ROW_H - 1) // CON_ROW_H
        while self.row + rows > self.bottom:
            self._scroll(_FB[0])
            self._goto(self.row - 1)
        fill_rect(0, self.y, WIDTH, rows * CON_ROW_H, BLACK)
        for i, line in enumerate(lines):
            title(line, _X0, self.y + i * 16, fg)
        self._goto(self.row + rows)
        self.col = 1
        return True

    def footer(self, rows):
        """The keys at the bottom: what is printed stays above them."""
        if _FB[0] is None:
            return False
        if self.beam is not None:
            self._beam_off(_FB[0])
        self.bottom = (footer(rows) - _Y0) // CON_ROW_H
        self.keys = rows
        return True

    def _goto(self, row):
        self.row = row
        self.y = _Y0 + (row - 1) * CON_ROW_H

    def _pairs(self, fg, bg):
        # row6()'s bytes of two pixels for these colours
        q = self.q
        q[2] = bg * 17
        q[3] = bg << 4 | fg
        q[4] = fg << 4 | bg
        q[5] = fg * 17
        self.ink = fg << 4 | bg

    # ── the hook ──

    def draw(self, buf):
        # pico_utils' screen writer calls this; True once drawn. Small on
        # purpose (a frame over 11 words costs ~240 us): print's line end, a
        # lone "\r\n", is handled here, the rest by write(). A Ctrl+C landing
        # in here is kept for the next key read (raised out of the writer,
        # it would make dupterm detach the screen); other errors fall back
        # to the terminal.
        try:
            if len(buf) == 2 and buf[0] == 13 and buf[1] == 10 and not self.carry and self.beam is None:
                if _FB[0] is not None:
                    self._newline(_FB[0])
            else:
                self.write(buf)
        except KeyboardInterrupt:
            _pu._INTERRUPTED[0] = True
        except Exception:
            return False
        return True

    def write(self, buf):
        # One function for the common cases: a call with this many locals
        # takes ~240 us here (MicroPython puts the frame on the heap), a
        # small one ~20. ASCII that fits the row and the colour codes paint()
        # sends are handled inline; the rest goes to the helpers below.
        fb = _FB[0]
        if fb is None:
            return
        kind = type(buf)
        data = buf if kind is bytes else buf.encode() if kind is str else bytes(buf)
        if self.carry:
            data = self.carry + data
            self.carry = b""
        if self.beam is not None:
            self._beam_off(fb)
        n = len(data)
        i = 0
        while i < n:
            res = _scan(data, i, n)
            j = res >> 1
            if j > i:
                col = self.col
                m = j - i
                if res & 1 or col + m > CON_COLS + 1 or self.bold:
                    if res & 1 and j == n and data[n - 1] >= 0x80:
                        cut = _utf8_cut(data, i, n)
                        if cut < n:
                            self.carry = data[cut:]
                            if cut > i:
                                self._text(fb, data[i:cut], 1)
                            return
                    self._text(fb, data if m == n else data[i:j], res & 1)
                else:
                    x = col * CHAR_W - CHAR_W + _X0
                    if self.rev:
                        fg = self.bg
                        bg = self.fg
                    else:
                        fg = self.fg
                        bg = self.bg
                    raw = _RAW[0]
                    if raw is None:
                        self._put(fb, data if m == n else data[i:j], 0)
                    else:
                        if self.ink != fg << 4 | bg:
                            self._pairs(fg, bg)
                        q = self.q
                        q[0] = self.y * _ROW_BYTES + (x >> 1)
                        q[1] = m
                        _row6(raw, data if m == n else data[i:j], _FONT6, q)
                        if col == 1:
                            fb.fill_rect(0, self.y, _X0, CON_ROW_H, bg)
                        if bg != BLACK and col + m > _WIDE:
                            x += m * CHAR_W
                            fb.fill_rect(x, self.y, WIDTH - x, CON_ROW_H, bg)
                    self.col = col + m
                i = j
                continue
            code = data[i]
            if code == 0x1B:
                if data.startswith(b"\x1b[0m", i):
                    self.fg = WHITE
                    self.bg = BLACK
                    self.bold = self.rev = False
                    i += 4
                    continue
                if data.startswith(b"8;5;", i + 3) and data[i + 1] == 0x5B and data[i + 2] in (0x33, 0x34):
                    end = data.find(b"m", i + 7, i + 10)  # ESC [ 38;5;N m / 48;5;N m
                    if end > 0 and data[i + 7 : end].isdigit():
                        color = int(data[i + 7 : end]) & 15
                        if data[i + 2] == 0x33:
                            self.fg = color
                        else:
                            self.bg = color
                        i = end + 1
                        continue
                k = self._escape(fb, data, i, n)
                if k < 0:
                    self.carry = data[i:]
                    return
                i = k
                continue
            if code == 0x0A:
                self._newline(fb)
            elif code == 0x0D:
                self.col = 1
            elif code == 0x08:
                self._back(1)
            elif code == 0x09:
                self.col = min(CON_COLS, (min(self.col, CON_COLS) - 1) // 8 * 8 + 9)
            i += 1

    def blocks(self, rows, row, col, fg):
        # Text rows whose █ cells join into solid shapes: each run of █ fills
        # its rows' full height (the clock's digits); the rest is cleared.
        fb = _FB[0]
        if fb is None:
            return
        if self.beam is not None:
            self._beam_off(fb)
        x0 = _X0 + (col - 1) * CHAR_W
        for line in rows:
            self._goto(min(row, CON_ROWS))
            fb.fill_rect(0, self.y, WIDTH, CON_ROW_H, BLACK)
            i = line.find("\u2588")
            while i >= 0:
                j = i
                while j < len(line) and line[j] == "\u2588":
                    j += 1
                fb.fill_rect(x0 + i * CHAR_W, self.y, (j - i) * CHAR_W, CON_ROW_H, fg)
                i = line.find("\u2588", j)
            row += 1
        self.col = 1

    def waiting(self):
        # Someone waits for typed text (input(), read_line): show the cursor,
        # two lines at the foot of the cell.
        fb = _FB[0]
        if fb is None or not self.cursor or self.beam is not None:
            return
        x = _X0 + (min(self.col, CON_COLS) - 1) * CHAR_W
        y = self.y + CON_ROW_H - 2
        self.beam = (x, y, fb.pixel(x, y), fb.pixel(x, y + 1))
        fb.fill_rect(x, y, CHAR_W - 1, 2, BWHITE)

    def _beam_off(self, fb):
        x, y, top, bottom = self.beam
        fb.hline(x, y, CHAR_W - 1, top)
        fb.hline(x, y + 1, CHAR_W - 1, bottom)
        self.beam = None

    def _back(self, n):
        # n columns left; past column 1 on to the end of the row above (not
        # into the title row), as a typed line that wrapped is erased. From
        # the wrap position (after the last column) the first step is the
        # last column.
        col = self.col - n
        while col < 1 and self.row > self.top:
            col += CON_COLS
            self._goto(self.row - 1)
        self.col = max(1, col)

    # ── text ──

    def _text(self, fb, run, high):
        # A run without control bytes; high: it has non-ASCII bytes.
        flags = 0
        codes = run
        if high:
            if len(run) > len(self.out):
                self.out = bytearray(len(run) + 32)
            res = _to_codes(run, self.out, _TABLES, _NKEYS)
            flags = res >> 16
            if flags & SLOW:
                codes = _codes_py(_decode(run))
                flags = _kinds_of(codes, 0, len(codes), _KINDS)
            else:
                codes = bytes(memoryview(self.out)[: res & 0xFFFF])
        n = len(codes)
        if self.col > CON_COLS:
            self._newline(fb)
        if self.col + n <= CON_COLS + 1:  # fits on this row
            self._put(fb, codes, flags)
            self.col += n
            return
        pos = 0
        while pos < n:
            if self.col > CON_COLS:
                self._newline(fb)
            k = min(CON_COLS - self.col + 1, n - pos)
            part = codes[pos : pos + k]
            self._put(fb, part, flags and _kinds_of(part, 0, k, _KINDS))
            self.col += k
            pos += k

    def _put(self, fb, codes, flags):
        # A run on the current row from the current column. From column 1 it
        # also paints the left edge; a coloured run out to the apps' width
        # paints to the right edge (title and highlight bars span the
        # screen). A black one stops at its last cell.
        col = self.col
        n = len(codes)
        x = col * CHAR_W - CHAR_W + _X0
        if self.rev:
            fg = self.bg
            bg = self.fg
        else:
            fg = self.fg
            bg = self.bg
        x0 = 0 if col == 1 else x
        reaches = col + n > _WIDE
        x1 = WIDTH if bg != BLACK and reaches else x + n * CHAR_W
        fb.fill_rect(x0, self.y, x1 - x0, CON_ROW_H, bg)
        _draw_codes(fb, codes, x, self.y, fg, flags, col == 1, reaches)
        if self.bold:
            _draw_codes(fb, codes, x + 1, self.y, fg, flags)

    def _newline(self, fb):
        self.col = 1
        if self.row == self.bottom or self.row == CON_ROWS:
            self._scroll(fb)
        else:
            self._goto(self.row + 1)

    def _scroll(self, fb):
        # The rows between the header and the keys up one. Bytes, not pixels:
        # framebuf.scroll() took 55 ms, this ~4 ms.
        step = CON_ROW_H * _ROW_BYTES
        top = (self.top - 1) * step + _Y0 * _ROW_BYTES
        rows = self.row - self.top
        if rows > 0:
            _move_up(fb, top, top + step, rows * step)
        fb.fill_rect(0, self.y, WIDTH, CON_ROW_H, BLACK)

    # ── escapes ──

    def _escape(self, fb, data, i, n):
        # Index after the sequence at data[i] (ESC); -1 if it is unfinished.
        if i + 1 >= n:
            return -1
        kind = data[i + 1]
        if kind == 0x5B:  # CSI
            k = i + 2
            while k < n:
                c = data[k]
                if 0x40 <= c <= 0x7E:
                    self._csi(fb, data[i + 2 : k], c)
                    return k + 1
                if k - i > 32:
                    return k  # garbage: drop it
                k += 1
            return -1
        if kind in (0x28, 0x29):  # charset: ESC ( x
            return i + 3 if i + 2 < n else -1
        if kind == 0x37:  # ESC 7
            self.saved = (self.row, self.col)
        elif kind == 0x38:  # ESC 8
            self._goto(self.saved[0])
            self.col = self.saved[1]
        return i + 2

    def _csi(self, fb, params, final):
        if final == 0x6D:  # m
            self._sgr(params)
            return
        if params[:1] == b"?":
            if params == b"?25" and final in (0x68, 0x6C):
                self.cursor = final == 0x68  # h shows, l hides
            return
        nums = params.split(b";") if params else ()
        first = _num(nums, 0, 0)
        if final in (0x48, 0x66):  # H f
            self._goto(min(max(first, 1), CON_ROWS))
            self.col = min(max(_num(nums, 1, 1), 1), CON_COLS)
        elif final == 0x4B:  # K
            self._erase_line(fb, first)
        elif final == 0x4A:  # J
            self._erase_screen(fb, first)
        elif final == 0x41:  # A
            self._goto(max(1, self.row - max(first, 1)))
        elif final == 0x42:  # B
            self._goto(min(CON_ROWS, self.row + max(first, 1)))
        elif final == 0x43:  # C
            self.col = min(CON_COLS, min(self.col, CON_COLS) + max(first, 1))
        elif final == 0x44:  # D
            self._back(max(first, 1))
        elif final == 0x47:  # G
            self.col = min(max(first, 1), CON_COLS)
        elif final == 0x64:  # d
            self._goto(min(max(first, 1), CON_ROWS))
        elif final == 0x73:  # s
            self.saved = (self.row, self.col)
        elif final == 0x75:  # u
            self._goto(self.saved[0])
            self.col = self.saved[1]

    def _sgr(self, params):
        nums = params.split(b";") if params else (b"",)
        k = 0
        while k < len(nums):
            value = _num(nums, k, 0)
            if value == 0:
                self.fg, self.bg, self.bold, self.rev = WHITE, BLACK, False, False
            elif value == 1:
                self.bold = True
            elif value == 22:
                self.bold = False
            elif value == 7:
                self.rev = True
            elif value == 27:
                self.rev = False
            elif 30 <= value <= 37:
                self.fg = value - 30
            elif value == 39:
                self.fg = WHITE
            elif 40 <= value <= 47:
                self.bg = value - 40
            elif value == 49:
                self.bg = BLACK
            elif 90 <= value <= 97:
                self.fg = value - 82
            elif 100 <= value <= 107:
                self.bg = value - 92
            elif value in (38, 48) and _num(nums, k + 1, 0) == 5:
                color = _num(nums, k + 2, 0) & 15
                if value == 38:
                    self.fg = color
                else:
                    self.bg = color
                k += 2
            k += 1

    def _erase_line(self, fb, mode):
        x = _X0 + (min(self.col, CON_COLS) - 1) * CHAR_W
        bg = self.fg if self.rev else self.bg
        if mode == 0:
            x0, x1 = (0 if self.col == 1 else x), WIDTH
        elif mode == 1:
            x0, x1 = 0, x + CHAR_W
        else:
            x0, x1 = 0, WIDTH
        fb.fill_rect(x0, self.y, x1 - x0, CON_ROW_H, bg)

    def _erase_screen(self, fb, mode):
        bg = self.fg if self.rev else self.bg
        if mode == 0 and self.row == self.col == 1:
            mode = 2
        if mode == 0:
            self._erase_line(fb, 0)
            y = self.y + CON_ROW_H
            fb.fill_rect(0, y, WIDTH, HEIGHT - y, bg)
        elif mode == 1:
            fb.fill_rect(0, 0, WIDTH, self.y, bg)
            self._erase_line(fb, 1)
        else:
            fb.fill_rect(0, 0, WIDTH, HEIGHT, bg)
            self.top = 2  # no header and no keys left to keep
            self.bottom = CON_ROWS
            self.keys = None


def _num(nums, index, default):
    if index < len(nums) and nums[index]:
        try:
            return int(nums[index])
        except ValueError:
            pass
    return default


def _utf8_cut(data, start, end):
    # Where an unfinished UTF-8 sequence at the end of data[start:end] begins
    # (it waits for the next write), else end.
    k = end - 1
    while k >= start and k >= end - 3:
        b = data[k]
        if b < 0x80:
            return end
        if b >= 0xC0:
            need = 2 if b < 0xE0 else 3 if b < 0xF0 else 4
            return k if end - k < need else end
        k -= 1
    return end


CON = Console()


def ver():
    print("gfx:", MODULE_VERSION, "(native)" if NATIVE else "(python)")
    return MODULE_VERSION


def help():
    print("-- gfx: drawing on the PicoCalc screen --")
    print("begin() / end()   take the screen / give it back")
    print("app()             clear it for an app (prints are drawn)")
    print("suspend()/resume() lend it to the firmware terminal (pye)")
    print("text(s,x,y,fg,bg) 6x12   title(s,x,y,fg) 8x16")
    print("digits(s,x,y,fg,big)     icon(n,x,y,fg,size)")
    print("header, footer, card, frame, meter, switch, box")
    print("fill_rect, hline, vline, clear, center, right")


def h():
    return help()
