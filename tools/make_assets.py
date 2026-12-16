#!/usr/bin/env python3
"""Make fonts.py, digits.py and icons.py from their sources, on the computer.

    git clone --depth 1 https://github.com/fcambus/spleen
    git clone --depth 1 https://github.com/halfmage/pixelarticons
    python3 -I tools/make_assets.py spleen pixelarticons/svg

Fonts: Spleen (Frederic Cambus, BSD 2-Clause), in the screen's character set
(CP437). Icons: Pixelarticons (Gerrit Halfmann, MIT), 24x24, made of squares,
so they come out exact. The glyphs Spleen's 6x12 lacks (arrows, Greek, double
lines) and the 12x12 icons are drawn here. Licenses: THIRD-PARTY.md.
"""

import os
import re
import sys

VERSION = "2026-12-16.2"

# 24x24 icons: the name in icons.py, the Pixelarticons file
ICONS = (
    ("WIFI", "wifi"),
    ("CHAT", "robot"),
    ("NEWS", "article"),
    ("WEATHER", "cloud-sun"),
    ("NOTES", "notebook"),
    ("CALC", "calculator"),
    ("PIANO", "keyboard-music"),
    ("CLOCK", "clock"),
    ("SYSTEM", "cpu"),
    ("FOLDER", "folder"),
    ("MUSIC", "music"),
    ("APPS", "blocks"),
    ("GAMES", "gamepad"),
    ("CALENDAR", "calendar"),
    ("TRANSFER", "repeat"),
    ("SETTINGS", "sliders-vertical"),
    ("FILE", "file-text"),
    ("SUN", "sun"),
    ("MOON", "moon"),
    ("CLOUD", "cloud"),
    ("CLOUD_MOON", "cloud-moon"),
    ("SNOW", "snowflake"),
    ("STORM", "zap"),
    ("WIND", "wind"),
    ("TROPHY", "trophy"),
    ("POWER", "power"),
    ("PLAY", "play"),
    ("PAUSE", "pause"),
    ("VOLUME", "volume-2"),
    ("BATTERY", "battery-full"),
    ("CHIP", "database"),
    ("LOCK", "lock"),
    ("SERVER", "server"),
    ("HOME", "home"),
    ("LIGHT", "lightbulb"),
    ("GITHUB", "github"),
)

