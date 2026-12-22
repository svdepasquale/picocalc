import sys
import time

from pico_utils import load_json, save_json, ticks_ms as _ticks_ms, ticks_diff as _ticks_diff
from pico_utils import CLOCK_CONFIG_FILE as CONFIG_FILE
from pico_utils import utc_offset_hours as _utc_offset_hours, local_time as _local_time_at
from pico_utils import clock_synced as _clock_synced, net_error as _net_error
from pico_utils import poll_key as _poll_key, sleep_ms as _sleep_ms, title_bar as _title_bar
from pico_utils import ticks_add as _ticks_add, screen_header as _screen_header
from pico_utils import paint as _paint, bar as _bar, block_rows as _block_rows, DISPLAY_WIDTH
from pico_utils import drawn as _drawn, read_key as _read_key, footer as _footer
from pico_utils import activity as _activity, screen_on as _screen_on, set_alarm as _set_alarm, unlocked as _unlocked
from pico_utils import BCYAN, BYELLOW, GREY, GREEN, WHITE, BWHITE, BGREEN, BLACK, BLUE


MODULE_VERSION = "2026-12-22.1"
NTP_HOST = "pool.ntp.org"
NTP_TIMEOUT = 5
MAX_NTP_RETRIES = 2

_timer_start = None
_timer_last = None  # ms the stopwatch showed when it was stopped
_LEFT_ON = [None, 0, None]  # the countdown left running: ticks of its end, its seconds; ticks it rang at
RANG_MS = 600000  # for how long countdown_line() says that it is over


def _load_config():
    data = load_json(CONFIG_FILE)
    if isinstance(data, dict):
        return data
    return {}


def _save_config(config):
    return save_json(CONFIG_FILE, config)


def _get_offset():
    return _utc_offset_hours()


def _fmt(t):
    return "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
        t[0], t[1], t[2], t[3], t[4], t[5]
    )


def _fmt_short(t):
    return "{:02d}:{:02d}:{:02d}".format(t[3], t[4], t[5])


def _local_time():
    offset = _get_offset()
    return _local_time_at(offset), offset


def _sync_hint():
    if not _clock_synced():
        print("Clock not set: run sync()")


def set_utc_offset(hours):
    try:
        val = int(hours)
    except Exception:
        print("Invalid offset.")
        return False
    if val < -12 or val > 14:
        print("Range: -12..+14")
        return False
    config = _load_config()
    if config.get("utc_offset") != val:  # no flash write for the same zone
        config["utc_offset"] = val
        if not _save_config(config):
            print("UTC offset not saved.")
            return False
    print("UTC offset:", val)
    return True


def set_dst(on=True):
    """EU summer time on top of the UTC offset (Italy: set_utc_offset(1)).
    Returns the setting, None when it couldn't be saved."""
    config = _load_config()
    if bool(on) != (config.get("dst") == "eu"):  # no flash write when unchanged
        if on:
            config["dst"] = "eu"
        else:
            del config["dst"]
        if not _save_config(config):
            print("EU DST not saved.")
            return None
    print("EU DST:", "on" if on else "off")
    return bool(on)


def sync():
    try:
        import ntptime
    except ImportError:
        print("Missing ntptime.")
        print("Try: import mip; mip.install('ntptime')")
        return False

    try:
        import network
        w = network.WLAN(network.STA_IF)
        if not w.isconnected():
            print("No Wi-Fi: w in the menu joins a network.")
            return False
    except Exception:
        pass

    ntptime.host = NTP_HOST
    ntptime.timeout = NTP_TIMEOUT
    print("NTP sync (up to {}s)...".format(NTP_TIMEOUT * MAX_NTP_RETRIES))
    for attempt in range(MAX_NTP_RETRIES):
        try:
            ntptime.settime()
            print("OK. UTC:", _fmt(time.gmtime()))
            return True
        except Exception as e:
            print("Sync err:", _net_error(e))  # -2 is "DNS failed"
            if attempt < MAX_NTP_RETRIES - 1:
                print("Retrying...")
    return False


def sync_quiet(timeout=2):
    """sync() with no output, for background use: True once the clock is set."""
    try:
        import ntptime

        ntptime.host = NTP_HOST
        ntptime.timeout = timeout
        ntptime.settime()
        return True
    except Exception:
        return False


def now():
    lt, offset = _local_time()
    label = "UTC" + ("{:+d}".format(offset) if offset else "")
    print(_fmt(lt), label)
    _sync_hint()
    return lt


def utc():
    t = time.gmtime()
    print("UTC:", _fmt(t))
    return t


