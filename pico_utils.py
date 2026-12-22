import gc
import os
import sys
import time

try:
    import ujson as json
except ImportError:
    import json

try:  # here, not in sort_by(): an import in a function costs ~7 ms a call on the device
    from random import getrandbits as _getrandbits
except ImportError:
    _getrandbits = None


HTTP_TIMEOUT = 15
USER_AGENT = "PicoCalc"
CLOCK_CONFIG_FILE = "clock_config.json"
MIN_SYNCED_YEAR = 2024
MODULE_VERSION = "2026-12-22.1"

_QUIT_KEYS = ("q", "Q", "esc", "eof")
_ESC_WAIT_MS = 30


# ── screen ──────────────────────────────────────


def _terminal():
    # The PicoCalc firmware's screen terminal, looked up at each use: every
    # run of boot.py (soft reset) builds a new one.
    mod = sys.modules.get("picocalc")
    if mod is None:
        return None
    return getattr(mod, "terminal", None)


# gfx's screen console, which draws what apps print while the launcher runs:
# rows of 12 pixels, 52 columns.
CON_COLS = 52
CON_ROW_H = 12
CON_ROWS = 320 // CON_ROW_H  # 26

DISPLAY_WIDTH = 32
PAGE_LINES = 8
SCREEN_ROWS = 14
_TERM_ROWS = 14
_TERM_COLS = 33
try:
    _rows, _cols = _terminal().get_screen_size()
    _TERM_ROWS = _rows  # the firmware terminal's 40, for its scroll margins
    _TERM_COLS = _cols
    # Apps lay out for the console's rows, the fewer: the same screens fit the
    # terminal when they run from the REPL.
    SCREEN_ROWS = min(_rows, CON_ROWS)
    # one column short of the edge: the terminal wraps on the last column
    DISPLAY_WIDTH = _cols - 1
    # room for a header and the pager prompt
    PAGE_LINES = SCREEN_ROWS - 6
except Exception:
    pass

_CONSOLE = [None]  # gfx's console while gfx owns the screen (gfx.begin/end)

# Unicode characters the CP437 font has, and the codes of their glyphs
# (0x10-0x1F glyphs too: the terminal draws them, except 0x1B = ESC).
_CP437_SRC = (
    "►◄↕‼\xb6\xa7▬↨↑↓→∟"
    "↔▲▼\xc7\xfc\xe9\xe2\xe4\xe0\xe5\xe7\xea"
    "\xeb\xe8\xef\xee\xec\xc4\xc5\xc9\xe6\xc6\xf4\xf6"
    "\xf2\xfb\xf9\xff\xd6\xdc\xa2\xa3\xa5₧ƒ\xe1"
    "\xed\xf3\xfa\xf1\xd1\xaa\xba\xbf⌐\xac\xbd\xbc"
    "\xa1\xab\xbb░▒▓│┤╡╢╖╕"
    "╣║╗╝╜╛┐└┴┬├─"
    "┼╞╟╚╔╩╦╠═╬╧╨"
    "╤╥╙╘╒╓╫╪┘┌█▄"
    "▌▐▀α\xdfΓπΣσ\xb5τΦ"
    "ΘΩδ∞φε∩≡\xb1≥≤⌠"
    "⌡\xf7≈\xb0∙\xb7√ⁿ\xb2■"
)
_CP437_DST = (
    "\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1c"
    "\x1d\x1e\x1f\x80\x81\x82\x83\x84\x85\x86\x87\x88"
    "\x89\x8a\x8b\x8c\x8d\x8e\x8f\x90\x91\x92\x93\x94"
    "\x95\x96\x97\x98\x99\x9a\x9b\x9c\x9d\x9e\x9f\xa0"
    "\xa1\xa2\xa3\xa4\xa5\xa6\xa7\xa8\xa9\xaa\xab\xac"
    "\xad\xae\xaf\xb0\xb1\xb2\xb3\xb4\xb5\xb6\xb7\xb8"
    "\xb9\xba\xbb\xbc\xbd\xbe\xbf\xc0\xc1\xc2\xc3\xc4"
    "\xc5\xc6\xc7\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf\xd0"
    "\xd1\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xdb\xdc"
    "\xdd\xde\xdf\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7\xe8"
    "\xe9\xea\xeb\xec\xed\xee\xef\xf0\xf1\xf2\xf3\xf4"
    "\xf5\xf6\xf7\xf8\xf9\xfa\xfb\xfc\xfd\xfe"
)
# What CP437 lacks, folded to ASCII.
_FOLDS = {
    "\xc0": "A",
    "\xc1": "A",
    "\xc8": "E",
    "\xcc": "I",
    "\xcd": "I",
    "\xd2": "O",
    "\xd3": "O",
    "\xd9": "U",
    "\xda": "U",
    "‘": "'",
    "’": "'",
    "‚": ",",
    "“": '"',
    "”": '"',
    "„": '"',
    "–": "-",
    "—": "-",
    "−": "-",
    "…": "...",
    "•": "*",
    "←": "<",  # CP437 has it at 0x1B, which is ESC
    "\xa0": " ",
    "€": "EUR",
}


def to_cp437(text):
    # Map text to the codes the PicoCalc font draws (CP437); the rest -> ASCII.
    # One replace() per distinct character: a loop over every character cost
    # ~75 us each on the device, nearly what the terminal takes to draw it
    # (~0.1 ms, measured 2026-10-06).
    if len(text) == len(text.encode()):
        return text
    table = {}
    for ch in set(text):
        if ord(ch) >= 128:
            idx = _CP437_SRC.find(ch)
            table[ch] = _CP437_DST[idx] if idx >= 0 else _FOLDS.get(ch, "?")
    for code in table.values():
        if code in table:  # an output is also an input: map one by one
            return "".join(table.get(ch, ch) for ch in text)
    for ch, code in table.items():
        text = text.replace(ch, code)
    return text


try:
    import io

    _IOBase = io.IOBase
except (ImportError, AttributeError):
    _IOBase = object


_INTERRUPTED = [False]  # a Ctrl+C caught in the screen writer, raised at the next key read


def _screen_text(buf):
    if isinstance(buf, str):
        return buf
    try:
        return str(buf, "utf-8")
    except Exception:
        return "".join(chr(b) if b < 128 else "?" for b in buf)


# C0 control characters but tab and newline, and DEL: what clean() drops.
_CONTROLS = "".join(chr(code) for code in range(32) if code not in (9, 10)) + "\x7f"


def clean(text):
    """Text from outside (feeds, AI answers, network and file names) without
    control characters. An ESC in it would drive the screen terminal: a
    cursor sent to row 40, or the scroll margins reset, then a line feed,
    writes past the framebuffer into the SD driver's buffer (see
    _set_margins). CR and CR LF become LF."""
    text = str(text)
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    for ch in _CONTROLS:
        if ch in text:
            text = text.replace(ch, "")
    return text


def _safe_csi(text):
    # The terminal path's guard, for whatever reached print() unclean. It keeps
    # the CSI sequences the toolkit and the REPL's line editor write, and only
    # inside the screen: scroll margins (CSI r) are dropped (_set_margins sets
    # them, straight to the terminal), so is every other escape (ESC c resets
    # the margins to all 40 rows), a lone or cut one too; cursor rows are kept
    # to 1-39 and columns to 1-53: vtterminal.c takes a row or column of 0 as
    # -1 and draws outside the framebuffer (found with ASan on its source),
    # and a line feed on row 40 overflows it (see _set_margins). A sequence
    # with more than 7 separators is dropped too (vtterminal.c keeps 10
    # parameters, vals[10]; the toolkit's longest CSI is 38;5;n).
    if "\x1b" not in text:
        return text
    out = []
    i = 0
    n = len(text)
    while True:
        esc = text.find("\x1b", i)
        if esc < 0:
            out.append(text[i:])
            break
        out.append(text[i:esc])
        if esc + 1 >= n:
            break
        if text[esc + 1] != "[":
            i = esc + 2  # ESC c, ESC 7, ESC D...: gone with their letter
            continue
        end = esc + 2
        while end < n and text[end] in "0123456789;?":
            end += 1
        if end >= n:
            break
        final = text[end]
        if not "@" <= final <= "~":
            i = end  # not a final byte (an ESC that starts another): drop it all
            continue
        params = text[esc + 2 : end]
        i = end + 1
        if final == "r" or params.count(";") > 7:
            continue  # margins; or past vtterminal.c's 10 parameter slots
        if final in "HfdG" and params:
            out.append(_clamped(params, final))
        else:
            out.append(text[esc : end + 1])
    return "".join(out)


