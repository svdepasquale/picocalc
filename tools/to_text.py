#!/usr/bin/env python3
"""Turn EPUB books (and HTML pages) into plain text for the PicoCalc's reader.

    tools/to_text.py book.epub [more...]    ->  book.txt next to each file

Then put the .txt files on the card (Files, t) and open them from Files: the
reader keeps your place. Paragraphs stay whole, one a line: the PicoCalc
wraps them. A book with copy protection can't be read and is said so. Only
Python's own library.
"""

import codecs
import html.parser
import posixpath
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

BLOCKS = {"p", "div", "li", "blockquote", "tr", "section", "article", "figcaption", "dt", "dd", "pre"}
TITLES = {"h1", "h2", "h3", "h4", "h5", "h6"}
# not "head": its </head> may be left out, and what text it has is in these
SKIP = {"script", "style", "title", "svg", "rt"}


class Page(html.parser.HTMLParser):
    """The text of one page: self.lines, one paragraph each."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []
        self.words = []
        self.skip = 0

    def flush(self, title=False):
        text = " ".join("".join(self.words).split())
        self.words = []
        if text:
            self.lines += ["", text.upper() if title else text, ""] if title else [text, ""]

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        elif tag in BLOCKS or tag in TITLES:
            self.flush()
            if tag == "li":
                self.words.append("- ")
        elif tag in ("br", "hr"):
            self.flush()
        elif tag in ("td", "th"):
            self.words.append(" ")

    def handle_startendtag(self, tag, attrs):
        if tag in ("br", "hr"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in BLOCKS or tag in TITLES:
            self.flush(tag in TITLES)

    def handle_data(self, data):
        if not self.skip:
            self.words.append(data)


def page_lines(text):
    page = Page()
    page.feed(text)
    page.flush()
    return page.lines


def decode(data):
    """An HTML file in UTF-8 if it starts with its mark, else in the encoding it
    declares, else in UTF-8, or in Windows' Latin-1 when it is not that."""
    if data.startswith(codecs.BOM_UTF8):  # wins over the tag, as in browsers
        return data.decode("utf-8-sig", "replace")
    declared = re.search(rb"""<(?:meta[^>]*charset|\?xml[^>]*encoding)\s*=\s*["']?\s*([\w.:-]+)""", data[:1024], re.I)
    if declared:
        try:
            name = codecs.lookup(declared.group(1).decode()).name
            if name in ("iso8859-1", "ascii"):  # as browsers do
                name = "cp1252"
            elif name.startswith("utf-16"):  # not if the words above were read
                name = "utf-8"
            return data.decode(name, "replace")
        except (LookupError, UnicodeError):  # none that Python knows
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def epub_lines(path):
    """The book's pages in reading order."""
    with zipfile.ZipFile(path) as book:
        names = set(book.namelist())
        if "META-INF/encryption.xml" in names and b"font" not in book.read("META-INF/encryption.xml").lower():
            raise ValueError("copy protected")
        container = ET.fromstring(book.read("META-INF/container.xml"))
        root = next(e.get("full-path") for e in container.iter() if e.tag.endswith("rootfile"))
        package = ET.fromstring(book.read(root))
        items = {e.get("id"): e.get("href") for e in package.iter() if e.tag.endswith("}item")}
        lines = []
        for ref in (e.get("idref") for e in package.iter() if e.tag.endswith("}itemref")):
            href = urllib.parse.unquote(items.get(ref, "").split("#")[0])
            name = posixpath.normpath(posixpath.join(posixpath.dirname(root), href))
            if name in names:
                lines += page_lines(book.read(name).decode("utf-8", "replace"))
        return lines


def squeeze(lines):
    """At most one empty line in a row, none at the start."""
    out = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    failed = False
    for arg in sys.argv[1:]:
        path = Path(arg)
        out = path.with_suffix(".txt")
        try:
            if out.exists():
                raise ValueError("there is already a " + out.name)
            lines = epub_lines(path) if path.suffix.lower() == ".epub" else page_lines(decode(path.read_bytes()))
            text = "\n".join(squeeze(lines)).strip() + "\n"
            if len(text) < 2:
                raise ValueError("no text in it")
            out.write_text(text, encoding="utf-8")
            print("{} ({} KB)".format(out, out.stat().st_size // 1024))
        except (OSError, ValueError, KeyError, StopIteration, zipfile.BadZipFile, ET.ParseError) as error:
            print("{}: {}".format(path, error or type(error).__name__), file=sys.stderr)
            failed = True
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