# Drawn here: 24x24 icons Pixelarticons lacks, on the same 2-pixel
# grid (12x12 cells, doubled), and 12x12 status icons (one pixel a cell).
DRAWN = {
    "RAIN": (
        "............",
        "....####....",
        "...#....##..",
        "..#.......#.",
        ".##.......##",
        "#..........#",
        "#..........#",
        ".##########.",
        "............",
        "..#..#..#...",
        ".#..#..#....",
        "............",
    ),
    # the cloud of Pixelarticons' sun and moon behind one, to draw over it in
    # another colour
    "PUFF": (
        "............",
        "............",
        "............",
        "............",
        "............",
        "............",
        "....##......",
        "..##..#.....",
        ".#..#..#....",
        ".#.....#....",
        "..#####.....",
        "............",
    ),
    "FOG": (
        "............",
        "....####....",
        "...#....##..",
        "..#.......#.",
        ".#.........#",
        "............",
        "###########.",
        "............",
        ".###########",
        "............",
        "###########.",
        "............",
    ),
    "SNAKE": (
        "............",
        ".#####......",
        ".#...##.....",
        ".#.#..#.###.",
        ".####.#.#.#.",
        "....#.#.#.#.",
        "....#.###.#.",
        "....#.....#.",
        "....#.###.#.",
        "....###.#.#.",
        "........###.",
        "............",
    ),
    "TETRIS": (
        "............",
        "....###.....",
        "....#.#.....",
        ".####.####..",
        ".#.......#..",
        ".#########..",
        "............",
        ".######.....",
        ".#....###...",
        ".####...#...",
        "....#####...",
        "............",
    ),
    "SHIP": (
        "............",
        ".##.........",
        ".#.##.......",
        ".#...###....",
        "..#.....##..",
        "..#.##....##",
        "..#.##....##",
        "..#.....##..",
        ".#...###....",
        ".#.##.......",
        ".##.........",
        "............",
    ),
}
DRAWN["SPEAKER"] = (
    "............",
    "..########..",
    "..#......#..",
    "..#..##..#..",
    "..#..##..#..",
    "..#......#..",
    "..#.####.#..",
    "..#.#..#.#..",
    "..#.#..#.#..",
    "..#.####.#..",
    "..########..",
    "............",
)
SMALL_ICONS = {
    "S_WIFI": (
        "............",
        "............",
        "...######...",
        ".##......##.",
        "#..........#",
        "...######...",
        "..#......#..",
        "............",
        "....####....",
        "............",
        ".....##.....",
        "............",
    ),
    "S_NOTE": (
        "............",
        "....######..",
        "....######..",
        "....#....#..",
        "....#....#..",
        "....#....#..",
        "....#....#..",
        "..###..###..",
        ".####.####..",
        ".####.####..",
        "..##...##...",
        "............",
    ),
    "S_BOLT": (
        "............",
        "......##....",
        ".....##.....",
        "....##......",
        "...##.......",
        "...######...",
        ".....##.....",
        "....##......",
        "...##.......",
        "...#........",
        "............",
        "............",
    ),
    "S_FOLDER": (
        "............",
        "............",
        ".####.......",
        "#....#####..",
        "#.........#.",
        "#.........#.",
        "#.........#.",
        "#.........#.",
        "#.........#.",
        ".#########..",
        "............",
        "............",
    ),
    "S_FILE": (
        "............",
        ".######.....",
        ".#....##....",
        ".#....###...",
        ".#......#...",
        ".#.####.#...",
        ".#......#...",
        ".#.####.#...",
        ".#......#...",
        ".########...",
        "............",
        "............",
    ),
    "S_CODE": (
        "............",
        "............",
        "...#....#...",
        "..#......#..",
        ".#........#.",
        "#..........#",
        ".#........#.",
        "..#......#..",
        "...#....#...",
        "............",
        "............",
        "............",
    ),
    "S_BOX": (
        "............",
        ".#########..",
        ".#.......#..",
        ".#.......#..",
        ".#.......#..",
        ".#.......#..",
        ".#.......#..",
        ".#.......#..",
        ".#.......#..",
        ".#########..",
        "............",
        "............",
    ),
    "S_DONE": (
        "............",
        ".#########..",
        ".#########..",
        ".#######.#..",
        ".######..#..",
        ".#.###..##..",
        ".#..#..###..",
        ".##...####..",
        ".###.#####..",
        ".#########..",
        "............",
        "............",
    ),
    "S_CHECK": (
        "............",
        "............",
        "..........#.",
        ".........##.",
        "........##..",
        ".#.....##...",
        ".##...##....",
        "..##.##.....",
        "...###......",
        "....#.......",
        "............",
        "............",
    ),
}