def _clamped(params, final):
    # CSI row;col H/f, CSI row d, CSI col G with every value inside the screen
    if "?" in params:
        return ""
    parts = params.split(";")
    if final in "Hf":
        limits = (_TERM_ROWS - 1, _TERM_COLS)
    elif final == "G":
        limits = (_TERM_COLS,)
    else:
        limits = (_TERM_ROWS - 1,)
    fixed = []
    for k, top in enumerate(limits):
        raw = parts[k] if k < len(parts) else ""
        try:
            value = int(raw) if raw else 1
        except ValueError:
            value = 1
        fixed.append(str(max(1, min(top, value))))
    return "\x1b[" + ";".join(fixed) + final


class _ScreenTerm(_IOBase):
    # The firmware's vt.write() returns characters, not bytes: on non-ASCII
    # output MicroPython re-sends the tail of the UTF-8 sequence, decode()
    # raises and dupterm detaches screen and keyboard until reset. This
    # stream reports bytes, never raises (a Ctrl+C from USB included, which
    # lands wherever Python is: it is kept for the next key read), and maps
    # to CP437. While gfx owns the screen its console draws instead.
    _cp437_screen = True

    def __init__(self, term):
        self._term = term

    def write(self, buf):
        con = _CONSOLE[0]
        if con is not None and con.draw(buf):
            return len(buf)
        try:
            self._term.wr(to_cp437(_safe_csi(_screen_text(buf))))
        except KeyboardInterrupt:
            _INTERRUPTED[0] = True
        except Exception:
            pass
        return len(buf)

    def readinto(self, buf):
        # The keyboard MCU answers EIO while the PicoCalc is off (Pico on USB
        # power only), and a firmware bug can raise on Ctrl+U: raising here
        # would make dupterm detach the screen. A kept Ctrl+C goes back as
        # the byte, which dupterm turns into the KeyboardInterrupt.
        try:
            if _INTERRUPTED[0]:
                _INTERRUPTED[0] = False
                buf[0] = 3
                return 1
            con = _CONSOLE[0]
            guard = _GUARD[0]
            locked = guard is not None and guard.shown
            if con is not None and con.beam is None and not locked:
                _show_cursor()  # input() reads: the console's cursor
            n = self._term.readinto(buf)
            if n:
                # typing at the REPL or into input() is activity too
                _IDLE[0] = ticks_ms()
                if _OFF[0] is not None:
                    # the key that wakes the screen does nothing else, as in
                    # key waits: it and the rest of its sequence go
                    screen_on()
                    self._drain(buf)
                    return None
                if locked:  # the PIN's: nothing of it reaches input()
                    byte = buf[0]
                    if byte == 0x1B:
                        self._drain(buf)
                    _guard_key(guard, byte)
                    return None
                if con is not None and buf[0] == POWER_KEY:
                    screen_off()
                    return None
                if _DIM[0] is not None:
                    screen_on()
            elif con is not None:
                _input_idle()  # input() under the launcher waits here
            return n
        except KeyboardInterrupt:
            buf[0] = 3
            return 1
        except Exception:
            return None

    def _drain(self, buf):
        # Straight from the terminal: _drain() polls stdin, and the
        # HostTakeover it can raise would make dupterm detach the screen.
        quiet = ticks_ms()
        while ticks_diff(ticks_ms(), quiet) < _ESC_WAIT_MS:
            if self._term.readinto(buf):
                quiet = ticks_ms()
            else:
                sleep_ms(5)

    def ioctl(self, req, arg):
        # No poll support: without this method each select on stdin raised
        # (and allocated) inside dupterm, which then ignored it.
        return 0


def _set_margins(term, keep_cursor=False):
    # Firmware bug: scroll() moves the cursor one row past the bottom margin
    # while it redraws the screen, and the cursor-blink interrupt can draw it
    # there, past the end of the framebuffer: it zeroed bytes of the SD
    # driver's buffer (the next heap block) and SD reads failed. A scroll
    # region one row short keeps that row on screen. Never move the cursor
    # to the last row: a line feed from there is the same overflow.
    seq = "\x1b[1;{}r".format(_TERM_ROWS - 1)  # DECSTBM homes the cursor
    try:
        term.wr("\x1b7" + seq + "\x1b8" if keep_cursor else seq)
    except Exception:
        pass


def _install_screen():
    term = _terminal()
    if term is None or not hasattr(os, "dupterm") or not hasattr(term, "wr"):
        return False
    prev = os.dupterm(_ScreenTerm(term))
    if prev is term or prev is None:
        # None: dupterm already detached the driver's terminal (a raw-paste
        # handshake from mpremote/Thonny writes bytes it can't decode)
        _set_margins(term, True)
        return True
    if getattr(prev, "_cp437_screen", False):
        if prev._term is term:
            os.dupterm(prev)  # already wrapped
        _set_margins(term, True)
        return True  # else: the old wrapper held a terminal boot.py replaced
    os.dupterm(prev)  # not the PicoCalc terminal: leave it alone
    return False


def _show_cursor():
    # gfx's console draws a cursor only while something waits for text.
    con = _CONSOLE[0]
    if con is not None:
        try:
            con.waiting()
        except Exception:
            pass


def block_rows(rows, row, col, fg):
    """Rows of text with █ blocks at screen row `row`, column `col`: the clock's
    big digits. gfx's console draws the blocks solid (its rows have gaps
    between glyphs); the terminal prints them."""
    con = _CONSOLE[0]
    if con is not None:
        try:
            con.blocks(rows, row, col, fg)
            return
        except Exception:
            pass
    for i, line in enumerate(rows):
        print("\x1b[{};1H\x1b[K{}{}".format(row + i, " " * (col - 1), paint(line, fg)), end="")


def console_suspend():
    """Lend the screen to the firmware terminal, for a program that writes to
    it directly (the pye editor). Returns what console_resume() takes."""
    con = _CONSOLE[0]
    if con is None:
        return None
    import gfx

    return gfx.suspend()


def console_resume(token):
    if token:
        import gfx

        gfx.resume()


def ensure_screen():
    """Put the CP437 writer back if the screen terminal was detached or
    rebuilt since import (host tools, boot.py runs)."""
    global SCREEN_FIX
    SCREEN_FIX = _install_screen()
    return SCREEN_FIX


SCREEN_FIX = _install_screen()


def _fix_screenshot():
    # Ctrl+U saves the screen to /sd/screen_<ms>.bmp in the firmware, but its
    # code reads display.buffer (never set) and memoryview.cast (MicroPython
    # has none), so the key raised instead. Give it both.
    try:
        import array
        import picocalc
        import picocalcdisplay

        display = picocalc.display
        if not hasattr(display, "buffer"):
            display.buffer = memoryview(display)
        type(display).getLUT = lambda self: array.array("H", bytes(picocalcdisplay.getLUTview()))
    except Exception:
        pass


_fix_screenshot()


def drawn():
    """gfx while it has the screen (the launcher's session), else None: an app
    draws its own screen then, and prints at the REPL."""
    con = _CONSOLE[0]
    if con is None or not con.ready():
        return None
    import gfx

    return gfx


# ── look ────────────────────────────────────────
# 16-colour palette of the PicoCalc terminal (vt100 LUT) through SGR 38;5;n.
BLACK, RED, GREEN, YELLOW, BLUE, MAGENTA, CYAN, WHITE = 0, 1, 2, 3, 4, 5, 6, 7
GREY, BRED, BGREEN, BYELLOW, BBLUE, BMAGENTA, BCYAN, BWHITE = 8, 9, 10, 11, 12, 13, 14, 15
RESET = "\x1b[0m"