def date():
    lt, offset = _local_time()
    days = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    d = days[lt[6]] if lt[6] < 7 else "?"
    label = "UTC" + ("{:+d}".format(offset) if offset else "")
    print("{} {:04d}-{:02d}-{:02d}".format(d, lt[0], lt[1], lt[2]))
    print(_fmt_short(lt), label)
    _sync_hint()
    return lt


def epoch():
    e = time.time()
    print("Epoch:", e)
    return e


def timer_start():
    global _timer_start
    _timer_start = _ticks_ms()
    print("Timer started.")
    return True


def busy():
    """True while the stopwatch runs: the launcher keeps this app loaded."""
    return _timer_start is not None


def timer_stop():
    global _timer_start, _timer_last
    if _timer_start is None:
        print("No timer running.")
        return None
    elapsed = _ticks_diff(_ticks_ms(), _timer_start)
    _timer_start = None
    _timer_last = elapsed
    s = elapsed // 1000
    ms = elapsed % 1000
    m = s // 60
    print("Elapsed: {}m {}s {}ms".format(m, s % 60, ms))
    return elapsed


def timer_toggle():
    if _timer_start is None:
        return timer_start()
    return timer_stop()


def timer_check():
    if _timer_start is None:
        print("No timer running.")
        return None
    elapsed = _ticks_diff(_ticks_ms(), _timer_start)
    s = elapsed // 1000
    ms = elapsed % 1000
    m = s // 60
    print("Running: {}m {}s {}ms".format(m, s % 60, ms))
    return elapsed


def _beep():
    try:
        import synthesizer

        synthesizer.beep(3)
    except Exception:
        pass


def seconds(text):
    """Seconds from what was typed: "90" or "1:30". Text it can't read comes
    back as it is (countdown() says so)."""
    total = 0
    try:
        for part in str(text).strip().split(":"):
            total = total * 60 + int(part)
    except ValueError:
        return text
    return total


def countdown(secs):
    try:
        total = int(secs)
    except Exception:
        print("Invalid.")
        return False
    if total < 1 or total > 86400:
        print("Range: 1..86400")
        return False
    if _drawn() is not None:
        return _countdown_drawn(_drawn(), total)
    print("Countdown {}  ".format(_fmt_secs(total)) + _paint("q", BYELLOW) + " stop")
    deadline = _ticks_add(_ticks_ms(), total * 1000)
    shown = None
    width = max(10, DISPLAY_WIDTH - 12)
    try:
        while True:
            left_ms = _ticks_diff(deadline, _ticks_ms())
            if left_ms <= 0:
                break
            left = (left_ms + 999) // 1000
            if left != shown:
                shown = left
                done = (total - left) / total
                print("\r\x1b[K" + _bar(done, width, GREEN) + " " + _fmt_secs(left), end="")
            if _poll_key() in ("q", "Q", "esc"):
                print()
                print("Cancelled.")
                return False
            _sleep_ms(100)
    except KeyboardInterrupt:
        print()
        print("Cancelled.")
        return False
    print("\r\x1b[K" + _bar(1, width, GREEN) + " " + _fmt_secs(0))
    print(_paint("TIME!", BYELLOW))
    _beep()
    return True


def _ring():
    # The alarm of a countdown left running: it goes off in any app that
    # waits for a key and in the games. The music makes way for it, as on a
    # phone; a track on the screen needs a moment to stop.
    music = sys.modules.get("music")
    if music is not None and not music.make_way():
        _set_alarm(_ticks_add(_ticks_ms(), 300), _ring)
        return
    _LEFT_ON[0] = None
    _LEFT_ON[2] = _ticks_ms()
    _activity()
    _screen_on()
    _beep()


def countdown_left():
    """Seconds to the end of the countdown left running, None without one."""
    if _LEFT_ON[0] is None:
        return None
    return max(0, _ticks_diff(_LEFT_ON[0], _ticks_ms()) + 999) // 1000


