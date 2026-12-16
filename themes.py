"""The screen's 16 colours, as themes. Every app draws with the palette's
numbers, so a theme recolours the whole toolkit at once, games included."""

import sys

MODULE_VERSION = "2026-12-16.1"

# Roles, whatever the theme: 0 background, 7 text, 8 secondary text and
# borders, 15 titles, 4 panels (header, cards), 14 the accent (selection),
# 11 keys and warnings, 9 errors and holidays, 10 fine, 12 and 13 two more
# accents. 1-6 are the darker shade of 9-14: the games shade with them.
THEMES = (
    ("Ink", "0A0E1A 8E2F45 2A7A58 B4702A 1C2842 66449A 1E6E84 CBD5E8 7686A4 FF6B7E 78E0A0 FFCF70 70A8FF C69CFF 56DCE4 F8FAFF"),
    ("Nord", "242933 8A4650 5F7A54 A8754A 363F50 7A5C78 4C7A88 D8DEE9 8592A8 D8707C A3BE8C EBCB8B 81A1C1 C79AC0 88C0D0 F4F7FB"),
    ("Sunset", "170F22 8C2A50 2F7A70 B85C2C 33204A 7A3A8E 8A4A78 EAD8E8 9A82A8 FF6280 7AE0B0 FFC857 8C9CFF E08CFF FF9466 FFF6F0"),
    ("Forest", "0C1410 8A3A32 2E6E3E 9A7428 1C2E24 5E4C80 2E7058 CFE0D0 7C9684 F07864 8CDC78 F0D070 78B4D8 BC9CE0 74DCA8 F6FCF4"),
    ("Amber", "120A02 7A2E08 7A5008 9A5C00 2E1C08 6E3A10 8A5400 F0B050 A07030 FF7838 E0B040 FFE08C D09040 E89858 FFB000 FFF0D0"),
    ("Phosphor", "020C06 1E6A30 1A7034 3A8A3C 0C2818 1E5E40 187048 7CE89C 3E9058 B0F070 60F090 D0FFB0 58C890 90E0B0 40FF80 E0FFE8"),
    ("Paper", "F4F0E6 D89098 98C0A0 DCB888 E0D8C6 C0A8D0 98C4C8 3C3A38 847C70 B83040 2A7A48 985800 2858A8 7840A0 0E6E80 14120F"),
    ("Classic", "000000 800000 008000 808000 000080 800080 008080 C0C0C0 808080 FF0000 00FF00 FFFF00 0000FF FF00FF 00FFFF FFFFFF"),
)
DEFAULT = "Ink"


def names():
    return [name for name, _ in THEMES]


def colors(name):
    """The 16 colours of a theme as bytes for setLUT(): RGB565, high byte
    first, in a 64-byte buffer (see apply())."""
    table = THEMES[0][1]
    for known, values in THEMES:
        if known == name:
            table = values
    out = bytearray(64)
    for i, value in enumerate(table.split(" ")):
        rgb = int(value, 16)
        color = (rgb >> 19 & 31) << 11 | (rgb >> 10 & 63) << 5 | (rgb >> 3 & 31)
        out[2 * i] = color >> 8
        out[2 * i + 1] = color & 255
    return out


def apply(name):
    """Load a theme's colours: what is on the screen changes with them. True
    if loaded; the current colours stay without the PicoCalc's display."""
    display = sys.modules.get("picocalcdisplay")
    if display is None:
        try:
            import picocalcdisplay as display
        except ImportError:
            return False
    # Firmware bug: setLUT() copies twice its buffer's length in bytes. 32
    # bytes of a 64-byte buffer: entries 0-31, and entries 16-31 are unused.
    display.setLUT(memoryview(colors(name))[:32])
    return True


# ── standard ────────────────────────────────────


def ver():
    print("themes:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Themes --")
    print("names()      " + ", ".join(names()[:4]) + "...")
    print("apply(name)  Load one (Settings keeps it)")


def h():
    return help()
