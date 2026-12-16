import gc
import os
import sys
import time

import pico_utils as _pu
from pico_utils import screen_header, paged_lines, format_bytes, ticks_ms, ticks_diff
from pico_utils import PAGE_LINES, battery as _battery, sort_by as _sort_by
from pico_utils import paint as _paint, bar as _bar, clean as _clean
from pico_utils import drawn as _drawn
from pico_utils import GREEN, YELLOW, RED, GREY, BWHITE, BLACK, WHITE
from pico_utils import BCYAN, BGREEN, BMAGENTA, BRED, BYELLOW


MODULE_VERSION = "2026-12-16.2"
KEY_LOG = "keylog.txt"
KEY_LOG_MAX = 16384
KEY_LOG_BATCH = 20  # keys per write to keylog.txt: one flash write per batch, not per key
_IMPORT_TICKS = ticks_ms()
# Backgrounds where black text reads better (the driver's vt100 colours:
# white text is under 3.5:1 contrast on them)
_LIGHT = (7, 10, 11, 13, 14, 15)


def ram():
    gc.collect()
    free = gc.mem_free()
    alloc = gc.mem_alloc()
    total = free + alloc
    pct = (alloc * 100) // total if total > 0 else 0
    print("RAM free:", format_bytes(free))
    print("RAM used:", format_bytes(alloc), "({}%)".format(pct))
    print("RAM tot:", format_bytes(total))
    return {"free": free, "used": alloc, "total": total}


def flash():
    try:
        s = os.statvfs("/")
        bs = s[0]
        total = bs * s[2]
        free = bs * s[3]
        used = total - free
        pct = (used * 100) // total if total > 0 else 0
        print("Flash free:", format_bytes(free))
        print("Flash used:", format_bytes(used), "({}%)".format(pct))
        print("Flash tot:", format_bytes(total))
        return {"free": free, "used": used, "total": total}
    except Exception as e:
        print("Flash err:", e)
        return None


def uptime():
    if hasattr(time, "ticks_ms"):
        # MicroPython ticks count from boot; wraps after ~12.4 days
        ms = time.ticks_ms()
    else:
        ms = ticks_diff(ticks_ms(), _IMPORT_TICKS)
    s = ms // 1000
    m = s // 60
    h = m // 60
    print("Up: {}h {}m {}s".format(h, m % 60, s % 60))
    return s


def ip():
    try:
        import network

        w = network.WLAN(network.STA_IF)
        if w.isconnected():
            c = w.ifconfig()
            print("IP:", c[0])
            print("GW:", c[2])
            print("DNS:", c[3])
            return c
        print("Wi-Fi: off")
        return None
    except Exception:
        print("No Wi-Fi module")
        return None