# CP437 codes whose Unicode characters Spleen's 6x12 lacks: 5 columns, drawn
# from row `top` of the 12 (capitals go from row 2 to row 8).
GLYPHS = {
    0x10: (2, "#....", "##...", "###..", "####.", "###..", "##...", "#...."),
    0x11: (2, "....#", "...##", "..###", ".####", "..###", "...##", "....#"),
    0x12: (2, "..#..", ".###.", "#.#.#", "..#..", "#.#.#", ".###.", "..#.."),
    0x13: (2, ".#.#.", ".#.#.", ".#.#.", ".#.#.", ".....", ".....", ".#.#."),
    0x16: (6, "#####", "#####", "#####"),
    0x17: (2, "..#..", ".###.", "#.#.#", "#.#.#", ".###.", "..#..", "#####"),
    0x18: (2, "..#..", ".###.", "#.#.#", "..#..", "..#..", "..#..", "..#.."),
    0x19: (2, "..#..", "..#..", "..#..", "..#..", "#.#.#", ".###.", "..#.."),
    0x1A: (3, "..#..", "...#.", "#####", "...#.", "..#.."),
    0x1B: (3, "..#..", ".#...", "#####", ".#...", "..#.."),
    0x1C: (4, "#....", "#....", "#....", "#####"),
    0x1D: (3, ".#.#.", "#...#", "#####", "#...#", ".#.#."),
    0x1E: (4, "..#..", "..#..", ".###.", ".###.", "#####"),
    0x1F: (4, "#####", ".###.", ".###.", "..#..", "..#.."),
    0x9E: (2, "##...", "#.#..", "##.#.", "#.###", "#..#.", "#..#.", "#..##"),
    0x9F: (2, "..##.", ".#...", ".#...", "####.", ".#...", ".#...", ".#...", ".#...", "#...."),
    0xA9: (5, "#####", "#....", "#...."),
    0xE0: (4, ".##.#", "#..#.", "#..#.", "#..#.", ".##.#"),
    0xE2: (2, "#####", "#...#", "#....", "#....", "#....", "#....", "#...."),
    0xE3: (4, "#####", ".#.#.", ".#.#.", ".#.#.", ".#..#"),
    0xE4: (2, "#####", "#....", ".#...", "..#..", ".#...", "#....", "#####"),
    0xE5: (4, ".####", "#..#.", "#..#.", "#..#.", ".##.."),
    0xE7: (4, "#####", "..#..", "..#..", "..#..", "...##"),
    0xE8: (2, "..#..", ".###.", "#.#.#", "#.#.#", "#.#.#", ".###.", "..#.."),
    0xE9: (2, ".###.", "#...#", "#...#", "#####", "#...#", "#...#", ".###."),
    0xEA: (2, ".###.", "#...#", "#...#", "#...#", ".#.#.", ".#.#.", "##.##"),
    0xEB: (2, "..##.", ".#...", "..#..", ".###.", "#...#", "#...#", ".###."),
    0xEC: (4, ".#.#.", "#.#.#", "#.#.#", ".#.#."),
    0xED: (3, "....#", ".###.", "#.#.#", "#.#.#", ".###.", "#...."),
    0xEE: (4, ".###.", "#....", ".##..", "#....", ".###."),
    0xEF: (3, ".###.", "#...#", "#...#", "#...#", "#...#", "#...#"),
    0xF0: (3, "#####", ".....", "#####", ".....", "#####"),
    0xF2: (2, "##...", "..##.", "....#", "..##.", "##...", ".....", "#####"),
    0xF3: (2, "...##", ".##..", "#....", ".##..", "...##", ".....", "#####"),
    0xF4: (1, "...#.", "..#.#", "..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    0xF5: (0, "..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "..#..", "#.#..", ".#..."),
    0xF7: (3, ".#..#", "#.##.", ".....", ".#..#", "#.##."),
    0xF9: (5, ".##..", ".##.."),
    0xFB: (2, "...##", "...#.", "...#.", "...#.", "#..#.", ".#.#.", "..#.."),
    0xFC: (2, "##...", "#.#..", "#.#..", "#.#.."),
    0xFE: (4, ".###.", ".###.", ".###.", ".###."),
}

# Box-drawing codes by their arms: up, down, left, right (0 none, 1 single,
# 2 double), for those the 6x12 lacks.
BOXES = {
    0xB5: (1, 1, 2, 0), 0xB6: (2, 2, 1, 0), 0xB7: (0, 2, 1, 0), 0xB8: (0, 1, 2, 0),
    0xB9: (2, 2, 2, 0), 0xBA: (2, 2, 0, 0), 0xBB: (0, 2, 2, 0), 0xBC: (2, 0, 2, 0),
    0xBD: (2, 0, 1, 0), 0xBE: (1, 0, 2, 0), 0xC6: (1, 1, 0, 2), 0xC7: (2, 2, 0, 1),
    0xC8: (2, 0, 0, 2), 0xC9: (0, 2, 0, 2), 0xCA: (2, 0, 2, 2), 0xCB: (0, 2, 2, 2),
    0xCC: (2, 2, 0, 2), 0xCD: (0, 0, 2, 2), 0xCE: (2, 2, 2, 2), 0xCF: (1, 0, 2, 2),
    0xD0: (2, 0, 1, 1), 0xD1: (0, 1, 2, 2), 0xD2: (0, 2, 1, 1), 0xD3: (2, 0, 0, 1),
    0xD4: (1, 0, 0, 2), 0xD5: (0, 1, 0, 2), 0xD6: (0, 2, 0, 1), 0xD7: (2, 2, 1, 1),
    0xD8: (1, 1, 2, 2),
}  # fmt: skip


