try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for the reader: the lines of a list and of a file of any size, up
# and down, the place kept, the keys.
# Run from the repo root with either interpreter:
#   python3 tests/test_reader.py
#   micropython tests/test_reader.py

import reader

BOOK = HERE + "/_tmp_book.txt"
# an accented paragraph longer than a piece, short lines, CR LF, a tab, a run
# with no space
TEXT = "La città è già lì, perché no? " * 90 + "\n\n  indented\tline\r\n" + "x" * 130 + "\n" + "fine\n" * 30 + "no newline at the end"


def _book(text=TEXT):
    with open(BOOK, "wb") as f:
        f.write(text.encode() if isinstance(text, str) else text)


def _forward(source, rows):
    lines, starts, pos = [], [0], 0
    while pos < source.end:
        got, after = source.page(pos, rows)
        lines += got
        starts += after
        pos = after[-1]
    return lines, starts


def test_lines():
    source = reader.Lines(["a", "b", "c"])
    check("page", source.page(1, 5), (["b", "c"], [2, 3]))
    check("back", (source.back(3, 2), source.back(1, 9)), (1, 0))
    check("nothing to read", reader.Lines([]).page(0, 5)[0], ["(empty)"])


def test_split():
    check("at words", reader.split(b"aaa bbb cc", 7), [("aaa bbb", 8), ("cc", 10)])
    check("a full row", reader.split(b"aaa bbbb", 8), [("aaa bbbb", 8)])
    check("a long word cut", reader.split(b"abcdefgh i", 5), [("abcde", 5), ("fgh i", 10)])
    check("code cut at the width", reader.split(b"    ab cd\n\nx", 6, False), [("    ab", 6), (" cd", 10), ("", 11), ("x", 12)])
    check("crlf", reader.split(b"a\r\nb\r\n", 9), [("a", 3), ("b", 6)])
    check("latin-1 as ?", reader.split(b"caff\xe8 latte", 5), [("caff?", 6), ("latte", 11)])
    check("a full row, then the paragraph's last space", reader.split(b"aaa bbbb \ncc ", 8), [("aaa bbbb", 10), ("cc", 13)])
    check("code keeps its spaces, on a row of their own", reader.split(b"abcdefgh ", 8, False), [("abcdefgh", 8), (" ", 9)])
    check("bytes, not characters", reader.split("è è è".encode(), 3), [("è è", 6), ("è", 8)])


def test_file_both_ways():
    _book()
    source = reader.File(BOOK)
    try:
        for rows in (1, 7, 22):
            lines, starts = _forward(source, rows)
            got = "".join(lines).replace(" ", "")
            want = TEXT.replace("\r", "").replace("\n", "").replace("\t", "").replace(" ", "")
            check("all the text, {} at a time".format(rows), got == want, True)
            check("no line too wide", max([len(line) for line in lines]) <= reader.DISPLAY_WIDTH, True)
        bad = 0
        for i in range(0, len(starts), 5):
            for count in (1, 5, 22):
                if source.back(starts[i], count) != starts[max(0, i - count)]:
                    bad += 1
        check("back to where the lines began", bad, 0)
        at = source.find("NO NEWLINE", 0)
        check("find, capitals or not", source.page(at, 1)[0], ["no newline at the end"])
        check("find: none", source.find("zebra", 0), None)
    finally:
        source.close()
        rm_tmp(BOOK)


def test_file_odd_ones():
    _book("")
    source = reader.File(BOOK)
    check("empty file", (source.end, source.page(0, 5)), (0, ([], [])))
    source.close()
    _book(b"\x80" * 5000)  # no newline, no space, no character whole
    source = reader.File(BOOK)
    lines, starts = _forward(source, 22)
    check("junk ends", (len("".join(lines)), starts[-1]), (5000, 5000))
    pos = source.end
    for _ in range(500):
        if pos == 0:
            break
        pos = source.back(pos, 10)
    check("and back to the start", pos, 0)
    source.close()
    _book("a\x1b[2Jb\n")
    source = reader.File(BOOK)
    check("control characters dropped", source.page(0, 1)[0], ["a[2Jb"])
    source.close()
    rm_tmp(BOOK)