def paint(text, fg=None, bg=None):
    # Coloured text that always resets: a crash never leaves colour behind.
    codes = ""
    if fg is not None:
        codes += "\x1b[38;5;{}m".format(fg)
    if bg is not None:
        codes += "\x1b[48;5;{}m".format(bg)
    return codes + str(text) + RESET


def bar(fraction, width=10, fg=GREEN):
    try:
        full = int(fraction * width + 0.5)
    except Exception:
        full = 0
    full = max(0, min(width, full))
    return paint("█" * full, fg) + paint("░" * (width - full), GREY)


def key_bar(pairs):
    # One hint line, keys highlighted: key_bar((("n", "next"), ("q", "quit")))
    print("  ".join(paint(key, BYELLOW) + " " + label for key, label in pairs))


def footer(*rows):
    """The keys of a screen, a row of key_bar() pairs or more: at the bottom
    of the screen while gfx draws it, else under what is printed."""
    con = _CONSOLE[0]
    if con is not None and con.footer(rows):
        return
    print(paint("\u2500" * DISPLAY_WIDTH, GREY))
    for row in rows:
        key_bar(row)


STATUS_TTL_MS = 20000
_STATUS = [None, 0, False, None]  # read at, UTC offset, Wi-Fi up, battery


_STATUS_VER = [0]
_EXTRA = [""]  # a mark the title bar shows first (the music playing: ►)


def set_status_extra(text):
    """Show `text` first in the title bar's status ("" for nothing)."""
    _EXTRA[0] = text or ""
    refresh_status()


def refresh_status():
    # Next title bar re-reads Wi-Fi/battery/offset (after a connect, a zone change).
    _STATUS[0] = None
    _STATUS_VER[0] += 1


def status_version():
    """Changes each time refresh_status() is called: a screen that shows the
    status redraws when it differs from the value it drew with."""
    return _STATUS_VER[0]


def status_parts():
    """(time, Wi-Fi up, battery, mark) for a title bar: the time "" until the
    clock is set, the battery (percent, charging) or None. Offset, Wi-Fi and
    battery (16 ms + I2C) are re-read every STATUS_TTL_MS only: viewers draw
    the title bar on every key."""
    now = ticks_ms()
    if _STATUS[0] is None or ticks_diff(now, _STATUS[0]) > STATUS_TTL_MS:
        _STATUS[0] = now
        _STATUS[1] = utc_offset_hours()
        _STATUS[2] = wifi_connected()
        _STATUS[3] = battery()
    clock = ""
    if clock_synced():
        t = local_time(_STATUS[1])
        clock = "{:02d}:{:02d}".format(t[3], t[4])
    return clock, _STATUS[2], _STATUS[3], _EXTRA[0]


def status_text():
    # "12:34  Wi-Fi  Bat 87%", "+" while charging
    clock, wifi, level, extra = status_parts()
    parts = [part for part in (extra, clock, "Wi-Fi" if wifi else "") if part]
    if level is not None:
        parts.append("Bat {}%{}".format(level[0], "+" if level[1] else ""))
    return "  ".join(parts)


def clip(text, limit):
    value = str(text)
    if len(value) <= limit:
        return value
    return value[:limit]


