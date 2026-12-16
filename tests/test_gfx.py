try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for gfx (drawing, header, keys, lists, boxes), its screen console,
# the launcher's drawing, the fonts, the icons and the themes.
# Run from the repo root with either interpreter:
#   python3 tests/test_gfx.py
#   micropython tests/test_gfx.py

import fonts
import gfx
import icons
import themes

X = 4  # the console's column 1


def row_y(row):
    return 4 + (row - 1) * 12


# ── drawing ─────────────────────────────────────


def test_gfx_text_and_mode():
    def body(fake, vt):
        gfx.text("before", 0, 0)
        check("no drawing before begin()", fake.calls, [])
        gfx.begin()
        check("cursor off and home", vt.drawn[-1], "\x1b[?25l\x1b[H")
        check("x after the text", gfx.text("ab", 6, 8, 7, bg=4), 18)
        check("background first", fake.calls[0], ("fill_rect", 6, 8, 12, 12, 4))
        check("then the glyphs", fake.calls[1], ("text", b"ab", 6, 8, 7))
        check("x after a title twice as big", gfx.title("ab", 6, 8, 7, 2), 6 + 32)
        gfx.title("a \u00b7 b", 0, 0)
        check("a middle dot in a title", fake.calls[-1][1], b"a - b")
        check("a title with a degree sign is in 6x12", gfx.title("20\u00b0", 10, 0), 10 + 18)
        check("whole", fake.calls[-1][:3], ("text", b"20\xf8", 10))
        check("a headline with one is left to printing", gfx.CON.headline(["fine", "20\u00b0"], 15), False)
        check("text that ends at a pixel", gfx.right("abc", 100, 0), 82)
        del fake.calls[:]
        gfx.end()
        check("all 320 columns blanked", fake.calls, [("fill_rect", 0, 0, 320, 320, pu.BLACK)])
        check("cleared, cursor on", vt.drawn[-2:], ["<clear>", "\x1b[?25h"])
        del fake.calls[:]
        gfx.text("after", 0, 0)
        check("no drawing after end()", fake.calls, [])

    with_display(body)


def test_light_colours():
    # the palette is the test's: on the device the real one is the user's theme
    real = sys.modules.get("picocalcdisplay")
    lut = bytearray(32)
    sys.modules["picocalcdisplay"] = type("Display", (), {"getLUTview": lambda self: lut})()
    try:
        lut[0] = 0xFF
        check("dark on light", gfx.light(), True)
        lut[0], lut[30] = 0, 0xFF
        check("light on dark", gfx.light(), False)
    finally:
        if real is None:
            del sys.modules["picocalcdisplay"]
        else:
            sys.modules["picocalcdisplay"] = real


def test_header_and_footer():
    def body(fake, vt):
        gfx.begin()
        gfx.header("Files", True, "3/9")
        check("header band", fake.calls[0], ("fill_rect", 0, 0, 320, gfx.HEADER_H, pu.BLUE))
        texts = [c for c in fake.calls if c[0] == "text"]
        check("name, then the counter", [t[1] for t in texts[-2:]], [b"Files", b"3/9"])
        check("time and battery", [b"87%" in [t[1] for t in texts], b"12:34" in [t[1] for t in texts]], [True, True])
        del fake.calls[:]
        gfx.header("/sd/a/long/folder/name/that/cannot/fit/in/the/bar", True, "3/9")
        name = [c for c in fake.calls if c[0] == "text"][-1]
        check("a long name is cut, no counter", name[1][-2:], b"..")
        left = min(c[2] for c in fake.calls if c[0] == "text" and c[1] == b"12:34")
        check("and stays left of the status", name[2] + len(name[1]) * 6 <= left - 8, True)
        check("one row of keys", gfx.footer(((("q", "back"),),)), 300)
        check("two rows", gfx.footer(((("q", "back"),), (("a", "b"),))), 283)
        check("keys_width is what key_bar takes", gfx.key_bar(((b"q", b"back"), (b"Enter", b"open")), 10, 0) - 9 - 10, gfx.keys_width(((b"q", b"back"), (b"Enter", b"open"))))

    with_display(body)