def _show(source, data, pos=0, keys=()):
    # show() with some keys pressed: what it returns
    saved = swap(reader, {"print": lambda *args, **kw: None, "_screen_header": lambda *args: None, "_footer": lambda *args: None, "_poll_key": lambda: None})
    saved_pu = swap(pu, {"print": lambda *args, **kw: None})
    try:
        keys_from(data)
        return reader.show("T", source, keys, pos)
    finally:
        pu._key_byte = REAL_KEY_BYTE
        unswap(pu, saved_pu)
        unswap(reader, saved)


def test_keys():
    rows = reader.PAGE_LINES
    source = reader.Lines([str(i) for i in range(rows * 5)])
    last = rows * 4
    check("a page and a line", _show(source, b" \x1b[Bq"), ("q", rows + 1))
    check("up a line, a page", _show(source, b"  \x1b[Abq"), ("q", rows - 1))
    check("the end is a full page", _show(source, b"\x1b[F q"), ("q", last))
    check("home", _show(source, b"  \x1b[Hq"), ("q", 0))
    check("tenths", _show(source, b"5q"), ("q", rows * 5 // 2))
    check("opened past the end", _show(source, b"q", 999), ("q", last))
    check("a key of the caller's", _show(source, b" f", 0, (("f", "full"),)), ("f", rows))
    check("shorter than a page", _show(reader.Lines(["a"]), b" \x1b[Bq"), ("q", 0))


def test_a_line_at_a_time():
    # the page moved by one line is the page read there
    _book()
    source = reader.File(BOOK)
    pages = []

    class Page(reader._Page):
        def show(self, source, pos, lines, note):
            pages.append((pos, lines))

    saved = swap(reader, {"_Page": Page})
    try:
        for data in (b"\x1b[B" * 70 + b"\x1b[A" * 70 + b"q", b"\x1b[F" + b"\x1b[A" * 30 + b"\x1b[B" * 40 + b"q"):
            _show(source, data)
        bad = [pos for pos, lines in pages if lines != source.page(pos, reader.PAGE_LINES)[0]]
        check("the same lines", (len(pages) > 150, bad), (True, []))
    finally:
        unswap(reader, saved)
        source.close()
        rm_tmp(BOOK)


def test_find_key():
    _book()
    source = reader.File(BOOK)
    try:
        key, pos = _show(source, b"/fine\rq")
        check("found", source.page(pos, 1)[0], ["fine"])
        check("again", _show(source, b"/\rq", pos)[1] > pos, True)
        check("not found: it stays", _show(source, b"/zebra\rq", pos)[1], pos)
    finally:
        source.close()
        rm_tmp(BOOK)


def test_place():
    _book(TEXT * 4)
    saved = swap(reader, {"PLACES_FILE": TMP})
    try:
        rm_tmp(TMP)
        source = reader.File(BOOK)
        source.path = "/sd/books/a.txt"
        starts = _forward(source, 22)[1]
        source.keep(0)
        check("the start is not worth a write", pu.load_json(TMP), None)
        source.keep(starts[50])
        check("kept", (pu.load_json(TMP), source.place()), ({"/sd/books/a.txt": starts[50]}, starts[50]))
        source.keep(starts[60], False)
        check("not at every page", source.place(), starts[50])
        source.path = "/notes.txt"
        check("only for the card", source.place(), 0)
        pu.save_json(TMP, dict(("/sd/{}".format(i), i + 1) for i in range(60)))
        source.path = "/sd/books/b.txt"
        source.keep(starts[9])
        places = pu.load_json(TMP)
        check("not for ever", (len(places), places["/sd/books/b.txt"]), (reader.PLACES_MAX, starts[9]))
        source.keep(starts[12])
        check("another place in one of them: the others stay", len(pu.load_json(TMP)), reader.PLACES_MAX)
        pu.save_json(TMP, {"/sd/books/b.txt": "x"})
        check("a bad place", source.place(), 0)
        source.close()
    finally:
        unswap(reader, saved)
        rm_tmp(TMP)
        rm_tmp(BOOK)


# ── tools/to_text.py: the computer's side of a book ─

_PAGES = {
    "table": (b"<p>Names</p><table><tr><td>Rossi</td><td>42</td><th>Roma</th></tr></table>", "Names\n\nRossi 42 Roma\n"),
    # Latin-1 as browsers read it: with Windows' quotes
    "latin": (b'<html><head><meta http-equiv=Content-Type content="text/html; charset=iso-8859-1"></head><body><p>La citt\xe0 \x93perch\xe9\x94</p></body>', "La citt\u00e0 \u201cperch\u00e9\u201d\n"),
    "greek": (b'<?xml version="1.0" encoding="iso-8859-7"?><html><body><p>\xe1\xe2\xe3</p></body></html>', "\u03b1\u03b2\u03b3\n"),
    "not_utf16": (b"<meta charset=utf-16><p>citt\xc3\xa0</p>", "citt\u00e0\n"),
    # the mark at the start is right, not the tag left from before
    "marked": (b'\xef\xbb\xbf<meta charset="iso-8859-1"><p>La citt\xc3\xa0</p>', "La citt\u00e0\n"),
    "undeclared": (b"<p>La citt\xe0</p>", "La citt\u00e0\n"),
    "unknown": (b"<meta charset=x-none><p>La citt\xc3\xa0</p>", "La citt\u00e0\n"),
    # one bad byte costs one character, not every accent
    "broken": (b'<meta charset="UTF-8"><p>citt\xc3\xa0 \xff perch\xc3\xa9</p>', "citt\u00e0 \ufffd perch\u00e9\n"),
    "no_end_of_head": (b"<html><head><title>T</title><style>p{}</style><body><p>Text</p></body></html>", "Text\n"),
    "no_body_tag": (b"<html><head><title>T</title><h1>One</h1><p>Text", "ONE\n\nText\n"),
}


def test_pages_to_text():
    try:
        import subprocess
        import zipfile
    except ImportError:  # MicroPython: the tool runs on a computer
        return
    folder = HERE + "/_tmp_pages"
    rm_tree(folder) if "_tmp_pages" in os.listdir(HERE) else None
    os.mkdir(folder)
    try:
        for name in _PAGES:
            with open(folder + "/" + name + ".html", "wb") as f:
                f.write(_PAGES[name][0])
        with zipfile.ZipFile(folder + "/book.epub", "w") as book:
            book.writestr("META-INF/container.xml", '<container><rootfile full-path="b/book.opf"/></container>')
            book.writestr("b/book.opf", '<p xmlns="o"><item id="a" href="a.xhtml"/><itemref idref="a"/></p>')
            book.writestr("b/a.xhtml", b"<html><head><title>T</title></head><body><p>citt\xc3\xa0 \xff</p></body></html>")
        files = [folder + "/" + name for name in sorted(os.listdir(folder))]
        done = subprocess.run([sys.executable, HERE + "/../tools/to_text.py"] + files, capture_output=True)
        check("no file refused", done.stderr.decode(), "")
        want = dict([(name, _PAGES[name][1]) for name in _PAGES])
        want["book"] = "citt\u00e0 \ufffd\n"
        for name in sorted(want):
            try:
                with open(folder + "/" + name + ".txt", encoding="utf-8") as f:
                    got = f.read()
            except OSError:
                got = None
            check("page " + name, got, want[name])
    finally:
        rm_tree(folder)


run(globals())