def wrap_text(text, width=DISPLAY_WIDTH):
    # … and € draw as three characters (CP437 lacks them): counted as such
    source = str(text).replace("\r\n", "\n").replace("\r", "\n").replace("…", "...").replace("€", "EUR")
    wrapped = []
    for paragraph in source.split("\n"):
        # leading spaces (code, an indented list) stay on the first line
        indent = min(len(paragraph) - len(paragraph.lstrip(" ")), width // 2)
        paragraph = paragraph.strip()
        if paragraph == "":
            wrapped.append("")
            continue

        parts = []
        parts_len = 0
        words = paragraph.split(" ")
        if indent:
            words[0] = " " * indent + words[0]
        for word in words:
            if word == "":
                continue
            if not parts:
                if len(word) <= width:
                    parts.append(word)
                    parts_len = len(word)
                else:
                    start = 0
                    while start < len(word):
                        wrapped.append(word[start : start + width])
                        start += width
            elif parts_len + 1 + len(word) <= width:
                parts.append(word)
                parts_len += 1 + len(word)
            else:
                wrapped.append(" ".join(parts))
                parts = []
                parts_len = 0
                if len(word) <= width:
                    parts.append(word)
                    parts_len = len(word)
                else:
                    start = 0
                    while start < len(word):
                        wrapped.append(word[start : start + width])
                        start += width
        if parts:
            wrapped.append(" ".join(parts))
    return wrapped


def clear_screen():
    print(RESET + "\x1b[2J\x1b[H", end="")
    term = _terminal()
    if term is not None and hasattr(term, "wr"):
        _set_margins(term)  # straight to the PicoCalc, not to USB terminals


def title_bar(title, status=True):
    # Full-width coloured bar: title left, time/Wi-Fi/battery right.
    right = status_text() if status else ""
    left = " " + str(title)
    gap = DISPLAY_WIDTH - len(left) - len(right) - 1
    if gap < 1:
        right = ""
        gap = DISPLAY_WIDTH - len(left)
    line = (left + " " * gap + right + " ")[:DISPLAY_WIDTH]
    return paint(line, BWHITE, BLUE)


def screen_header(title, status=True, note=""):
    """A clean screen with its title; what is printed next goes under it.
    note: a counter or a mode after the title."""
    con = _CONSOLE[0]
    if con is not None and con.header(title, status, note):
        return
    clear_screen()
    print(title_bar(title + "  " + note if note else title, status))
    print("")


def update_header(title, status=True, note=""):
    """Draw the title again (its time, a counter), the rest untouched."""
    if _CONSOLE[0] is not None:
        import gfx

        gfx.header(title, status, note)
        return
    print("\x1b7\x1b[1;1H" + title_bar(title + "  " + note if note else title, status) + "\x1b8", end="")


def paged_print(text, page_lines=PAGE_LINES):
    return paged_lines(wrap_text(text), page_lines)


def preview_lines(text, width=DISPLAY_WIDTH, max_lines=PAGE_LINES):
    lines = wrap_text(text, width)
    if max_lines is None or max_lines < 1 or len(lines) <= max_lines:
        return lines

    shown = lines[:max_lines]
    if shown:
        tail = shown[-1]
        max_tail = width - 3
        if max_tail < 0:
            max_tail = 0
        if len(tail) > max_tail:
            tail = tail[:max_tail]
        shown[-1] = tail + "..."
    return shown


def preview_print(text, width=DISPLAY_WIDTH, max_lines=PAGE_LINES, fg=None):
    lines = preview_lines(text, width=width, max_lines=max_lines)
    if not lines:
        print("(empty)")
        return 0
    for line in lines:
        print(paint(line, fg) if fg is not None else line)
    return len(lines)


_MORE = (("any key", "more"), ("q", "stop"))


def headline(text, max_lines=3, fg=BWHITE):
    """A title in the text: in the 8x16 font while gfx draws, else a coloured
    line or more."""
    con = _CONSOLE[0]
    if con is not None and con.headline(preview_lines(text, 38, max_lines), fg):
        return
    preview_print(text, max_lines=max_lines, fg=fg)


def paged_lines(lines, page_lines=PAGE_LINES):
    if not lines:
        print("(empty)")
        return 0

    count = 0
    total = len(lines)
    con = _CONSOLE[0]
    keys = con.keys if con is not None and total > page_lines else None
    for index, line in enumerate(lines):
        print(line)
        count += 1
        if count >= page_lines and index < total - 1:
            if wait_key(paint("-- more --", GREY) + "  " + paint("q", BYELLOW) + " stop", _MORE) in _QUIT_KEYS:
                print("(stopped)")
                break
            count = 0
    if keys is not None:
        con.footer(keys)  # the app's, where the pager's were
    return total


def format_bytes(size):
    try:
        value = int(size)
    except Exception:
        return "?"

    if value < 1024:
        return "{}B".format(value)
    if value < 1024 * 1024:
        return "{}KB".format(value // 1024)
    return "{}MB".format(value // (1024 * 1024))


def sort_by(items, key=None):
    """A new list of items in the order of key(item) (of the items, with no
    key), ties in their order. MicroPython's sort calls the key at every
    comparison and pivots on the last item, so a list already in order
    (littlefs lists names sorted, FAT in the order the files were copied)
    took n*n/2 key calls: 45,149 for 300 names, seconds on the device, and
    n*n/2 comparisons even with no key. Here each key is made once and the
    items are shuffled before the sort: a random pivot, n log n comparisons."""
    if key is None:
        decorated = [(item, i, item) for i, item in enumerate(items)]
    else:
        decorated = [(key(item), i, item) for i, item in enumerate(items)]
    if _getrandbits is not None:
        for i in range(len(decorated) - 1, 0, -1):
            j = _getrandbits(16) % (i + 1)
            decorated[i], decorated[j] = decorated[j], decorated[i]
    decorated.sort()
    return [entry[2] for entry in decorated]


def ticks_ms():
    if hasattr(time, "ticks_ms"):
        return time.ticks_ms()
    return int(time.time() * 1000)


def ticks_diff(current, start):
    if hasattr(time, "ticks_diff"):
        return time.ticks_diff(current, start)
    return int(current) - int(start)


def ticks_add(ticks, delta):
    if hasattr(time, "ticks_add"):
        return time.ticks_add(ticks, delta)
    return int(ticks) + int(delta)


def sleep_ms(ms):
    if hasattr(time, "sleep_ms"):
        time.sleep_ms(ms)
        return
    time.sleep(ms / 1000.0)


# ── keys ────────────────────────────────────────
# Single keypresses, no Enter. The PicoCalc terminal's readinto() never
# blocks and has no ioctl (select() can't see it), so it is polled
# directly. USB serial is the keyboard only where there is no PicoCalc
# terminal (host tests, a bare Pico); with one, input on USB means a host
# tool wants the REPL.

_KEY_BUF = bytearray(1)
_STDIN_POLL = None
_CSI_KEYS = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
_TILDE_KEYS = {"1": "home", "2": "insert", "3": "del", "4": "end", "5": "pgup", "6": "pgdn", "7": "home", "8": "end"}


class HostTakeover(BaseException):
    # mpremote/Thonny wrote to the USB REPL while the PicoCalc screen is the
    # console. Not an Exception or KeyboardInterrupt, so the toolkit's own
    # except clauses let it through to the launcher, which hands over.
    pass


def _stdin_poll():
    global _STDIN_POLL
    if _STDIN_POLL is None:
        try:
            import select
            import sys

            _STDIN_POLL = select.poll()
            _STDIN_POLL.register(sys.stdin, select.POLLIN)
        except Exception:
            _STDIN_POLL = False
    return _STDIN_POLL


def _poll_byte():
    # One pending key byte, or None. Raises HostTakeover when USB serial has
    # input while the PicoCalc keyboard is the key source: reading it as keys
    # would eat the bytes mpremote/Thonny send to reach the REPL.
    if _INTERRUPTED[0]:  # a Ctrl+C the screen writer kept
        _INTERRUPTED[0] = False
        raise KeyboardInterrupt
    term = _terminal()
    poll = _stdin_poll()
    if term is not None:
        try:
            if term.readinto(_KEY_BUF):
                return _KEY_BUF[0]
        except Exception:  # keyboard MCU unpowered or busy, firmware bugs
            pass
        if poll and poll.poll(0):
            screen_on()  # the REPL that follows needs a screen
            raise HostTakeover
        return None
    if poll and poll.poll(0):
        import sys

        try:
            ch = sys.stdin.read(1)
        except Exception:
            return None
        if ch:
            return ord(ch[0])
    return None


def _key_byte(timeout_ms=None):
    # Every key read waits here, so the idle work runs here too: dimming,
    # switching the screen off, background services (_services).
    start = ticks_ms()
    while True:
        byte = _poll_byte()
        if byte is None and _TICK[0] is not None:
            _tick()  # the music in the background: its buffers, a step
        now = ticks_ms()
        if byte is not None:
            if _awake(byte, now):
                return byte
            continue  # that key only woke the screen, or switched it off
        since = ticks_diff(now, _IDLE[1])
        if since >= SERVICE_MS or since < 0:
            _IDLE[1] = now
            _services(now, timeout_ms != 0)
        guard = _GUARD[0]
        if timeout_ms is not None and ticks_diff(now, start) >= timeout_ms and (guard is None or not guard.shown):
            return None  # under the lock the app waits: it would draw over it
        # the long sleep only where nothing needs feeding: a tick (the music
        # in the background) fills a step every pass, screen off as well as on
        sleep_ms(OFF_POLL_MS if _OFF[0] is not None and _TICK[0] is None else 10)


def _decode_key(first, next_byte):
    # Raw bytes -> key name, for the sequences the PicoCalc driver and VT100
    # terminals send. Ctrl+C arrives as data from the device keyboard.
    if first == 0x1B:
        second = next_byte(_ESC_WAIT_MS)
        if second is None or second == 0x1B:
            return "esc"  # the PicoCalc Esc key sends ESC ESC
        if second not in (0x5B, 0x4F):  # not "[" or "O": Alt+key
            return chr(second)
        params = ""
        while True:
            byte = next_byte(_ESC_WAIT_MS)
            if byte is None:
                return "esc"
            if 0x40 <= byte <= 0x7E:
                break
            params += chr(byte)
        final = chr(byte)
        if final == "~":
            return _TILDE_KEYS.get(params.split(";")[0], "")
        return _CSI_KEYS.get(final, "")
    if first == 0x03:
        raise KeyboardInterrupt
    if first in (0x0D, 0x0A):
        return "enter"
    if first in (0x7F, 0x08):
        return "backspace"
    if first == 0x09:
        return "tab"
    if first == 0x04:
        return "eof"
    return chr(first)


def read_key(timeout_ms=None):
    # Next key: a printable character or a name ("enter", "esc", "up"...).
    # None if timeout_ms passes without a key.
    first = _key_byte(timeout_ms)
    if first is None:
        return None
    return _decode_key(first, _key_byte)


def poll_key():
    # A key if one is pending, else None. Long loops call this so q/Esc can
    # stop them: Ctrl+C from the device keyboard only acts while stdin is read.
    return read_key(0)


def wait_key(prompt=None, keys=(("any key", "back"),)):
    # One-line prompt; erases itself after the key. Without a prompt of the
    # caller's (or with its keys) the footer shows it while gfx draws.
    con = _CONSOLE[0]
    rows = (keys,)
    if keys is _MORE and con is not None and con.keys:
        rows += ((),) * (len(con.keys) - 1)  # as high as the app's, which come back
    drawn = con is not None and (prompt is None or keys is _MORE) and con.footer(rows)
    if not drawn:
        print(paint("-- any key --", GREY) if prompt is None else prompt, end="")
    try:
        key = read_key()
    except KeyboardInterrupt:
        key = "esc"
    if not drawn:
        print("\r\x1b[K", end="")
    return key


def confirm(question, detail="", timeout_ms=None):
    """Ask for a y in a box (or on a printed line): True for y, False for any
    other key, or for none in timeout_ms."""
    con = _CONSOLE[0]
    if con is not None:
        import gfx

        lines = [(clean(line), BWHITE) for line in wrap_text(question, min(44, DISPLAY_WIDTH))]
        if detail:
            lines += [(clean(line), GREY) for line in wrap_text(detail, min(44, DISPLAY_WIDTH))]
        del lines[15:]  # its keys stay on the screen
    picture_lost()
    while True:
        if con is not None:
            gfx.box(lines, (("y", "yes"), ("n", "no")), BYELLOW)
        else:
            print(question + (" " + detail if detail else "") + " y/n")
        try:
            key = read_key(timeout_ms)
        except KeyboardInterrupt:  # Ctrl+C cancels, as n does
            return False
        if key is None or not picture_lost():
            return key in ("y", "Y")


def notice(text, detail="", timeout_ms=None):
    """Say something in a box (or on printed lines) until a key, or for
    timeout_ms."""
    lines = [(clean(line), BWHITE) for line in wrap_text(text, min(44, DISPLAY_WIDTH))]
    if detail:
        lines += [(clean(line), GREY) for line in wrap_text(detail, min(44, DISPLAY_WIDTH))]
    if _CONSOLE[0] is not None:
        import gfx

        gfx.box(lines, (("any key", "ok"),), BYELLOW)
    else:
        for line, _ in lines:
            print(line)
    try:
        read_key(timeout_ms)
    except KeyboardInterrupt:
        pass


def read_line(prompt="", mask=None, max_len=120, text="", stops=()):
    # Line entry with Backspace; Enter returns the text, Esc returns None.
    # mask (e.g. "*") is echoed instead of the characters. text: what is
    # there to start with; a key of stops returns (key, the text so far).
    chars = list(text)
    print(prompt + (mask * len(chars) if mask else text), end="")
    while True:
        _show_cursor()
        key = read_key()
        if key in stops:
            print()
            return key, "".join(chars)
        if key == "enter":
            print()
            return "".join(chars)
        if key in ("esc", "eof"):
            print()
            return None
        if key == "backspace":
            if chars:
                chars.pop()
                print("\b \b", end="")
            continue
        if key and len(key) == 1 and " " <= key <= "~" and len(chars) < max_len:
            chars.append(key)
            print(mask or key, end="")


def _read_digits(first):
    print("Go to #:", first, end="")
    digits = first
    while True:
        key = read_key()
        if key == "enter":
            print()
            break
        if key in _QUIT_KEYS:
            print()
            return None
        if key == "backspace":
            if digits:
                digits = digits[:-1]
                print("\b \b", end="")
            continue
        if key and len(key) == 1 and key.isdigit() and len(digits) < 4:
            digits += key
            print(key, end="")
    return int(digits) if digits else None


_PICK_TOP = 3  # screen row of the first list row (title bar, blank line)


def hint_text(hint):
    """A list hint as text: a value drawn as a slider or a switch carries its
    words last."""
    return hint[-1] if type(hint) is tuple else hint


def _pick_row(labels, hints, i, selected):
    num = str(i + 1) if i < 9 else " "
    text = " {} {:<{}}{}".format(
        num, clip(labels[i], DISPLAY_WIDTH - 16), DISPLAY_WIDTH - 15, clip(hint_text(hints[i]), 12)
    )
    if selected:
        return paint("{:<{}}".format(text, DISPLAY_WIDTH)[:DISPLAY_WIDTH], BLACK, BCYAN)
    return " " + paint(num, BYELLOW) + text[2:]


def _pick_title(title, pos, count):
    return "{}  {}/{}".format(title, pos + 1, count) if count else title


def _move_pick(key, pos, count):
    # The row after a key that moves the highlight, or None for another key.
    if not count:
        return 0 if key in ("up", "down", "j", "k") else None
    if key in ("down", "j"):
        return min(pos + 1, count - 1)
    if key in ("up", "k"):
        return max(pos - 1, 0)
    if key in ("home", "end"):
        return 0 if key == "home" else count - 1
    if key == "pgdn":
        return min(pos + PAGE_LINES - 6, count - 1)
    if key == "pgup":
        return max(pos - PAGE_LINES + 6, 0)
    return None


def _pick_drawn(title, labels, hints, footer, pos, marks):
    # pick() drawn by gfx: rows of 18 pixels, sliders and switches.
    import gfx

    count = len(labels)
    con = _CONSOLE[0]
    place = "{}/{}"
    con.header(title, True, place.format(pos + 1, count) if count else "")
    con.footer(footer)
    rows = gfx.LIST_ROWS if len(footer) == 1 else gfx.LIST_ROWS - 1
    if not count:
        gfx.message(("Nothing here",), GREY)
    top = None

    def row(i):
        gfx.list_row(
            gfx.LIST_Y + (i - top) * gfx.LIST_ROW,
            labels[i],
            hints[i],
            str(i + 1) if i < 9 else "",
            i == pos,
            marks[i] if marks else None,
        )

    while True:
        if count and (top is None or not top <= pos < top + rows):
            top = max(0, min(pos - rows // 2, count - rows))
            for i in range(top, min(top + rows, count)):
                row(i)
            gfx.scroll_mark(top, rows, count)
        # the caller's prompts go under the list, or over its last rows
        con._goto(min(con.bottom - 1, 4 + min(rows, count) * gfx.LIST_ROW // CON_ROW_H))
        con.col = 1
        try:
            key = read_key()
        except KeyboardInterrupt:
            return "esc", (pos if count else None)
        new = _move_pick(key, pos, count)
        if new is None:
            if key and len(key) == 1 and "1" <= key <= "9":
                if int(key) <= count:
                    return "enter", int(key) - 1
                continue
            return key, (pos if count else None)
        if new != pos:
            old = pos
            pos = new
            gfx.header(title, True, place.format(pos + 1, count))
            if top <= pos < top + rows:
                row(old)
                row(pos)


def pick(title, labels, hints=None, footer=None, pos=0, marks=None):
    """List screen: arrows (or j/k) move the highlight, 1-9 picks that row.
    Returns (key, index) for any other key ("enter" for a digit), index None
    when the list is empty. The caller acts on the key. Long lists scroll.
    hints: a text, ("bar", 0-1, text) or ("switch", on, text) per row.
    footer: key_bar pairs, or a tuple of such rows. marks: (icons.S_..., a
    colour) per row, drawn by gfx only."""
    count = len(labels)
    hints = hints or [""] * count
    footer = footer or (("\u2191\u2193", "choose"), ("Enter", "open"), ("q", "back"))
    if not isinstance(footer[0][0], tuple):
        footer = (footer,)
    rows = max(3, PAGE_LINES - 4)
    pos = max(0, min(pos, count - 1))
    if _CONSOLE[0] is not None and _CONSOLE[0].ready():
        return _pick_drawn(title, labels, hints, footer, pos, marks)
    top = None
    end_row = 1
    while True:
        if top is None or not top <= pos < top + rows:
            top = max(0, min(pos - rows // 2, count - rows))
            screen_header(_pick_title(title, pos, count))
            if not count:
                print(paint("  (empty)", GREY))
            for i in range(top, min(top + rows, count)):
                print(_pick_row(labels, hints, i, i == pos))
            print(paint("\u2500" * DISPLAY_WIDTH, GREY))
            for row in footer:
                key_bar(row)
            end_row = _PICK_TOP + max(1, min(rows, count - top)) + 1 + len(footer)
        try:
            key = read_key()
        except KeyboardInterrupt:
            return "esc", (pos if count else None)
        old = pos
        new = _move_pick(key, pos, count)
        if new is not None:
            pos = new
        elif key and len(key) == 1 and "1" <= key <= "9":
            if int(key) <= count:
                return "enter", int(key) - 1
            continue
        else:
            return key, (pos if count else None)
        if pos != old and top <= pos < top + rows:
            # Same window: repaint the two rows and the counter in place,
            # then park the cursor under the footer for the caller's prompts.
            print("\x1b[1;1H" + title_bar(_pick_title(title, pos, count)), end="")
            for i in (old, pos):
                print(
                    "\x1b[{};1H\x1b[K{}".format(_PICK_TOP + i - top, _pick_row(labels, hints, i, i == pos)),
                    end="",
                )
            print("\x1b[{};1H".format(end_row), end="")


def select_list(title, labels, hints=None, footer=None):
    """Pick one of `labels` with arrows + Enter or its number (1-9); returns
    the index, or None on q/Esc. Long lists scroll."""
    pos = 0
    while labels:
        key, pos = pick(title, labels, hints, footer, pos)
        if key in ("enter", "right"):
            return pos
        if key in _QUIT_KEYS or key == "left":
            return None
    return None


def browse_items(
    title,
    items,
    start_index=1,
    render_summary=None,
    render_detail=None,
    on_key=None,
):
    # One item per screen. on_key(key, item, pos) handles extra keys.
    if not items:
        print("No items.")
        return None

    try:
        pos = int(start_index) - 1
    except Exception:
        print("Invalid index.")
        return None

    if pos < 0 or pos >= len(items):
        print("Out of range.")
        return None

    while True:
        total = len(items)
        if total == 0:
            clear_screen()
            return None
        if pos >= total:
            pos = total - 1
        item = items[pos]
        screen_header(title, True, "{}/{}".format(pos + 1, total))

        if render_summary is not None:
            render_summary(item, pos, total)

        footer((("\u2190\u2192", "browse"), ("Enter", "open"), ("0-9", "jump"), ("q", "back")))

        try:
            key = read_key()
        except KeyboardInterrupt:
            key = "esc"
        if key in _QUIT_KEYS or key == "down":
            clear_screen()
            return item
        if key in ("n", "right", " "):
            pos = (pos + 1) % total
        elif key in ("p", "left"):
            pos = (pos - 1) % total
        elif key in ("d", "up", "enter"):
            if render_detail is not None:
                clear_screen()
                if render_detail(item, pos, total) is None:  # True: it waited
                    wait_key()
        elif key and len(key) == 1 and key.isdigit():
            num = _read_digits(key)
            if num is not None:
                if 1 <= num <= total:
                    pos = num - 1
                else:
                    wait_key("Out of range. Any key")
        elif key and on_key is not None:
            on_key(key, item, pos)


# ── the panel refresh ───────────────────────────
# Core1 pushes the framebuffer to the panel in a loop, from code in flash,
# and the official driver never lets MicroPython pause it for flash writes:
# on the official firmware a single save_json() to flash with the refresh on
# hung the device for ~17 minutes (2026-10-12). The firmware rebuild
# (tools/build_firmware.sh) locks core1 out of flash writes, which fixes it.
# The driver's only lever, stopRefresh(), resets core1 wherever it is
# (recoverRefresh() relaunches it): tried 2026-10-11 around every flash
# write, the device hung twice in two device test runs (dozens of resets
# each; USB dead, power cycle), also when the reset waited for core1 to be
# mid-frame. So the toolkit never resets core1: only tools/deploy.sh (before
# a copy that ends in a machine reset) and tools/stop_refresh.py (before each
# device test file) stop the refresh, once.


def _picocalc(name):
    mod = sys.modules.get("picocalc")
    return getattr(mod, name, None) if mod is not None else None


def load_json(filepath):
    for path in (filepath, filepath + ".tmp", filepath + ".bak"):
        try:
            with open(path, "r") as f:
                data = json.load(f)
                if isinstance(data, (dict, list)):
                    return data
        except Exception:
            pass
    return None


def save_json(filepath, data):
    """Write data as JSON through a .tmp file, keeping a .bak until the new
    file is in place; True on success."""
    tmp = filepath + ".tmp"
    bak = filepath + ".bak"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f)
            try:
                f.flush()
            except Exception:
                pass
    except Exception as e:
        print("Save err:", e)
        return False
    try:
        os.sync()
    except Exception:
        pass
    try:
        os.remove(bak)
    except Exception:
        pass
    try:
        os.rename(filepath, bak)
    except Exception:
        pass
    try:
        os.rename(tmp, filepath)
    except Exception as e:
        print("Rename err:", e)
        try:
            os.rename(bak, filepath)
        except Exception:
            pass
        return False
    try:
        os.remove(bak)
    except Exception:
        pass
    gc.collect()
    return True


def safe_input(prompt):
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        return ""


def http_module():
    # The toolkit's own client (pico_net): it checks TLS where a key goes and
    # keeps keys and timeouts across redirects. No fallback: the firmware's
    # requests would send the keys over unchecked TLS, and on to redirects.
    try:
        import pico_net
    except ImportError:
        print("Missing pico_net: deploy the toolkit again.")
        return None
    return pico_net


def http_request(requests, method, url, timeout=HTTP_TIMEOUT, **kwargs):
    # MicroPython's socket module has no setdefaulttimeout(), so the timeout
    # must travel with each request; very old urequests builds lack the kwarg.
    headers = dict(kwargs.get("headers") or {})
    if "User-Agent" not in headers:
        headers["User-Agent"] = USER_AGENT
    kwargs["headers"] = headers
    try:
        return requests.request(method, url, timeout=timeout, **kwargs)
    except TypeError as error:
        if "keyword" not in str(error):
            raise
        return requests.request(method, url, **kwargs)


# OSError args[0] from the device's network stack: lwIP errnos with Linux
# numbers (a host's errno module has others), getaddrinfo's -2, and ENOMEM
# when mbedtls can't get its ~20 KB of TLS buffers.
_NET_ERRORS = {
    -2: "DNS failed",
    12: "out of memory",
    103: "connection reset",
    104: "connection reset",
    110: "timed out",
    113: "unreachable",
}


def net_error(error):
    """A failed request in a few words, to print after a label of up to 5
    characters ("Err:"): a known errno as text, else the message (mbedtls
    errors carry one), clipped to fit."""
    if isinstance(error, MemoryError):
        return "out of memory"  # str() of it is empty
    text = error
    args = getattr(error, "args", ())
    if isinstance(error, OSError) and args:
        if isinstance(args[0], int) and args[0] in _NET_ERRORS:
            return _NET_ERRORS[args[0]]
        if len(args) > 1:
            text = args[1]  # mbedtls: (code, text)
    # the message can carry a server's words (a redirect's scheme): cleaned
    return clean(clip(text, DISPLAY_WIDTH - 6)) or type(error).__name__


# ── time ────────────────────────────────────────


def _weekday(year, month, day):
    # Monday=0 (Sakamoto's method)
    offsets = (0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4)
    if month < 3:
        year -= 1
    return (year + year // 4 - year // 100 + year // 400 + offsets[month - 1] + day + 6) % 7


def eu_dst_active(utc):
    # EU summer time, from a UTC time tuple: last Sunday of March 01:00 UTC
    # until last Sunday of October 01:00 UTC.
    month = utc[1]
    if month < 3 or month > 10:
        return False
    if 3 < month < 10:
        return True
    last_sunday = 31 - (_weekday(utc[0], month, 31) + 1) % 7
    if month == 3:
        return (utc[2], utc[3]) >= (last_sunday, 1)
    return (utc[2], utc[3]) < (last_sunday, 1)


def utc_offset_hours():
    data = load_json(CLOCK_CONFIG_FILE)
    try:
        offset = int(data.get("utc_offset", 0))
        if data.get("dst") == "eu" and eu_dst_active(time.gmtime()):
            offset += 1
        return offset
    except Exception:
        return 0


def clock_synced():
    # rp2 boots with its clock at 2021-01-01 until NTP (or a host tool) sets it.
    return time.gmtime()[0] >= MIN_SYNCED_YEAR


def local_time(offset=None):
    if offset is None:
        offset = utc_offset_hours()
    return time.gmtime(time.time() + offset * 3600)


# ── device ──────────────────────────────────────


# The keyboard MCU (I2C 0x1F) also runs the backlights and the power chip.
# A register reads back as (register, value); a write sets bit 7 of the
# register number. Its firmware keeps the backlight values in RAM: lost at
# power-off, so the launcher restores the saved ones (apply_settings()).
_REG_BKL = 0x05  # screen backlight: the MCU keeps it to 16-240, step 16
_REG_BK2 = 0x0A  # keyboard backlight: 0 (off) or 32-224, step 32
_REG_BAT = 0x0B  # battery percent, bit 7 = charging
_REG_OFF = 0x0E  # write N: the power chip switches off after max(N, 6) s
_LCD_STEP = 16
_KBD_STEP = 32


def _mcu_read(reg):
    # Same sequence as ClockworkPi's C example: write the register, wait 16 ms.
    kbd = _picocalc("keyboard")
    kbd.i2c.writeto(kbd.address, bytes((reg,)))
    sleep_ms(16)
    return kbd.i2c.readfrom(kbd.address, 2)[1]


def _mcu_write(reg, value):
    kbd = _picocalc("keyboard")
    kbd.i2c.writeto(kbd.address, bytes((reg | 0x80, value & 0xFF)))


def battery():
    # (percent, charging) from the PicoCalc keyboard MCU, or None elsewhere.
    try:
        value = _mcu_read(_REG_BAT)
        return value & 0x7F, bool(value & 0x80)
    except Exception:
        return None


def backlight(level=None):
    """Screen backlight, level 1-15 (the MCU's 16-240). Sets it when given;
    returns the level, None without the PicoCalc keyboard MCU."""
    try:
        if level is not None:
            level = max(1, min(15, int(level)))
            _mcu_write(_REG_BKL, level * _LCD_STEP)
            return level
        return max(1, _mcu_read(_REG_BKL) // _LCD_STEP)
    except Exception:
        return None


def keyboard_light(level=None):
    """Keyboard backlight, level 0 (off) to 7 (the MCU's 32-224)."""
    try:
        if level is not None:
            level = max(0, min(7, int(level)))
            _mcu_write(_REG_BK2, level * _KBD_STEP)
            return level
        return _mcu_read(_REG_BK2) // _KBD_STEP
    except Exception:
        return None


def power_off(delay_s=6):
    """Ask the keyboard MCU to switch the PicoCalc off in delay_s seconds (6
    at least). A Pico powered over its own USB cable stays on. True if asked."""
    try:
        _mcu_write(_REG_OFF, max(6, min(60, int(delay_s))))
        return True
    except Exception:
        return False


def wifi_connected():
    try:
        import network

        return network.WLAN(network.STA_IF).isconnected()
    except Exception:
        return False


# ── settings ────────────────────────────────────

SETTINGS_FILE = "settings.json"
WIFI_CREDENTIALS_FILE = "wifi_credentials.json"
SETTINGS_DEFAULTS = {
    "brightness": 0,  # screen backlight 1-15, set at start; 0: as it is
    "keyboard": -1,  # keyboard light 0-7, set at start; -1: as it is
    "dim_s": 60,  # idle seconds before the screen dims; 0: never
    "sleep_s": 300,  # idle seconds before the screen goes off; 0: never
    "wifi_sleep": True,  # Wi-Fi off after a minute of screen off in a key wait
    "autoconnect": True,  # join a saved network at start, and on waking with no link
    "theme": "Ink",  # the screen's colours (themes.py)
    "mhz": 150,  # the processor's clock (speed.py), set at start
    "fast_screen": False,  # the panel's refresh at twice its pace (speed.py)
    "pin": "",  # the lock's PIN, sealed (lock.py); none: no lock
}
_SETTINGS = [None]


def settings():
    """The settings, defaults where settings.json lacks a value or has one of
    the wrong type. Keys it doesn't know (other apps') are kept."""
    if _SETTINGS[0] is None:
        merged = dict(SETTINGS_DEFAULTS)
        data = load_json(SETTINGS_FILE)
        if isinstance(data, dict):
            for name, value in data.items():
                default = SETTINGS_DEFAULTS.get(name)
                if default is None or type(value) is type(default):
                    merged[name] = value
        _SETTINGS[0] = merged
    return _SETTINGS[0]


def set_setting(name, value):
    """Change one setting and save them all; True if saved."""
    current = settings()
    current[name] = value
    return save_json(SETTINGS_FILE, current)


def apply_settings():
    """At launcher start: the saved backlights (the keyboard MCU forgets
    them at power-off) and the theme's colours."""
    current = settings()
    if current["brightness"] > 0:
        backlight(current["brightness"])
    if current["keyboard"] >= 0:
        keyboard_light(current["keyboard"])
    try:
        import themes

        themes.apply(current["theme"])
    except Exception:  # an old firmware's display: its own colours
        pass


# ── idle: dimming, the screen off, services ─────
# Key waits go through _key_byte(): it runs _services() about four times a
# second (also on polls, waiting=False) and _awake() on every key byte.
# Idle time counts from the last key.

SERVICE_MS = 250
_TICK = [None]  # run on every pass of a key wait and on every poll


def set_tick(fn):
    """fn() on every pass of a key wait (~10 ms) and on every poll; None
    removes it. For work that cannot wait SERVICE_MS: the music in the
    background. Keep it short; one that raises is dropped."""
    _TICK[0] = fn


def _tick():
    # Dropped if it raises, as a service is: it runs in every key wait, and
    # an app from the SD card can leave one behind (it took the launcher
    # down at its next key read, and every `import go` after).
    try:
        _TICK[0]()
    except Exception:
        _TICK[0] = None


_TICK_MS = 10  # the tick's pace while input() waits (key waits sleep 10 ms)
_LAST_TICK = [0]


def _input_idle():
    # input() reads keys through _ScreenTerm.readinto(), not _key_byte():
    # under the launcher (the calculator, AI chat, notes) the screen never
    # dimmed or went off there, the music in the background stopped and the
    # Wi-Fi join waited. Nothing here may read stdin (see _ScreenTerm._drain):
    # the toolkit's services and the music's tick don't (checked 2026-10-12).
    now = ticks_ms()
    try:
        if _TICK[0] is not None:
            since = ticks_diff(now, _LAST_TICK[0])
            if since >= _TICK_MS or since < 0:
                _LAST_TICK[0] = now
                _tick()
        since = ticks_diff(now, _IDLE[1])
        if since >= SERVICE_MS or since < 0:
            _IDLE[1] = now
            _services(now, True)
    except HostTakeover:
        # Only an app's service or tick that polls keys can raise it here:
        # out of readinto() it would make dupterm detach the screen, and the
        # host's bytes reach input() anyway, as they always did.
        pass


OFF_POLL_MS = 100  # key poll period while the screen is off and no tick is set
DIM_LEVEL = 1  # backlight while dimmed
WIFI_SLEEP_MS = 60000  # screen off this long in a key wait: Wi-Fi off too
POWER_KEY = 0x91  # the keyboard MCU's code for a short press of the power button

_IDLE = [ticks_ms(), 0]  # ticks of the last key, of the last services run
_DIM = [None]  # the backlight level to go back to, while dimmed
_OFF = [None]  # screen off: [palette, backlight, keyboard light, since, unused, network]
_HOOKS = []  # background services
_GUARD = [None]  # lock.Guard, while a PIN is set and the launcher runs
LOCK_OFF_MS = 30000  # the lock on the screen goes off after this long without a key
_BLACK = bytearray(64)  # 32 palette entries of black


def add_service(fn):
    """Run fn(now, waiting) in key waits, about four times a second (waiting
    False: an app polling keys between its own work). Returning False, or
    raising, removes it. Keep it short: the keyboard waits meanwhile."""
    if fn not in _HOOKS:
        _HOOKS.append(fn)


def remove_service(fn):
    if fn in _HOOKS:
        _HOOKS.remove(fn)


_ALARM = [None, None]  # ticks when it is due, what to call then


def set_alarm(due, fn):
    """Call fn() once at `due` (ticks): in key waits, on polls and in a
    game's frames, which run no services. One at a time; None, None removes
    it."""
    _ALARM[:] = [due, fn]


def check_alarm(now):
    if _ALARM[0] is not None and ticks_diff(now, _ALARM[0]) >= 0:
        fn = _ALARM[1]
        _ALARM[:] = [None, None]
        try:
            fn()
        except Exception:
            pass


def speakers_busy():
    """True while the music plays in the background: its DMA owns the
    speakers' PWM slice, and a tone set up there (a game's blip, a beep)
    silenced it for the rest of the track."""
    music = sys.modules.get("music")
    return music is not None and music.playing() is not None


def background_work():
    """What key waits run besides the keys: the services, the tick and the
    alarm."""
    work = list(_HOOKS)
    if _ALARM[1] is not None:
        work.append(_ALARM[1])
    if _TICK[0] is not None:
        work.append(_TICK[0])
    return work


def holds_work(mod, work):
    """True if module mod holds one of work (background_work()): it stays
    loaded. Unloaded, it frees nothing, since the work keeps its globals,
    and a new import makes a second copy that can't reach the running one
    (its stop_join() left the old join switching networks under a connect
    by hand; the music went on with no player to stop it)."""
    for value in mod.__dict__.values():
        for fn in work:
            if value is fn:
                return True
    return False


def activity():
    """Count now as the last key: idle time starts again (the launcher, at
    start, after the REPL)."""
    _IDLE[0] = ticks_ms()


def _services(now, waiting):
    current = settings()
    idle = ticks_diff(now, _IDLE[0])
    if idle < 0:  # ticks wrapped (2**30 ms, 12 days: ~6 days back reads negative)
        _IDLE[0] = now
        idle = 0
    off = _OFF[0]
    guard = _GUARD[0]
    if off is None and guard is not None and guard.shown:
        if idle >= LOCK_OFF_MS:
            screen_off()
        else:
            try:
                guard.tick(now)
            except Exception:  # its clock can wait, the app under it must not fail
                pass
    elif off is None:
        if current["sleep_s"] > 0 and idle >= current["sleep_s"] * 1000:
            screen_off()
        elif _DIM[0] is None and current["dim_s"] > 0 and idle >= current["dim_s"] * 1000:
            _dim()
    else:
        since = ticks_diff(now, off[3])
        if waiting and off[5] is None and current["wifi_sleep"] and since >= WIFI_SLEEP_MS:
            off[5] = _wifi_sleep()
    check_alarm(now)
    for fn in list(_HOOKS):
        try:
            keep = fn(now, waiting)
        except Exception:
            keep = False
        if keep is False:
            remove_service(fn)


def _awake(byte, now):
    # A key byte came. True: pass it on. False: it only woke the screen (the
    # rest of its sequence goes too), or it was the power button.
    _IDLE[0] = now
    if _OFF[0] is not None:
        screen_on()
        _drain()
        return False
    guard = _GUARD[0]
    if guard is not None and guard.shown:
        if byte == 0x1B:
            _drain()  # an arrow's other bytes: page up's has a digit in it
        _guard_key(guard, byte)
        return False
    if byte == POWER_KEY:
        screen_off()
        return False
    if _DIM[0] is not None:
        _undim()
    return True


def _guard_key(guard, byte):
    if byte == POWER_KEY:
        screen_off()
        return
    try:
        guard.key(byte)
    except Exception:  # out of memory over a digit: the lock stays
        pass


def _drain():
    # What is left of the key that woke the screen (an arrow is three bytes).
    quiet = ticks_ms()
    while ticks_diff(ticks_ms(), quiet) < _ESC_WAIT_MS:
        if _poll_byte() is None:
            sleep_ms(5)
        else:
            quiet = ticks_ms()


def _dim():
    # Done once until the next key, even when there is nothing to lower (the
    # level is 1 already, or no MCU answers): each read waits 16 ms.
    level = backlight()
    _DIM[0] = level if level is not None else 0
    if level is not None and level > DIM_LEVEL:
        backlight(DIM_LEVEL)


def _undim():
    level = _DIM[0]
    _DIM[0] = None
    if level and level > DIM_LEVEL:
        backlight(level)


def screen_off():
    """Switch the screen off: a black palette (the picture stays in the
    framebuffer), the backlight at its minimum (the MCU never goes lower),
    the keyboard light off. The refresh goes on (resetting core1 is what hung
    the device, see the panel refresh section). Apps go on: music keeps
    playing. Any key switches it back on and does nothing else."""
    if _OFF[0] is not None:
        return
    level = _DIM[0] if _DIM[0] else backlight()
    _DIM[0] = None
    keys = keyboard_light()
    palette = None
    try:
        import picocalcdisplay

        palette = bytearray(bytes(picocalcdisplay.getLUTview())[:64])
        # Firmware bug: setLUT() copies twice its buffer's length in bytes (a
        # whole 256-entry table writes 512 bytes past the LUT). 32 bytes of a
        # 64-byte buffer: its 64 bytes are copied, palette entries 0-31.
        picocalcdisplay.setLUT(memoryview(_BLACK)[:32])
    except Exception:
        palette = None
    if level is not None:
        backlight(DIM_LEVEL)
    if keys:
        keyboard_light(0)
    _OFF[0] = [palette, level, keys, ticks_ms(), False, None]
    guard = _GUARD[0]
    if guard is not None and guard.shown:
        guard.hide()  # under the black: the app goes on, as with no lock


def screen_on():
    """Back from screen_off() or from dimming; nothing if the screen is on."""
    off = _OFF[0]
    if off is None:
        if _DIM[0] is not None:
            _undim()
        return
    _OFF[0] = None
    if _GUARD[0] is not None and _CONSOLE[0] is not None:
        _GUARD[0].show()  # before the colours come back
    if off[0] is not None:
        try:
            import picocalcdisplay

            picocalcdisplay.setLUT(memoryview(off[0])[:32])
        except Exception:
            pass
    if off[1] is not None:
        backlight(off[1])
    if off[2]:
        keyboard_light(off[2])
    if off[5]:
        _wifi_wake(off[5])
    _IDLE[0] = ticks_ms()


def unlocked():
    """Wait while the PIN lock has the screen: for an app that wakes it by
    itself to ask something. False when it went off again, still locked."""
    if _GUARD[0] is not None and _GUARD[0].shown:
        _key_byte(0)
    return _OFF[0] is None


def picture_lost():
    """True, once, after the PIN lock had no memory to keep the screen: a
    question is not on it any more, so the key that came is no answer to it
    (confirm() asks again)."""
    guard = _GUARD[0]
    if guard is None or guard.shown or not guard.gone:
        return False
    guard.gone = False
    return True


def screen_is_off():
    return _OFF[0] is not None


def _wifi_sleep():
    # Wi-Fi off for a long screen-off wait: what _wifi_wake() takes. The
    # network it left; True when there was no link to leave, for any saved one
    # (after one wake out of reach no later one tried again); None while
    # wifi_manager is at work (a join, the clock after it): the next pass asks
    # again.
    try:
        import network

        manager = sys.modules.get("wifi_manager")
        if manager is not None and holds_work(manager, _HOOKS):
            return None
        wlan = network.WLAN(network.STA_IF)
        if not wlan.isconnected():
            return settings()["autoconnect"] and bool(load_json(WIFI_CREDENTIALS_FILE))
        ssid = wlan.config("ssid")
        wlan.disconnect()
        wlan.active(False)
        refresh_status()
        return ssid or True
    except Exception:
        return False


def _wifi_wake(left):
    # Rejoin in the background. The network it left is asked from here:
    # connect() returns at once and the radio joins by itself, also on the way
    # to the REPL, where no service runs. wifi_manager's join goes on from
    # that try: more of them, the other saved networks, and refresh_status()
    # once the link is up.
    tried = None
    try:
        import network

        password = (load_json(WIFI_CREDENTIALS_FILE) or {}).get(left)
        if password is not None:
            wlan = network.WLAN(network.STA_IF)
            wlan.active(True)
            wlan.connect(left, password)
            tried = left
            refresh_status()
    except Exception:
        pass
    try:
        import wifi_manager

        wifi_manager.start_join(tried)
    except Exception:  # no memory for it: that one try, and word of its link
        add_service(_link_up)


def _link_up(now, waiting):
    if not wifi_connected():
        return True
    refresh_status()
    return False


def check_wifi():
    try:
        import network
    except ImportError:
        print("No network module.")
        return False
    try:
        w = network.WLAN(network.STA_IF)
        if not w.isconnected():
            print("No Wi-Fi: w in the menu joins a network.")
            return False
    except Exception:
        print("Wi-Fi check error.")
        return False
    return True


def ver():
    print("pico_utils:", MODULE_VERSION)
    return MODULE_VERSION