def countdown_line():
    """The countdown left running in a few words, for the launcher."""
    left = countdown_left()
    if left is not None:
        return "timer: {} min left".format((left + 59) // 60)
    if _LEFT_ON[2] is not None and 0 <= _ticks_diff(_ticks_ms(), _LEFT_ON[2]) < RANG_MS:
        return "timer: {} are over".format(_fmt_secs(_LEFT_ON[1]))
    return ""


def countdown_again():
    """Back to the countdown left running, on its screen."""
    if _LEFT_ON[0] is None:
        return None
    deadline, total, _ = _LEFT_ON
    _LEFT_ON[0] = None
    _set_alarm(None, None)
    return _countdown_drawn(_drawn(), total, deadline) if _drawn() is not None else None


def _countdown_drawn(gfx, total, deadline=None):
    # The countdown on its own screen: big digits over a bar that fills.
    # None when a key ended it: q stops it, b leaves it running behind the
    # other apps. It is the alarm of one left running all along, which rings
    # on time under the PIN lock too and stops the music first.
    _screen_header("Countdown")
    _footer((("b", "keep it running, go back"), ("q", "stop")))
    gfx.center("of " + _fmt_secs(total), 190, GREY)
    if deadline is None:
        deadline = _ticks_add(_ticks_ms(), total * 1000)
    _LEFT_ON[:] = [deadline, total, None]
    _set_alarm(deadline, _ring)
    stays = False
    try:
        stays = _count(gfx, total, deadline)
        if stays:
            return None
        if stays is None:
            gfx.fill_rect(0, 80, gfx.WIDTH, 64, BLACK)
            gfx.title("TIME!", (gfx.WIDTH - 120) // 2, 88, BYELLOW, 3)
            if _LEFT_ON[0] is not None:  # the alarm had no time to
                _set_alarm(None, None)  # nor may it later: the wait for the PIN runs it
                _ring()
            _unlocked()  # it woke the screen: the PIN before more is drawn
            return True
        return None
    finally:
        if not stays:
            _LEFT_ON[:] = [None, total, None]
            _set_alarm(None, None)


def _count(gfx, total, deadline):
    # Until the end (None), b (True: it goes on) or q (False)
    shown = None
    while True:
        left_ms = max(0, _ticks_diff(deadline, _ticks_ms()))
        left = (left_ms + 999) // 1000
        if left != shown:
            words = _fmt_secs(left)
            if shown is None or len(words) != len(_fmt_secs(shown)):
                gfx.fill_rect(0, 80, gfx.WIDTH, 64, BLACK)
            shown = left
            color = BYELLOW if left <= 10 else BWHITE
            gfx.digits(words, (gfx.WIDTH - len(words) * 32) // 2, 80, color, True)
            gfx.meter(30, 164, 260, (total - left) / total, BCYAN, 10)
        if left_ms <= 0:
            return None
        key = _read_key(100)
        if key in ("q", "Q", "esc"):
            return False
        if key == "b":
            return True


# ── the clock's screen ──────────────────────────

_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June")
_MONTH_NAMES += ("July", "August", "September", "October", "November", "December")


def stopwatch():
    """Milliseconds on the stopwatch: running, or as it was stopped."""
    if _timer_start is not None:
        return _ticks_diff(_ticks_ms(), _timer_start)
    return _timer_last or 0


def _fact(gfx, x, label, value):
    gfx.card(x, 164, 98, 42)
    gfx.center(label, 169, GREY, x, 98)
    gfx.title(value, x + (98 - len(value) * 8) // 2, 184, WHITE)


def _draw_watch(gfx):
    ms = stopwatch()
    running = _timer_start is not None
    if ms < 3600000:
        words = "{:02d}:{:02d}.{}".format(ms // 60000, ms // 1000 % 60, ms // 100 % 10)
    else:
        words = "{}:{:02d}:{:02d}".format(ms // 3600000, ms // 60000 % 60, ms // 1000 % 60)
    gfx.digits(words, 110, 246, BGREEN if running else WHITE, False, BLUE)


def screen():
    """The clock: big digits, the date, the stopwatch. Returns the key that
    left it (s, t, c and z are the menu's)."""
    gfx = _drawn()
    if gfx is None:  # at the REPL
        date()
        return None
    _screen_header("Clock")
    _footer((("t", "timer"), ("c", "countdown"), ("s", "sync"), ("z", "zone"), ("q", "back")))
    gfx.card(6, 212, 308, 80)
    gfx.text("Stopwatch", 14, 218, GREY)
    gfx.right("running" if _timer_start is not None else "t starts it", 306, 218, GREY)
    _draw_watch(gfx)
    shown = minute = None
    offset = bar = 0
    while True:
        now = int(time.time())
        if now != shown:
            shown = now
            if now // 60 != minute:
                # once a minute: the zone (from flash) and the header
                if minute is not None:
                    gfx.header("Clock")
                minute = now // 60
                offset = _get_offset()
                lt = time.gmtime(now + offset * 3600)
                gfx.digits("{:02d}:{:02d}".format(lt[3], lt[4]), 54, 40, BWHITE, True)
                gfx.fill_rect(0, 138, gfx.WIDTH, 16, BLACK)
                if _clock_synced():
                    line = "{} {} {} {}".format(_DAY_NAMES[lt[6]], lt[2], _MONTH_NAMES[lt[1] - 1], lt[0])
                else:
                    line = "Not set yet: s sets it"
                gfx.title(line, (gfx.WIDTH - len(line) * 8) // 2, 138, WHITE)
                utc = time.gmtime(now)
                _fact(gfx, 6, "UTC", "{:02d}:{:02d}".format(utc[3], utc[4]))
                _fact(gfx, 111, "day", str(lt[7]))
                left = 23 - lt[3], 59 - lt[4]
                _fact(gfx, 216, "left today", "{}h {:02d}m".format(*left))
            second = now % 60
            gfx.digits("{:02d}".format(second), 222, 63, BCYAN)
            if second < bar:  # meter() does not clear what it filled before
                gfx.fill_rect(54, 118, 212, 6, BLACK)
            bar = second
            gfx.meter(54, 118, 212, second / 59, BCYAN, 6)
        if _timer_start is not None:
            _draw_watch(gfx)
        key = _read_key(100 if _timer_start is not None else 200)
        if key is not None:
            return key


def _fmt_secs(secs):
    if secs >= 3600:
        return "{}:{:02d}:{:02d}".format(secs // 3600, secs // 60 % 60, secs % 60)
    return "{}:{:02d}".format(secs // 60, secs % 60)


# 3x5 digits, drawn two characters wide with full blocks
_BIG = {
    "0": ("###", "# #", "# #", "# #", "###"),
    "1": ("  #", "  #", "  #", "  #", "  #"),
    "2": ("###", "  #", "###", "#  ", "###"),
    "3": ("###", "  #", "###", "  #", "###"),
    "4": ("# #", "# #", "###", "  #", "  #"),
    "5": ("###", "#  ", "###", "  #", "###"),
    "6": ("###", "#  ", "###", "# #", "###"),
    "7": ("###", "  #", "  #", "  #", "  #"),
    "8": ("###", "# #", "###", "# #", "###"),
    "9": ("###", "# #", "###", "  #", "###"),
    ":": (" ", "#", " ", "#", " "),
}


def big_lines(text):
    """Text of digits and ':' as 5 lines of block characters."""
    rows = []
    for r in range(5):
        parts = []
        for ch in text:
            glyph = _BIG.get(ch)
            if glyph:
                parts.append(glyph[r].replace("#", "\u2588\u2588").replace(" ", "  "))
        rows.append(" ".join(parts))
    return rows


def live():
    """Big clock that updates every second; any key returns."""
    _screen_header("Clock")
    print("\x1b[11;1H " + _paint("any key", BYELLOW) + " back", end="")
    days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    shown = minute = date = None
    offset = 0
    try:
        while True:
            now = int(time.time())
            if now != shown:
                shown = now
                out = ""
                if now // 60 != minute:
                    # Once a minute: the zone from flash (summer time
                    # switches on the minute) and the title bar's time,
                    # Wi-Fi and battery.
                    if minute is not None:
                        out = "\x1b[1;1H" + _title_bar("Clock")
                    minute = now // 60
                    offset = _get_offset()
                lt = time.gmtime(now + offset * 3600)
                label = "UTC" + ("{:+d}".format(offset) if offset else "")
                line = " {} {:04d}-{:02d}-{:02d}  {}".format(
                    days[lt[6] % 7], lt[0], lt[1], lt[2], _paint(label, GREY))
                if line != date:
                    date = line
                    out += "\x1b[3;1H\x1b[K" + line
                if out:
                    print(out, end="")
                rows = big_lines("{:02d}:{:02d}:{:02d}".format(lt[3], lt[4], lt[5]))
                _block_rows(rows, 5, 1 + max(0, (DISPLAY_WIDTH - len(rows[0])) // 2), BCYAN)
                print("\x1b[12;1H", end="")  # the cursor under the hint, where the REPL goes on
            # 50 ms steps: each second shows within 50 ms of its start
            if _poll_key() is not None:
                break
            _sleep_ms(50)
    except KeyboardInterrupt:
        pass
    return True


def ver():
    print("clock_ntp:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Clock NTP --")
    print("sync()        Sync time via NTP")
    print("now()/n()     Local time")
    print("utc()         UTC time")
    print("date()/d()    Date with day name")
    print("epoch()       Unix timestamp")
    print("set_utc_offset(h)  Timezone")
    print("timer_start()/ts() Start timer")
    print("timer_stop()/tp()  Stop timer")
    print("timer_check()/tc() Check timer")
    print("timer_toggle() Start/stop timer")
    print("countdown(s)/cd(s) Countdown")
    print("live()        Live clock")
    print("set_dst(True) EU summer time")
    print("tip: import clock_ntp as c")


def h():
    return help()


def n():
    return now()


def d():
    return date()


def ts():
    return timer_start()


def tp():
    return timer_stop()


def tc():
    return timer_check()


def cd(secs):
    return countdown(secs)