def freq():
    try:
        import machine

        f = machine.freq()
        print("CPU:", f // 1000000, "MHz")
        return f
    except Exception:
        print("N/A")
        return None


def bat():
    info = _battery()
    if info is None:
        print("Battery: n/a")
        return None
    pct, charging = info
    print("Battery: {}%{}".format(pct, " (charging)" if charging else ""))
    return info


def ls(path="/"):
    try:
        items = _sort_by(os.listdir(path))
        lines = []
        for name in items:
            full = path.rstrip("/") + "/" + name
            try:
                st = os.stat(full)
                if st[0] & 0x4000:
                    lines.append("  {}/".format(_clean(name)))
                else:
                    lines.append("  {} {}".format(_clean(name), format_bytes(st[6])))
            except Exception:
                lines.append("  {}".format(_clean(name)))
        print("Dir:", _clean(path))  # names on the card are anyone's
        paged_lines(lines, page_lines=PAGE_LINES)
        return len(items)
    except Exception as e:
        print("Err:", e)
        return 0


def df():
    return flash()


def gc_run():
    before = gc.mem_free()
    gc.collect()
    after = gc.mem_free()
    freed = after - before
    if freed < 0:
        freed = 0
    print("Freed:", format_bytes(freed))
    print("Free now:", format_bytes(after))
    return after


def _uptime_text():
    if hasattr(time, "ticks_ms"):
        ms = time.ticks_ms()
    else:
        ms = ticks_diff(ticks_ms(), _IMPORT_TICKS)
    m = ms // 60000
    return "{}h {}m".format(m // 60, m % 60)


def _level_color(fraction):
    # usage bars: green while there is room, then yellow, then red
    if fraction < 0.7:
        return GREEN
    return YELLOW if fraction < 0.9 else RED


def _flash_use():
    # (fraction used, free bytes) of the flash
    st = os.statvfs("/")
    total = st[0] * st[2]
    free = st[0] * st[3]
    return ((total - free) / total if total else 0), free


def _gauge(gfx, y, icon, tint, label, value, fraction, color):
    gfx.card(6, y, 308, 44)
    gfx.icon(icon, 16, y + 10, tint)
    gfx.text(label, 52, y + 7, GREY)
    gfx.right(value, 302, y + 7, BWHITE)
    gfx.meter(52, y + 25, 250, fraction, color, 10)


def _bright(fraction):
    # usage, as _level_color(), in the colours that read on a card
    return BGREEN if fraction < 0.7 else BYELLOW if fraction < 0.9 else BRED


def _time_left():
    # from the log the launcher keeps on the card, once it has seen enough
    log = sys.modules.get("batlog")
    minutes = log.left() if log is not None else None
    return "" if minutes is None else ", about {}h {:02d}m left".format(minutes // 60, minutes % 60)


def _draw_info(gfx):
    import icons

    gc.collect()
    free = gc.mem_free()
    used = gc.mem_alloc()
    frac = used / (free + used) if free + used else 0
    _gauge(gfx, 30, icons.SYSTEM, BMAGENTA, "Memory", format_bytes(free) + " free", frac, _bright(frac))
    frac, free = _flash_use()
    _gauge(gfx, 78, icons.CHIP, BCYAN, "Flash", format_bytes(free) + " free", frac, _bright(frac))
    bat = _battery()
    if bat is not None:
        level, charging = bat
        color = BGREEN if level > 40 else BYELLOW if level > 15 else BRED
        words = "{}%{}".format(level, " charging" if charging else _time_left())
        _gauge(gfx, 126, icons.BATTERY, BGREEN, "Battery", words, level / 100, color)
    ssid = address = ""
    try:
        import network

        w = network.WLAN(network.STA_IF)
        if w.isconnected():
            address = w.ifconfig()[0]
            ssid = _clean(w.config("ssid"))
    except Exception:
        pass
    speed = ""
    try:
        import machine

        speed = "{} MHz".format(machine.freq() // 1000000)
    except Exception:
        pass
    impl = sys.implementation
    facts = (
        ("Up", _uptime_text()),
        ("CPU", speed),
        ("Wi-Fi", ssid or "off"),
        ("Address", address or "none"),
        ("MicroPython", ".".join(str(n) for n in impl.version[:3])),
        ("Board", getattr(impl, "_machine", "").split(" with ")[0].replace("Raspberry Pi ", "")),
    )
    for i, (label, value) in enumerate(facts):
        x = 6 + i % 2 * 156
        y = 174 + i // 2 * 41
        gfx.card(x, y, 152, 37)
        gfx.text(label, x + 10, y + 5, GREY)
        gfx.text(value[:22], x + 10, y + 19, WHITE)


def info(header=True):
    """Dashboard: RAM, flash, battery, uptime, network, CPU."""
    if not header and _drawn() is not None:  # the launcher's screen
        _draw_info(_drawn())
        return True
    if header:
        screen_header("System")
    gc.collect()
    free = gc.mem_free()
    used = gc.mem_alloc()
    frac = used / (free + used) if free + used else 0
    print("RAM    {}  {} free".format(_bar(frac, 16, _level_color(frac)), format_bytes(free)))
    try:
        frac, ffree = _flash_use()
        print("Flash  {}  {} free".format(_bar(frac, 16, _level_color(frac)), format_bytes(ffree)))
    except Exception:
        print("Flash  n/a")
    bat = _battery()
    if bat is not None:
        pct, charging = bat
        colour = GREEN if pct > 40 else (YELLOW if pct > 15 else RED)
        print("Batt   {}  {}%{}".format(_bar(pct / 100, 16, colour), pct, " charging" if charging else ""))
    print("Up     {}".format(_uptime_text()))
    try:
        import network

        w = network.WLAN(network.STA_IF)
        print("Wi-Fi  {}".format(w.ifconfig()[0] if w.isconnected() else "off"))
    except Exception:
        print("Wi-Fi  n/a")
    try:
        import machine

        print("CPU    {} MHz".format(machine.freq() // 1000000))
    except Exception:
        pass
    return True


def _log_keys(lines):
    # Append the collected lines to keylog.txt in one write, then forget them.
    # A log past KEY_LOG_MAX starts over: it grew forever on flash.
    if lines:
        try:
            try:
                if os.stat(KEY_LOG)[6] > KEY_LOG_MAX:
                    os.remove(KEY_LOG)
            except OSError:
                pass
            with open(KEY_LOG, "a") as out:
                out.write("\n".join(lines) + "\n")
        except OSError:
            pass
        del lines[:]


def keys(log=True):
    """Key test: shows each key's raw bytes and the name read_key() gives it;
    also appends them to keylog.txt (KEY_LOG_BATCH keys a write). q quits."""
    screen_header("Key test")
    print("Press keys (arrows too). q quits.")
    print(_paint("raw bytes        name", GREY))
    lines = []
    try:
        while True:
            raw = [_pu._key_byte()]
            while True:
                more = _pu._key_byte(40)
                if more is None:
                    break
                raw.append(more)
            rest = raw[1:]

            def next_byte(timeout_ms=None):
                return rest.pop(0) if rest else None

            try:
                name = _pu._decode_key(raw[0], next_byte)
            except KeyboardInterrupt:
                name = "ctrl-c"
            line = "{:<16} {}".format(" ".join("%02x" % b for b in raw), repr(name))
            print(line)
            if log:
                lines.append(line)
                if len(lines) >= KEY_LOG_BATCH:
                    _log_keys(lines)
            if name in ("q", "Q"):
                break
    finally:
        _log_keys(lines)
    return True


def colors():
    """The terminal's 16 colours, numbered (check the palette)."""
    screen_header("Colours")
    for n in range(16):
        print("{:>2} {} {}".format(n, _paint("\u2588" * 10, n), _paint(" sample ", BLACK if n in _LIGHT else BWHITE, n)))
    return True


def ver():
    print("sys_status:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- System Status --")
    print("info()/a()    Show all info")
    print("ram()         RAM usage")
    print("flash()/df()  Flash storage")
    print("uptime()      Time since boot")
    print("ip()          Network info")
    print("bat()         Battery level")
    print("keys()        Key test (keylog.txt)")
    print("colors()      Colour palette")
    print("freq()        CPU frequency")
    print("ls(path)      List directory")
    print("gc_run()      Run GC + stats")
    print("tip: import sys_status as s")


def h():
    return help()


def a():
    return info()