def read_bdf(path):
    """{encoding: [a row of bits, each H]}, width, height."""
    glyphs = {}
    width = height = left = bottom = code = 0
    box = (0, 0, 0, 0)
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = iter(f.read().splitlines())
    for line in lines:
        words = line.split()
        if not words:
            continue
        if words[0] == "FONTBOUNDINGBOX":
            width, height, left, bottom = (int(w) for w in words[1:5])
        elif words[0] == "ENCODING":
            code = int(words[1])
        elif words[0] == "BBX":
            box = tuple(int(w) for w in words[1:5])
        elif words[0] == "BITMAP":
            w, h, x, y = box
            rows = [0] * height
            top = height + bottom - (y + h)
            for i in range(h):
                digits = next(lines).strip()
                bits = int(digits, 16) >> (len(digits) * 4 - w)
                if 0 <= top + i < height:
                    rows[top + i] = bits << (width - w - (x - left))
            glyphs[code] = rows
    return glyphs, width, height


def pack(rows, width):
    size = (width + 7) // 8
    return b"".join((row << (size * 8 - width)).to_bytes(size, "big") for row in rows)


def art_rows(art, scale=1):
    rows = []
    for line in art:
        bits = int("".join(("1" if ch == "#" else "0") * scale for ch in line), 2)
        rows += [bits] * scale
    return rows


def box_rows(arms):
    up, down, left, right = arms
    grid = [[0] * 6 for _ in range(12)]
    for count, rows in ((up, range(0, 7)), (down, range(5, 12))):
        for y in rows:
            for x in {0: (), 1: (2,), 2: (1, 3)}[count]:
                grid[y][x] = 1
    for count, cols in ((left, range(0, 3)), (right, range(2, 6))):
        for x in cols:
            for y in {0: (), 1: (5,), 2: (4, 6)}[count]:
                grid[y][x] = 1
    return [int("".join(str(v) for v in row), 2) for row in grid]


def cp437(code):
    if code < 0x20:
        return "\0☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼"[code]
    return bytes((code,)).decode("cp437")


def small_font(spleen):
    """Spleen 6x12 for the codes 0x10-0xFF, the glyphs above in the gaps."""
    glyphs, width, height = read_bdf(spleen + "/spleen-6x12.bdf")
    assert (width, height) == (6, 12)
    data = b""
    for code in range(0x10, 0x100):
        rows = glyphs.get(ord(cp437(code)))
        if code in GLYPHS:
            top, art = GLYPHS[code][0], GLYPHS[code][1:]
            rows = [0] * top + [bits << 1 for bits in art_rows(art)]
            rows += [0] * (12 - len(rows))
        elif code in BOXES:
            rows = box_rows(BOXES[code])
        elif rows is None:
            if not 0xB0 <= code <= 0xDF:  # blocks and shades: gfx draws them
                raise SystemExit("no glyph for 0x{:02X} {}".format(code, cp437(code)))
            rows = [0] * 12
        data += pack(rows, 6)
    return data


def title_font(spleen):
    glyphs, width, height = read_bdf(spleen + "/cp437/spleen-8x16-ibm-437.bdf")
    assert (width, height) == (8, 16)
    return b"".join(pack(glyphs[code], 8) for code in range(0x20, 0xB0))


def digit_font(spleen, name, chars):
    glyphs, width, height = read_bdf("{}/spleen-{}.bdf".format(spleen, name))
    return width, height, b"".join(pack(glyphs[ord(ch)], width) for ch in chars)


def svg_rows(path, size=24):
    """The rows of an icon made of axis-aligned shapes: its pixels' centres
    against the paths (non-zero winding)."""
    with open(path, encoding="utf-8") as f:
        svg = f.read()
    shapes = []
    for tag in re.findall(r"<path[^>]*>", svg):
        shapes += outlines(re.search(r'\sd="([^"]+)"', tag).group(1))
    rows = []
    for y in range(size):
        bits = 0
        for x in range(size):
            winding = 0
            for points in shapes:
                for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
                    if (y0 <= y + 0.5) != (y1 <= y + 0.5):
                        if x0 + (y + 0.5 - y0) * (x1 - x0) / (y1 - y0) > x + 0.5:
                            winding += 1 if y1 > y0 else -1
            bits = bits << 1 | (1 if winding else 0)
        rows.append(bits)
    return rows