def test_list_row():
    def body(fake, vt):
        gfx.begin()
        gfx.list_row(29, "A name that is much too long for the room the slider leaves", ("bar", 0.5, "half"), "1", True)
        texts = [c for c in fake.calls if c[0] == "text"]
        label = texts[-1]
        check("label cut", label[1][-2:], b"..")
        bars = [c for c in fake.calls if c[0] == "fill_rect" and c[1] > 100 and c[4] <= 6]
        check("before the slider", label[2] + len(label[1]) * 6 <= min(b[1] for b in bars), True)
        check("dark on the highlight", label[4], pu.BLACK)
        del fake.calls[:]
        gfx.list_row(47, "x", "", "", False, (icons.S_NOTE, pu.BRED))
        check("the label after its icon", [c[2] for c in fake.calls if c[0] == "text"][-1], 42)
        del fake.calls[:]
        gfx.scroll_mark(0, 10, 10)
        check("no scroll mark when all fits", fake.calls, [])
        gfx.scroll_mark(0, 10, 20)
        mark = min(c[1] for c in fake.calls)
        del fake.calls[:]
        gfx.list_row(29, "x", "hint", "1", True)
        check("a row drawn again leaves the scroll mark", max(c[1] + c[3] for c in fake.calls if c[0] == "fill_rect") <= mark, True)

    with_display(body)


def test_pick_and_confirm_drawn():
    def body(fake, vt):
        gfx.begin()
        gfx.app()
        names = ["item {}".format(i) for i in range(30)]
        keys_from(b"\x1b[B" * 20 + b"\r")
        check("down twenty, Enter", pu.pick("T", names, pos=1), ("enter", 21))
        low = [c for c in fake.calls if c[0] == "text" and c[1].startswith(b"item") and c[3] + 12 > 300]
        check("no row over the keys", low, [])
        keys_from(b"3")
        check("a digit picks", pu.pick("T", names[:5]), ("enter", 2))
        keys_from(b"d")
        check("an empty list", pu.pick("T", []), ("d", None))
        for typed, want in ((b"y", True), (b"n", False), (b"\x1b\x1b", False)):
            keys_from(typed)
            check("confirm {}".format(typed), pu.confirm("Delete?", "/sd/x"), want)

    saved = pu._key_byte
    try:
        with_display(body)
    finally:
        pu._key_byte = saved


def test_menu_draw_and_move():
    import menu

    def body(fake, vt):
        hints = [""] * len(menu._APPS)
        hints[1] = "città"
        menu._draw(1, hints)
        check("screen taken first", vt.drawn[0], "\x1b[?25l\x1b[H")
        check("whole screen painted", fake.calls[0], ("fill_rect", 0, 0, 320, 320, pu.BLACK))
        tiles = [c for c in fake.calls if c[0] == "fill_rect" and c[3:5] == (menu._TILE_W, menu._TILE_H)]
        check("one tile per app", len(tiles), len(menu._APPS))
        texts = [c for c in fake.calls if c[0] == "text"]
        check("hint in font codes, in the panel", [c[3] > menu._PANEL_Y for c in texts if c[1] == b"citt\x85"], [True])
        check("the chosen name is dark", [c[4] for c in texts if c[1] == b"AI chat"], [pu.BLACK, menu._APPS[1][2]])
        check("the others are not", [c[4] for c in texts if c[1] == b"News"], [pu.WHITE])
        check("nothing past the screen", [c for c in texts if c[2] + len(c[1]) * 6 > 320], [])
        del fake.calls[:]
        menu._move(1, 2, hints)
        tiles = [c[1:3] for c in fake.calls if c[0] == "fill_rect" and c[3:5] == (menu._TILE_W, menu._TILE_H)]
        check("move repaints two tiles", tiles, [(menu._GRID_X + menu._TILE_W, menu._GRID_Y), (menu._GRID_X + 2 * menu._TILE_W, menu._GRID_Y)])
        gfx.surface = lambda: None
        menu._draw(0, hints)  # away from the PicoCalc: draws nothing, no error

    with_display(body)


