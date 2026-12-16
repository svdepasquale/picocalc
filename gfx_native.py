"""Native-code (viper) helpers for gfx: draw text and icons, find control bytes,
turn UTF-8 into the font's CP437 codes, move framebuffer rows. gfx imports
this in a try and falls back to Python where viper is missing (CPython, the
unix port on arm64)."""

import micropython

MODULE_VERSION = "2026-12-16.1"

# Flags in the high half of to_codes()' result.
SPECIAL = 1  # box/block codes, drawn as lines and rectangles
SLOW = 2  # a character that folds to several (…, €): convert in Python


@micropython.viper
def row6(fb, codes, font, q):
    # One console row of text: 6x12 glyphs (codes 0x10-0xFF) with their
    # background, at an even x, so each glyph line is three whole bytes.
    # q (int32): the first byte's offset in fb, how many codes, then the byte
    # for two background pixels, background + text, text + background, two
    # text pixels. 25 full rows in 13.7 ms (measured 2026-12-16), as fast as
    # the firmware's 6x8 text() over a fill_rect().
    p = ptr8(fb)
    s = ptr8(codes)
    f = ptr8(font)
    a = ptr32(q)
    at = a[0]
    n = a[1]
    i = 0
    while i < n:
        c = s[i]
        if c < 16:
            c = 32
        g = (c - 16) * 12
        end = g + 12
        d = at + i * 3
        while g < end:
            r = f[g]
            p[d] = a[2 + (r >> 6)]
            p[d + 1] = a[2 + ((r >> 4) & 3)]
            p[d + 2] = a[2 + ((r >> 2) & 3)]
            g += 1
            d += 160
        i += 1


@micropython.viper
def glyphs(fb, codes, font, q):
    # Glyphs of any size (text, digits, icons) at any x, y, `scale` times
    # bigger. q (int32): x, y, colour, background (-1: none), width, height,
    # first code, how many glyphs the font has, scale, how many codes. What
    # would fall outside the 320x320 screen is not drawn; a code the font
    # lacks is a space (an empty cell where it has none). x, y and background
    # can be negative: a 64-bit port (the x64 host tests) reads them without
    # their sign, which the masks give back.
    p = ptr8(fb)
    s = ptr8(codes)
    f = ptr8(font)
    a = ptr32(q)
    x = ((a[0] + 4096) & 0xFFFF) - 4096
    top = ((a[1] + 4096) & 0xFFFF) - 4096
    fg = a[2]
    bg = ((a[3] + 1) & 0xFF) - 1
    w = a[4]
    h = a[5]
    size = a[8]
    n = a[9]
    line = (w + 7) >> 3
    wide = w * size
    i = 0
    while i < n:
        c = s[i] - a[6]
        if c < 0 or c >= a[7]:
            c = 32 - a[6]
        if c >= 0 and c < a[7] and x >= 0 and x + wide <= 320:
            g = c * h * line
            y = top
            j = 0
            while j < h:
                k = 0
                while k < size:
                    if y >= 0 and y < 320:
                        z = y * 320 + x
                        b = 0
                        while b < w:
                            v = bg
                            if f[g + (b >> 3)] & (0x80 >> (b & 7)):
                                v = fg
                            m = 0
                            while m < size:
                                if v >= 0:
                                    o = p[z >> 1]
                                    if z & 1:
                                        p[z >> 1] = (o & 0xF0) | v
                                    else:
                                        p[z >> 1] = (o & 0x0F) | (v << 4)
                                z += 1
                                m += 1
                            b += 1
                    y += 1
                    k += 1
                g += line
                j += 1
        x += wide
        i += 1


@micropython.viper
def scan(buf, start: int, end: int) -> int:
    # Index of the first byte below 0x20 (controls, ESC) in buf[start:end],
    # else end; times 2, plus 1 if a byte from 0x80 (not ASCII) came first.
    p = ptr8(buf)
    i = start
    high = 0
    while i < end:
        c = p[i]
        if c < 0x20:
            return (i << 1) | high
        if c >= 0x80:
            high = 1
        i += 1
    return (end << 1) | high


@micropython.viper
def to_codes(src, dst, tables, nkeys: int) -> int:
    # UTF-8 bytes in src -> one CP437 code per character in dst. tables:
    # [0:128] codes for U+0080..U+00FF, [128:384] flags per code, then nkeys
    # sorted code points above U+00FF (uint16, little-endian) and their codes
    # (0 = several characters). Returns the number of codes | flags << 16.
    # Unknown characters become "?".
    s = ptr8(src)
    d = ptr8(dst)
    t = ptr8(tables)
    end = int(len(src))
    keys = 384
    vals = 384 + 2 * nkeys
    i = 0
    j = 0
    flags = 0
    while i < end:
        c = s[i]
        if c < 0x80:
            d[j] = c
            i += 1
            j += 1
            continue
        cp = 0
        if (c & 0xE0) == 0xC0 and i + 1 < end:
            cp = ((c & 0x1F) << 6) | (s[i + 1] & 0x3F)
            i += 2
        elif (c & 0xF0) == 0xE0 and i + 2 < end:
            cp = ((c & 0x0F) << 12) | ((s[i + 1] & 0x3F) << 6) | (s[i + 2] & 0x3F)
            i += 3
        elif (c & 0xF8) == 0xF0 and i + 3 < end:
            i += 4  # outside the BMP
        else:
            i += 1  # stray byte
        code = 0x3F
        if cp >= 0x80 and cp < 0x100:
            code = t[cp - 0x80]
        elif cp >= 0x100:
            lo = 0
            hi = nkeys - 1
            while lo <= hi:
                mid = (lo + hi) >> 1
                k = t[keys + 2 * mid] | (t[keys + 2 * mid + 1] << 8)
                if k == cp:
                    code = t[vals + mid]
                    break
                if k < cp:
                    lo = mid + 1
                else:
                    hi = mid - 1
        if code == 0:
            flags |= 2
            code = 0x3F
        flags |= t[128 + code]
        d[j] = code
        j += 1
    return j | (flags << 16)


@micropython.viper
def kinds_of(buf, start: int, end: int, kinds) -> int:
    # The flags of the codes in buf[start:end] (bytes already in CP437).
    p = ptr8(buf)
    kd = ptr8(kinds)
    flags = 0
    i = start
    while i < end:
        flags |= kd[p[i]]
        i += 1
    return flags


@micropython.viper
def move_up(buf, dst: int, src: int, nbytes: int):
    # Copy nbytes from src down to dst (dst < src, all multiples of 4):
    # framebuffer rows moving up. Word by word, front to back.
    p = ptr32(buf)
    d = dst >> 2
    s = src >> 2
    n = nbytes >> 2
    i = 0
    while i + 4 <= n:
        p[d + i] = p[s + i]
        p[d + i + 1] = p[s + i + 1]
        p[d + i + 2] = p[s + i + 2]
        p[d + i + 3] = p[s + i + 3]
        i += 4
    while i < n:
        p[d + i] = p[s + i]
        i += 1


def ver():
    print("gfx_native:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- gfx_native: viper helpers for gfx --")
    print("row6, glyphs, scan, to_codes, kinds_of, move_up")


def h():
    return help()