def outlines(path):
    if re.search(r"[CcSsQqTtAa]", path):
        raise SystemExit("curves: not a pixel icon")
    words = re.findall(r"[MmLlHhVvZz]|-?\d*\.?\d+", path)
    shapes, points = [], []
    x = y = start_x = start_y = 0.0
    command = ""
    i = 0
    while i < len(words):
        if words[i].isalpha():
            command = words[i]
            i += 1
            if command in "Zz":
                if points:
                    shapes.append(points)
                points = []
                x, y = start_x, start_y
                continue
        relative = command.islower()
        kind = command.upper()
        if kind in "ML":
            nx, ny = float(words[i]), float(words[i + 1])
            i += 2
            x, y = (x + nx, y + ny) if relative else (nx, ny)
        elif kind == "H":
            x = float(words[i]) + (x if relative else 0)
            i += 1
        else:
            y = float(words[i]) + (y if relative else 0)
            i += 1
        if kind == "M":
            if points:
                shapes.append(points)
            start_x, start_y = x, y
            points = []
            command = "l" if relative else "L"
        elif not points:
            points = [(start_x, start_y)]
        points.append((x, y))
    if points:
        shapes.append(points)
    return shapes


def literal(name, data):
    lines = ["{} = (".format(name)]
    for i in range(0, len(data), 24):
        lines.append('    b"' + "".join("\\x{:02x}".format(b) for b in data[i : i + 24]) + '"')
    lines.append(")")
    return "\n".join(lines)


STANDARD = '''

def ver():
    print("{name}:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- {name}: {about} --")


def h():
    return help()
'''


def write(name, doc, body, about):
    text = '"""{}\nMade by tools/make_assets.py: change that, not this file."""\n\nMODULE_VERSION = "{}"\n\n{}\n'.format(
        doc, VERSION, body
    )
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", name + ".py"), "w", encoding="utf-8") as f:
        f.write(text + STANDARD.format(name=name, about=about))
    print(name + ".py", len(text))


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    spleen, svgs = sys.argv[1:3]
    write(
        "fonts",
        "The text fonts: Spleen (c) 2018-2026 Frederic Cambus, BSD 2-Clause (THIRD-PARTY.md).",
        "# (width, height, first code, data): codes are CP437, as gfx.cp() makes them\n"
        + literal("_SMALL", small_font(spleen))
        + "\n"
        + literal("_TITLE", title_font(spleen))
        + "\nSMALL = (6, 12, 0x10, _SMALL)\nTITLE = (8, 16, 0x20, _TITLE)",
        "6x12 and 8x16 text",
    )
    mid_chars = "0123456789:.,-+%/°"
    big_chars = "0123456789:"
    mid = digit_font(spleen, "16x32", mid_chars)
    big = digit_font(spleen, "32x64", big_chars)
    write(
        "digits",
        "Big digits: Spleen (c) 2018-2026 Frederic Cambus, BSD 2-Clause (THIRD-PARTY.md).",
        "# (width, height, the characters it has, data), for gfx.digits()\n"
        + literal("_MID", mid[2])
        + "\n"
        + literal("_BIG", big[2])
        + '\nMID = (16, 32, "{}", _MID)\nBIG = (32, 64, "{}", _BIG)'.format(mid_chars.replace("°", "\\xb0"), big_chars),
        "16x32 and 32x64 digits",
    )
    names, data = [], b""
    for name, svg in ICONS:
        names.append(name)
        data += pack(svg_rows("{}/{}.svg".format(svgs, svg)), 24)
    for name, art in DRAWN.items():
        names.append(name)
        data += pack(art_rows(art, 2), 24)
    small = b"".join(pack(art_rows(art), 12) for art in SMALL_ICONS.values())
    body = "# gfx.icon(index, x, y, colour): 24x24\n"
    body += "\n".join("{} = {}".format(name, i) for i, name in enumerate(names))
    body += "\n# gfx.small_icon(): 12x12\n"
    body += "\n".join("{} = {}".format(name, i) for i, name in enumerate(SMALL_ICONS))
    body += "\n" + literal("_DATA", data) + "\n" + literal("_SMALL", small)
    body += "\nICONS = (24, 24, 0, _DATA)\nSMALL = (12, 12, 0, _SMALL)"
    write(
        "icons",
        "Icons: Pixelarticons (c) 2019 Gerrit Halfmann, MIT (THIRD-PARTY.md), and the toolkit's own.",
        body,
        "24x24 and 12x12 icons",
    )


if __name__ == "__main__":
    main()