# ── pixels: the fonts, viper against Python ─────


def lit(buf, x, y, w, h):
    # rows of pixels that are not 0, as strings
    out = []
    for j in range(y, y + h):
        row = ""
        for i in range(x, x + w):
            b = buf[(j * 320 + i) >> 1]
            row += "#" if (b & 15 if i & 1 else b >> 4) else "."
        out.append(row)
    return out


def glyphs_into(fn, codes, font, x, y, fg, bg, size, rows=40):
    from array import array

    buf = bytearray(b"\x22" * (160 * rows))
    w, h, first, data = font
    fn(buf, codes, data, array("i", (x, y, fg, bg, w, h, first, len(data) // (h * ((w + 7) >> 3)), size, len(codes))))
    return bytes(buf)


def test_glyph_routines():
    from array import array

    font = fonts.SMALL
    a, b = bytearray(160 * 14), bytearray(160 * 14)
    codes = b"Ag#\x85\x01"
    q = (2 * 160 + 4, len(codes), 0x00, 0x07, 0x70, 0x77)
    gfx._row6(a, codes, font[3], array("i", q))
    gfx._row6_py(b, codes, font[3], array("i", q))
    check("row6 as the Python one", bytes(a) == bytes(b), True)
    c = glyphs_into(gfx._glyphs, codes[:4], font, 8, 2, 7, 0, 1, 14)
    check("row6 and glyphs draw the same letters", lit(a, 8, 2, 24, 12), lit(c, 8, 2, 24, 12))
    check("an A is there", sum(r.count("#") for r in lit(a, 8, 2, 6, 12)) > 10, True)
    cases = ((b"Ag", fonts.TITLE, 3, 1, 1), (b"Ag", fonts.TITLE, 290, -5, 2), (b"1\xff ", fonts.TITLE, 5, 2, 1))
    cases += ((bytes((icons.SNAKE,)), icons.ICONS, 7, 9, 1), (bytes((icons.S_WIFI,)), icons.SMALL, 1, 0, 3))
    for codes, font, x, y, size in cases:
        for bg in (-1, 4):
            same = glyphs_into(gfx._glyphs, codes, font, x, y, 9, bg, size) == glyphs_into(gfx._glyphs_py, codes, font, x, y, 9, bg, size)
            check("glyphs as the Python one: {} {}".format(codes, bg), same, True)


def test_fonts_and_icons():
    import digits

    for name, font in (("SMALL", fonts.SMALL), ("TITLE", fonts.TITLE), ("icons", icons.ICONS), ("small icons", icons.SMALL)):
        w, h, first, data = font
        check(name + " holds whole glyphs", len(data) % (h * ((w + 7) >> 3)), 0)
    count = len(icons.ICONS[3]) // 72
    names = [n for n in dir(icons) if n.isupper() and type(getattr(icons, n)) is int]
    small = len(icons.SMALL[3]) // 24
    wrong = [n for n in names if not 0 <= getattr(icons, n) < (small if n.startswith("S_") else count)]
    check("every icon is in its table", wrong, [])
    for w, h, chars, data in (digits.MID, digits.BIG):
        check("a glyph for each digit", len(data), len(chars) * h * w // 8)


def contrast(a, b):
    def light(rgb):
        out = 0
        for shift, weight in ((16, 0.2126), (8, 0.7152), (0, 0.0722)):
            v = (rgb >> shift & 255) / 255
            out += weight * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
        return out + 0.05

    a, b = light(a), light(b)
    return a / b if a > b else b / a


def test_themes():
    check("the default is there", themes.DEFAULT in themes.names(), True)
    check("the setting starts on it", pu.SETTINGS_DEFAULTS["theme"], themes.DEFAULT)
    for name, table in themes.THEMES:
        values = [int(v, 16) for v in table.split(" ")]
        check(name + " has 16 colours", len(values), 16)
        # (on, what, the least contrast)
        pairs = [(0, 7, 4.5), (4, 7, 4.5), (0, 15, 7), (4, 15, 4.5), (0, 8, 3), (4, 8, 2.6)]
        pairs += [(0, c, 3) for c in range(9, 15)] + [(c, 0, 3) for c in range(9, 15)]
        low = [(on, what) for on, what, least in pairs if contrast(values[on], values[what]) < least]
        if name != "Classic":  # the stock palette, kept as it is
            check(name + " reads well", low, [])
    lut = themes.colors("Classic")
    check("64 bytes for the firmware's setLUT()", len(lut), 64)
    check("red is RGB565, high byte first", bytes(lut[18:20]), b"\xf8\x00")
    check("an unknown name is the default", themes.colors("nope"), themes.colors(themes.DEFAULT))


# ── console ─────────────────────────────────────


def test_gfx_font_codes():
    check("ascii as bytes", gfx.cp("plain"), b"plain")
    check("accents as cp437 bytes", gfx.cp("città"), b"citt\x85")
    check("left arrow is a glyph here", gfx.cp("←→"), b"\x1b\x1a")
    check("bytes pass", gfx.cp(b"\x10"), b"\x10")
    check("numbers drawn", gfx.cp(42), b"42")


def _console(body):
    # gfx's console drawing on a recording display, as when the launcher has
    # started an app; writes go through pico_utils' screen writer, like print.
    def run(fake, vt):
        gfx.begin()
        gfx.app()
        del fake.calls[:]
        before = list(vt.drawn)
        body(fake, pu._ScreenTerm(vt).write)
        check("nothing reached the terminal", vt.drawn, before)

    with_display(run)


def test_screen_writer_keeps_ctrl_c():
    vt = FakeVt()
    term = pu._ScreenTerm(vt)
    try:
        pu._CONSOLE[0] = None
        check("no poll support, no error", term.ioctl(3, 1), 0)
        con = gfx.Console()
        gfx._FB[0] = FakeDisplay()
        pu._CONSOLE[0] = con

        def stop(buf):
            raise KeyboardInterrupt

        con.write = stop  # a Ctrl+C from USB landing inside the console
        check("the writer still reports bytes", term.write(b"ab"), 2)
        check("kept", pu._INTERRUPTED[0], True)
        buf = bytearray(1)
        check("handed back to input() as the byte", (term.readinto(buf), buf[0]), (1, 3))
        pu._INTERRUPTED[0] = True
        raised = False
        try:
            pu._poll_byte()
        except KeyboardInterrupt:
            raised = True
        check("or raised at the next key read", (raised, pu._INTERRUPTED[0]), (True, False))
    finally:
        pu._CONSOLE[0] = None
        pu._INTERRUPTED[0] = False
        gfx._FB[0] = None


def test_wrap_counts_three_for_folds():
    check("… and € counted as drawn", pu.wrap_text("ab… 5€", 40), ["ab... 5EUR"])


def test_resume_after_end_stays_off():
    def body(fake, vt):
        gfx.begin()
        gfx.end()
        gfx.resume()
        check("no console without a screen", pu._CONSOLE[0], None)

    with_display(body)


def test_console_failure_falls_back():
    class Broken:
        beam = None

        def draw(self, buf):
            return False  # what Console.draw() answers when write() raised

        def waiting(self):
            raise ValueError("bug")

    vt = FakeVt()
    try:
        pu._CONSOLE[0] = Broken()
        term = pu._ScreenTerm(vt)
        check("still reports bytes", term.write(b"ok"), 2)
        check("drawn by the terminal", vt.drawn[-1], "ok")
    finally:
        pu._CONSOLE[0] = None


def test_console_text_and_colours():
    def body(fake, write):
        write(b"Hi")
        check("row 1 band from the edge", fake.calls[0], ("fill_rect", 0, row_y(1), X + 12, 12, pu.BLACK))
        check("row 1 text", fake.calls[1], ("text", b"Hi", X, row_y(1), pu.WHITE))
        del fake.calls[:]
        write(b"\x1b[3;5H\x1b[38;5;14mok\x1b[0m")
        check("row 3 col 5 band", fake.calls[0], ("fill_rect", X + 24, row_y(3), 12, 12, pu.BLACK))
        check("coloured text", fake.calls[1], ("text", b"ok", X + 24, row_y(3), 14))
        del fake.calls[:]
        write(b"\x1b[H" + pu.title_bar("T", status=False).encode())
        check("a title bar spans the screen", fake.calls[0], ("fill_rect", 0, row_y(1), 320, 12, pu.BLUE))
        del fake.calls[:]
        write(b"\x1b[7mR\x1b[27m")
        check("reverse video", fake.calls[0][5], pu.WHITE)

    _console(body)


def test_console_wrap_newline_erase():
    def body(fake, write):
        con = gfx.CON
        write(b"\x1b[2;1H" + b"a" * 60)
        check("wrapped to row 3", (con.row, con.col), (3, 9))
        write(b"\x1b[4;1H" + b"b" * 52 + b"\r\n")
        check("a full row then CR LF: one line down", (con.row, con.col), (5, 1))
        write(b"abc\b\x1b[K")
        check("backspace then erase to the end", fake.calls[-1], ("fill_rect", X + 12, row_y(5), 320 - X - 12, 12, pu.BLACK))
        write(b"\x1b[5D")
        check("moving back past column 1 goes up a row", (con.row, con.col), (4, 50))
        write(b"\x1b[2;3H\x1b[9D")
        check("never into row 1", (con.row, con.col), (2, 1))
        write(b"\x1b[?25l")
        check("?25l hides the console cursor", con.cursor, False)
        write(b"\x1b[?25h")
        check("?25h shows it", con.cursor, True)
        write(b"\x1b[2J")
        check("clear screen", fake.calls[-1], ("fill_rect", 0, 0, 320, 320, pu.BLACK))
        del fake.calls[:]
        write(b"\x1b[H\x1b[J")
        check("home and erase clears the top edge too", fake.calls[-1], ("fill_rect", 0, 0, 320, 320, pu.BLACK))

    _console(body)


def test_console_split_writes():
    def body(fake, write):
        y = row_y(1)
        write(b"\x1b[3")
        write(b"8;5;2mX")
        check("escape split across writes", fake.calls[-1], ("text", b"X", X, y, 2))
        write("è".encode()[:1])
        write("è".encode()[1:] + b"!")
        texts = [c for c in fake.calls if c[0] == "text"]
        check("utf-8 split across writes", texts[-1], ("text", b"\x8a!", X + 6, y, 2))
        write(b"\x1b[38;5;1")  # the inline colour path, split
        write(b"4mY")
        check("colour code split across writes", fake.calls[-1], ("text", b"Y", X + 18, y, 14))
        write(b"\x1b[mZ")
        check("ESC [ m resets", fake.calls[-1], ("text", b"Z", X + 24, y, pu.WHITE))

    _console(body)


def test_console_specials():
    def body(fake, write):
        write(pu.paint("\u2500" * pu.DISPLAY_WIDTH, pu.GREY).encode())
        lines = [c for c in fake.calls if c[0] == "hline"]
        if pu.DISPLAY_WIDTH == 52:  # PicoCalc width: the line spans the screen
            check("separator edge to edge", lines, [("hline", 0, row_y(1) + 5, 320, pu.GREY)])
        del fake.calls[:]
        write(b"\r\n" + pu.bar(0.3, 10).encode())
        rects = [c for c in fake.calls if c[0] == "fill_rect" and c[4] == 8]
        check("bar as two rectangles", [(r[3], r[5]) for r in rects], [(18, pu.GREEN), (42, pu.GREY)])
        del fake.calls[:]
        write("\r\nò".encode())
        check("ò as its code", [c for c in fake.calls if c[0] == "text"], [("text", b"\x95", X, row_y(3), pu.WHITE)])

    _console(body)


def test_console_scroll_and_cursor():
    def body(fake, write):
        con = gfx.CON
        write(b"\x1b[31;1H\n")
        check("still the last row", con.row, pu.CON_ROWS)
        moves = [c for c in fake.calls if c[0] == "move_up"]
        n = pu.CON_ROWS - 2
        check("rows 3-26 up one, row 1 kept", moves, [("move_up", row_y(2) * 160, row_y(3) * 160, n * 12 * 160)])
        check("last row cleared", fake.calls[-1], ("fill_rect", 0, row_y(26), 320, 12, pu.BLACK))
        del fake.calls[:]
        con.waiting()
        y = row_y(26) + 10
        check("cursor under the cell", fake.calls[-1], ("fill_rect", X, y, 5, 2, pu.BWHITE))
        write(b"x")
        check("cursor erased first, each line its own colour", fake.calls[1:3], [("hline", X, y, 5, 0), ("hline", X, y + 1, 5, 0)])

    _console(body)


def test_console_between_header_and_keys():
    # Under a header and over the keys: printing scrolls only what is between.
    def body(fake, write):
        con = gfx.CON
        pu.screen_header("App")
        pu.footer((("q", "back"),))
        check("text starts under the header", (con.row, con.y >= gfx.HEADER_H), (3, True))
        check("the last row is over the keys", row_y(con.bottom) + 12 <= 300, True)
        check("a page and its prompt fit", pu.CON_ROWS - 6 <= con.bottom - con.top + 1, True)
        del fake.calls[:]
        write(b"line\r\n" * 40)
        check("header and keys untouched", [c for c in fake.calls if c[0] == "fill_rect" and (c[2] < 24 or c[2] + c[4] > 300)], [])
        check("the header stays in a scroll", [c[1] >= 24 * 160 for c in fake.calls if c[0] == "move_up"][:1], [True])
        check("a headline at the last row scrolls", con.headline([b"Big", b"words"], pu.BWHITE), True)
        check("and leaves the cursor over the keys", con.row <= con.bottom, True)
        pu.screen_header("App")
        pu.footer((("q", "back"),), (("a", "b"),))
        check("two rows of keys: fewer rows", row_y(con.bottom) + 12 <= 283, True)

    _console(body)


def test_gfx_native_matches_python():
    # On the device gfx uses viper; the Python fallbacks must agree with it.
    plain = "Città ─ █░ ò ù · ≈ ←→ “ok” ✓ x"
    src = plain.encode()
    out = bytearray(len(src) + 8)
    res = gfx._to_codes(src, out, gfx._TABLES, gfx._NKEYS)
    codes = bytes(out[: res & 0xFFFF])
    check("codes", codes, b"Citt\x85 \xc4 \xdb\xb0 \x95 \x97 \xfa \xf7 \x1b\x1a \"ok\" ? x")
    check("same as Python", codes, gfx._codes_py(plain))
    check("flags", res >> 16, gfx.SPECIAL)
    res = gfx._to_codes("… 5€".encode(), out, gfx._TABLES, gfx._NKEYS)
    if gfx.NATIVE:  # the console converts these in Python
        check("several-character folds flagged", bool(res >> 16 & gfx.SLOW), True)
    else:
        check("folds in Python", bytes(out[: res & 0xFFFF]), b"... 5EUR")
    check("kinds", gfx._kinds_of(b"a\xc4\x95", 0, 3, gfx._KINDS), gfx.SPECIAL)
    scans = (gfx._scan(b"ab\x1bc", 0, 4), gfx._scan(b"abc", 0, 3), gfx._scan("à\x1b".encode(), 0, 3))
    check("scan: control index, non-ASCII bit", [(r >> 1, r & 1) for r in scans], [(2, 0), (3, 0), (2, 1)])
    buf = bytearray(range(64))
    gfx._move_up(buf, 8, 24, 32)
    check("move up", bytes(buf[8:40]), bytes(range(24, 56)))


def test_block_rows():
    def body(fake, write):
        pu.block_rows(["\u2588\u2588  \u2588\u2588", "  \u2588\u2588  "], 5, 3, pu.BCYAN)
        rects = [c[1:] for c in fake.calls if c[0] == "fill_rect" and c[5] == pu.BCYAN]
        y = row_y(5)
        want = [(X + 12, y, 12, 12, 14), (X + 36, y, 12, 12, 14), (X + 24, y + 12, 12, 12, 14)]
        check("solid blocks, full row height", rects, want)

    _console(body)
    if sys.implementation.name != "micropython":  # sys.stdout is fixed there
        printed = io.StringIO()
        real = sys.stdout
        sys.stdout = printed
        try:
            pu.block_rows(["\u2588 \u2588"], 5, 3, pu.BCYAN)
        finally:
            sys.stdout = real
        check("printed on the terminal", "\x1b[5;1H\x1b[K  " in printed.getvalue(), True)


def test_console_backspace_and_edge():
    def body(fake, write):
        con = gfx.CON
        write(b"\x1b[3;1H" + b"x" * pu.CON_COLS)
        check("after the last column: a wrap is due", (con.row, con.col), (3, pu.CON_COLS + 1))
        write(b"\b")
        check("backspace from there lands on the last column", con.col, pu.CON_COLS)
        del fake.calls[:]
        n = min(gfx._WIDE + 1, pu.CON_COLS)  # out past the apps' width, still on one row
        write(b"\x1b[4;1H" + b"y" * n)
        check("a black run stops at its last cell", fake.calls[0][3], X + n * 6)
        write(b"\x1b[3;1H\x1b[41m" + b"z" * gfx._WIDE + b"\x1b[0m")
        bars = [c for c in fake.calls if c[0] == "fill_rect" and c[5] == 1]
        check("a coloured run spans the screen", (bars[-1][1], bars[-1][3]), (0, 320))
        # the same with the screen's bytes there, where ASCII goes to row6()
        gfx._RAW[0] = memoryview(bytearray((row_y(1) + 12) * 160))
        try:
            del fake.calls[:]
            write(b"\x1b[1;1H\x1b[41m" + b"z" * pu.CON_COLS + b"\x1b[0m")
        finally:
            gfx._RAW[0] = None
        bars = [c[1:5] for c in fake.calls if c[0] == "fill_rect" and c[5] == 1]
        end = X + pu.CON_COLS * 6
        check("its edges too", bars, [(0, row_y(1), X, 12), (end, row_y(1), 320 - end, 12)])

    _console(body)


def test_pager_gives_the_keys_back():
    def body(fake, write):
        real = pu.read_key
        try:
            for key in ("enter", "q"):
                pu.read_key = lambda timeout_ms=None: key
                pu.screen_header("App")
                pu.footer((("Enter", "result"), ("q", "back")))
                del fake.calls[:]
                pu.paged_lines(["line"] * 5, 2)
                drawn = [c[1] for c in fake.calls if c[0] == "text"]
                check("the pager's keys, then the app's", (b"more" in drawn, drawn[-3:]), (True, [b"result", b"q", b"back"]))
            pu.footer((("a", "b"),), (("q", "back"),))
            bottom = gfx.CON.bottom
            lows = []
            pu.read_key = lambda timeout_ms=None: lows.append(gfx.CON.bottom) or "enter"
            pu.paged_lines(["line"] * 5, 2)
            check("two rows of keys keep their room meanwhile", (lows, gfx.CON.bottom), ([bottom] * 2, bottom))
            write(b"\x1b[2J")
            del fake.calls[:]
            pu.read_key = lambda timeout_ms=None: "enter"
            pu.paged_lines(["line"] * 3, 2)
            drawn = [c[1] for c in fake.calls if c[0] == "text"]
            check("a cleared screen has no keys to give back", (b"stop" in drawn, b"back" in drawn), (True, False))
        finally:
            pu.read_key = real

    _console(body)


run(globals())
