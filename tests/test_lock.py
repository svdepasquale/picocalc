try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for lock (the PIN) and for pico_utils' side of it: while the lock
# is shown no key reaches an app, by whichever way it reads them.
#   python3 tests/test_lock.py
#   micropython tests/test_lock.py

import hashlib

import gfx
import lock

PIN = "2580"
SEALED = lock.sealed(PIN)
# The screen's bytes: one buffer for every test, compared by its hash (51 KB
# more at each comparison do not fit on the PicoCalc).
PICTURE = bytearray(51200)
ROW = bytes(range(256))


def look(picture):
    return hashlib.sha256(picture).digest()


class Endless(BaseException):  # past the `except Exception` of the key reads
    pass


class Term:
    """The PicoCalc's keyboard: the bytes pressed, one at a time, each text of
    `data` after a pause (what follows an Esc at once is its sequence); before
    the second one done() is called. Then Endless: the wait would not end."""

    def __init__(self, *data, done=None):
        self.texts = [list(text) for text in data]
        self.keys = self.texts.pop(0) if data else []
        self.done = done
        self.idle = 0

    def readinto(self, buf):
        if self.keys:
            buf[0] = self.keys.pop(0)
            return 1
        self.idle += 1
        if self.idle >= 20:
            self.idle = 0
            if self.done is not None:
                self.done()
                self.done = None
            if not self.texts:
                raise Endless
            self.keys = self.texts.pop(0)
        return None


class Con:
    beam = None
    keys = ()

    def ready(self):
        return True

    def waiting(self):
        self.beam = 1


def session(body, term=None, pin=SEALED):
    """body(guard, picture) in a launcher's session with a PIN, the screen's
    bytes in `picture`; settings and state put back after it."""
    picture = PICTURE
    for at in range(0, 51200, 256):
        picture[at : at + 256] = ROW
    state = (pu._SETTINGS[0], pu._IDLE[0], pu._DIM[0], pu._OFF[0], list(pu._HOOKS), pu._TICK[0], pu.SETTINGS_FILE, pu._CONSOLE[0], pu._GUARD[0])
    saved = swap(pu, {"_terminal": lambda: term, "_stdin_poll": lambda: False, "_key_byte": REAL_KEY_BYTE})
    native = {"_glyphs": lambda *a: None, "_status_parts": lambda: ("12:34", True, (87, False), "")}
    drawing = swap(gfx, native)
    pu._HOOKS[:] = []
    pu._TICK[0] = None
    pu._OFF[0] = pu._DIM[0] = None
    pu.SETTINGS_FILE = TMP
    pu._SETTINGS[0] = dict(pu.SETTINGS_DEFAULTS, dim_s=0, sleep_s=0, wifi_sleep=False, pin=pin)
    pu._CONSOLE[0] = Con()
    pu._GUARD[0] = None
    pu.activity()
    gfx._FB[0], gfx._RAW[0] = Paper(picture), memoryview(picture)
    try:
        lock.arm()
        body(pu._GUARD[0], picture)
    except Endless:
        check("the wait ended", False, True)
    finally:
        gfx._FB[0] = gfx._RAW[0] = None
        unswap(gfx, drawing)
        unswap(pu, saved)
        pu._SETTINGS[0], pu._IDLE[0], pu._DIM[0], pu._OFF[0] = state[:4]
        pu._HOOKS[:] = state[4]
        pu._TICK[0], pu.SETTINGS_FILE, pu._CONSOLE[0], pu._GUARD[0] = state[5:]
        rm_tmp(TMP)


class Paper:
    """A display whose rectangles land in the picture's bytes (whole rows)."""

    def __init__(self, picture):
        self.picture = picture

    def fill_rect(self, x, y, w, h, color):
        for row in range(max(0, y), min(320, y + h)):
            at = row * 160
            self.picture[at + x // 2 : at + (x + w) // 2] = bytes([color * 17]) * ((x + w) // 2 - x // 2)

    def hline(self, x, y, w, color):
        self.fill_rect(x, y, w, 1, color)

    def vline(self, x, y, h, color):
        self.fill_rect(x, y, 2, h, color)


def wake():
    pu.screen_off()
    pu.screen_on()


def test_sealed():
    check("the right one", (lock.right(PIN, SEALED), lock.right("2581", SEALED)), (True, False))
    check("salted", lock.sealed(PIN) == SEALED, False)
    check("not in clear", PIN in SEALED.split(":")[2] and len(SEALED.split(":")[2]) == 4, False)
    check("its length", SEALED.split(":")[0], "4")
    check("what is no sealed PIN", [lock._parts(text) for text in ("", "x", "4:aa", "x:aa:bb", "4:aa:")], [None] * 5)


def test_no_pin_no_lock():
    def body(guard, picture):
        before = look(picture)
        check("no guard", guard, None)
        wake()
        check("the screen comes back as it was", look(picture) == before, True)
        check("keys go on", pu._awake(ord("a"), pu.ticks_ms()), True)

    session(body, pin="")
    session(body, pin="garbage")


def test_after_standby():
    term = Term(b"1111q12\x1b[5~", b"25\x7f580")

    def body(guard, picture):
        before = look(picture)
        pu.screen_off()
        check("off: nothing drawn yet", (guard.shown, look(picture) == before), (False, True))
        pu.screen_on()
        check("the lock has the screen", (guard.shown, look(picture) == before), (True, False))
        # an app that waits 0 ms for a key gets none until the PIN is in; page
        # up's "5" is not a digit of it, Esc clears what was typed
        check("no key gets through", pu.read_key(0), None)
        check("all read by the lock", (term.texts, term.keys, guard.wrong, guard.shown), ([], [], 0, False))
        check("the picture is back", look(picture) == before, True)
        check("nothing kept", guard.kept, None)
        term.keys = [ord("a")]
        check("the next key is the app's", pu.read_key(0), "a")

    session(body, term)


def test_ctrl_c_stays_out():
    term = Term(b"\x03\x04\r2580")

    def body(guard, picture):
        wake()
        check("no KeyboardInterrupt", pu.read_key(0), None)
        check("unlocked", guard.shown, False)

    session(body, term)


def test_typed_text():
    # input() reads through the screen terminal, not through _key_byte()
    term = Term()

    def body(guard, picture):
        screen = pu._ScreenTerm(term)
        buf = bytearray(1)
        wake()
        for byte in b"x258\x1b":
            term.keys.append(byte)
            check("input() gets nothing", screen.readinto(buf), None)
        check("and shows no cursor on the lock", pu._CONSOLE[0].beam, None)
        for byte in b"2580":
            term.keys.append(byte)
            check("nor the PIN", screen.readinto(buf), None)
        check("unlocked", guard.shown, False)
        term.keys.append(ord("y"))
        check("then its own", (screen.readinto(buf), buf[0]), (1, ord("y")))

    session(body, term)


def test_wrong_pins():
    def body(guard, picture):
        wake()
        for _ in range(lock.TRIES):
            for byte in b"0000":
                guard.key(byte)
        check("counted", (guard.wrong, guard._waits()), (lock.TRIES, True))
        for byte in PIN.encode():
            guard.key(byte)
        check("the right one has to wait too", guard.shown, True)
        guard.until = pu.ticks_add(pu.ticks_ms(), -1)
        guard.tick(pu.ticks_ms())
        for byte in b"0000":
            guard.key(byte)
        left = pu.ticks_diff(guard.until, pu.ticks_ms())
        check("the next wait is longer", 50000 < left <= 60000, True)
        pu.screen_off()
        pu.screen_on()
        check("standby does not shorten it", guard._waits(), True)
        guard.until = None
        for byte in PIN.encode():
            guard.key(byte)
        check("and the right one opens", (guard.shown, guard.wrong), (False, 0))

    session(body)


def test_screen_off_under_the_lock():
    def body(guard, picture):
        before = look(picture)
        wake()
        pu._IDLE[0] = pu.ticks_add(pu.ticks_ms(), -pu.LOCK_OFF_MS - 1)
        pu._services(pu.ticks_ms(), True)
        check("off by itself", (pu.screen_is_off(), guard.shown), (True, False))
        check("the app's picture is there for it", look(picture) == before, True)
        picture[0:4] = b"\x12\x34\x56\x78"  # the app goes on under the black
        changed = look(picture)
        check("the key only wakes", pu._awake(ord("2"), pu.ticks_ms()), False)
        check("into the lock, with nothing typed", (guard.shown, guard.typed), (True, ""))
        check("the power key puts it off", (pu._awake(pu.POWER_KEY, pu.ticks_ms()), pu.screen_is_off()), (False, True))
        pu.screen_on()
        for byte in PIN.encode():
            guard.key(byte)
        check("what the app drew meanwhile is kept", look(picture) == changed, True)

    session(body, Term())


def test_services_go_on():
    ran = []

    def unlock():
        check("the services ran under the lock", len(ran) > 0, True)

    def body(guard, picture):
        pu.add_service(lambda now, waiting: ran.append(1))
        wake()
        pu._IDLE[1] = pu.ticks_add(pu.ticks_ms(), -pu.SERVICE_MS)
        check("a wait with a limit does not end under it", pu.read_key(1), None)

    session(body, Term(b"", PIN.encode(), done=unlock))


def short(limit):
    # bytes() fails after `limit` pieces, as on a full heap
    left = [limit]

    class Raw:
        def __init__(self, picture):
            self.picture = picture

        def __getitem__(self, at):
            left[0] -= 1
            if left[0] < 0:
                left[0] = limit
                raise MemoryError
            return self.picture[at]

        def __setitem__(self, at, data):
            self.picture[at] = data

    return Raw


def test_little_memory():
    def body(guard, picture):
        rows = [bytes(picture[at : at + 160]) for at in (0, 8000, 25600, 51040)]
        gfx._RAW[0] = short(8)(picture)
        wake()
        check("locked all the same", (guard.shown, guard.lost, guard.kept), (True, True, None))
        check("nothing of the app is left to read", [bytes(picture[at : at + 160]) == row for at, row in zip((0, 8000, 25600, 51040), rows)], [False] * 4)
        for byte in PIN.encode():
            guard.key(byte)
        check("opens", guard.shown, False)

    session(body)


def test_the_wait_ends():
    said = []

    def body(guard, picture):
        saved = swap(gfx, {"center": lambda words, *a: said.append(words)})
        clock = [1000]
        ticks = swap(lock, {"_ticks_ms": lambda: clock[0], "_ticks_diff": lambda a, b: a - b, "_ticks_add": lambda a, b: a + b})
        try:
            guard.show(False)
            for _ in range(lock.TRIES):
                for byte in b"1111":
                    guard.key(byte)
            check("it waits", (guard._waits(), said[-1]), (True, "Wrong PIN: again in 31 s"))
            clock[0] += 30001
            guard.tick(clock[0])
            check("then says so", (guard._waits(), said[-1]), (False, "Enter your PIN"))
            guard.until = clock[0] + 2 ** 28  # what is left once the ticks have wrapped
            check("no wait of days", guard._waits(), False)
        finally:
            unswap(lock, ticks)
            unswap(gfx, saved)

    session(body)


def test_little_spare():
    # room for the picture and nothing after it: dropped, the rest goes on
    class Gc:
        def collect(self):
            pass

        def mem_free(self):
            return 4000

    def body(guard, picture):
        saved = swap(lock, {"gc": Gc()})
        try:
            guard.show()
            check("dropped", (guard.shown, guard.kept, guard.lost), (True, None, True))
            guard.tick = lambda now: [][1]
            pu._services(pu.ticks_ms(), True)
            check("its clock fails alone", guard.shown, True)
        finally:
            unswap(lock, saved)

    session(body)


def test_a_question_that_was_lost():
    # no memory for the screen under the lock: the y that follows the PIN is
    # no answer to a question nobody sees; it is asked again
    boxes = []

    def body(guard, picture):
        saved = swap(gfx, {"box": lambda lines, *a: boxes.append(len(lines))})
        raw = gfx._RAW[0]
        try:
            for ask in (lambda: pu.confirm("Sure?"), lambda: transfer._answer({}, "Sure?")):
                del boxes[:]
                gfx._RAW[0] = short(8)(picture)
                pu._terminal().texts[:0] = [list(PIN.encode()), list(b"y"), list(b"y")]
                pu._terminal().done = wake
                check("the second y", ask(), True)
                check("asked twice", len(boxes), 2)
                gfx._RAW[0] = raw
            # lost, off again, then a lock with room for the words over it
            del boxes[:]
            gfx._RAW[0] = short(8)(picture)

            def twice():
                wake()
                gfx._RAW[0] = raw
                wake()

            pu._terminal().texts[:0] = [list(PIN.encode()), list(b"y"), list(b"n")]
            pu._terminal().done = twice
            check("still lost after a second lock", (pu.confirm("Sure?"), len(boxes)), (False, 2))
            pu._terminal().texts[:0] = [list(b"n")]
            pu.confirm("word " * 200, "detail " * 200)
            check("a long one stays on the screen", boxes[-1], 15)
        finally:
            gfx._RAW[0] = raw
            unswap(gfx, saved)

    import transfer

    real = transfer.ASK_QUIET_MS
    transfer.ASK_QUIET_MS = 0
    try:
        session(body, Term())
    finally:
        transfer.ASK_QUIET_MS = real


def test_what_goes_on_under_it():
    # the track on the screen is fed, the countdown on the screen rings
    import clock_ntp
    import music

    class Track:
        ended = False
        pumped = []
        stopped = 0

        def pump(self, most):
            self.pumped.append(pu._GUARD[0].shown)

        def stop(self):
            self.stopped += 1

    def body(guard, picture):
        def keys(p, background):
            wake()
            pu.poll_key()
            return "quit"

        saved = swap(music, {"_play_keys": keys})
        try:
            pu._terminal().texts[:] = [list(PIN.encode())]
            check("played", (music._play_ui(Track()), True in Track.pumped, pu._TICK[0]), ("quit", True, None))
            # a countdown left running is over meanwhile: the track ends for it
            track = Track()
            rang = []

            def ring():
                if music.make_way():
                    rang.append(guard.shown)
                else:
                    pu.set_alarm(pu.ticks_ms(), ring)

            pu.set_alarm(pu.ticks_add(pu.ticks_ms(), 300), ring)
            pu._terminal().texts[:] = [[]] * 6 + [list(PIN.encode())]
            check("and rings under the lock", (music._play_ui(track), track.stopped, rang), ("quit", 1, [True]))
        finally:
            unswap(music, saved)
            pu.set_alarm(None, None)
        rang = []
        pu._OFF[0] = None
        saved = swap(clock_ntp, {"_beep": lambda: rang.append(guard.shown), "_screen_header": lambda *a: None, "_footer": lambda *a: None})
        try:
            guard.show()
            # 20 reads a text, 10 ms each: the second is over before the PIN
            pu._terminal().texts[:] = [[]] * 12 + [list(PIN.encode())]
            check("the end of the countdown", clock_ntp._countdown_drawn(gfx, 1), True)
            check("rang once, on time", (rang, pu._ALARM[0], clock_ntp.countdown_left()), ([True], None, None))
        finally:
            unswap(clock_ntp, saved)

    session(body, Term())


def test_countdown_over_with_the_screen_off():
    # its end wakes the screen onto the lock: one ring, wherever in their
    # 250 ms the services are
    import clock_ntp

    clock = [0]
    rang = []

    def wait(ms):
        clock[0] += ms

    def beep():
        rang.append(clock[0])
        wait(600)

    def body(guard, picture):
        now = {"_ticks_ms": lambda: clock[0], "_beep": beep, "_screen_header": lambda *a: None, "_footer": lambda *a: None}
        saved = swap(clock_ntp, now)
        times = swap(pu, {"ticks_ms": lambda: clock[0], "sleep_ms": wait})
        try:
            for phase in range(0, 250, 50):
                clock[0] = 10000
                pu._terminal().texts[:] = [list(PIN.encode())]
                pu._terminal().idle = 0
                pu.activity()
                pu.screen_off()
                pu._IDLE[1] = clock[0] - phase
                del rang[:]
                check("over", (clock_ntp._countdown_drawn(gfx, 1), guard.shown), (True, False))
                check("one ring, on time, phase {}".format(phase), [11000 <= at <= 11250 for at in rang], [True])
        finally:
            unswap(pu, times)
            unswap(clock_ntp, saved)

    session(body, Term())


def test_an_app_that_wakes_the_screen():
    # transfer asks on the PicoCalc: after the PIN, not over the lock
    import transfer

    drawn = []

    def body(guard, picture):
        saved = swap(transfer, {"_preview_lines": lambda *a: drawn.append(guard.shown) or ["?"], "_drawn": lambda: gfx})
        boxes = swap(gfx, {"box": lambda *a: None})
        try:
            pu.screen_off()
            check("the y after the PIN", transfer._answer({}, "Allow it?"), True)
            check("asked once unlocked", drawn, [False])
            pu._IDLE[0] = pu.ticks_ms()
            pu.screen_off()
            pu.screen_on()
            pu.LOCK_OFF_MS, real = 1, pu.LOCK_OFF_MS
            try:
                check("nobody there: no answer", transfer._answer({}, "Allow it?"), None)
            finally:
                pu.LOCK_OFF_MS = real
            check("and never asked", (drawn, pu.screen_is_off()), ([False], True))
        finally:
            unswap(gfx, boxes)
            unswap(transfer, saved)

    class Patient(Term):  # silent for long enough: ASK_QUIET_MS, LOCK_OFF_MS
        def readinto(self, buf):
            if self.texts and self.idle == 19:
                pu.sleep_ms(transfer.ASK_QUIET_MS + 20)
            if not self.texts and not self.keys:
                return None
            return Term.readinto(self, buf)

    session(body, Patient(PIN.encode(), b"y"))


def test_a_broken_screen_stays_locked():
    def boom(*args):
        raise ValueError("no screen")

    def body(guard, picture):
        saved = swap(gfx, {"fill_rect": boom})
        try:
            wake()
            check("locked", guard.shown, True)
            check("a key is not the app's", pu._awake(ord("a"), pu.ticks_ms()), False)
        finally:
            unswap(gfx, saved)

    session(body, Term())


def test_at_power_on():
    import menu

    seen = []

    def run(ticks):
        def body(guard, picture):
            pu._GUARD[0] = None
            saved = swap(menu, {"_ticks_ms": lambda: ticks, "_draw": lambda *a: seen.append(pu._GUARD[0].shown), "_minute": lambda: 0})
            try:
                menu._guard()
                seen.append(pu._GUARD[0].shown)
                menu._loop(False)
            finally:
                unswap(menu, saved)

        session(body, Term(b"q2580", b"q") if ticks < lock.COLD_START_MS else Term(b"q"))

    run(2400)
    check("locked, and the menu drawn only after the PIN", seen, [True, False])
    del seen[:]
    run(60000)
    check("back from the REPL: no PIN", seen, [False, False])


def test_change():
    answers = []

    def body(guard, picture):
        said = []
        saved = swap(lock, {"_read_line": lambda *a, **k: answers.pop(0), "_notice": lambda *a: said.append(a[0]), "_sleep_ms": lambda ms: None, "_screen_header": lambda *a: None})
        try:
            answers[:] = ["123", "12a4", "1234", "4321"]
            lock.change()
            check("not the same twice", (said, pu.settings()["pin"], pu._GUARD[0]), (["Not the same PIN twice"], "", None))
            answers[:] = ["1234", "1234"]
            lock.change()
            check("set", (lock.right("1234", pu.settings()["pin"]), pu._GUARD[0] is not None), (True, True))
            check("saved, not in clear", ("1234" in str(pu.load_json(TMP)["pin"].split(":")[0]), pu.load_json(TMP)["pin"] == pu.settings()["pin"]), (False, True))
            answers[:] = ["0000"]
            lock.change()
            check("not taken away without it", (said[-1], bool(pu.settings()["pin"])), ("Wrong PIN", True))
            answers[:] = [None]
            lock.change()
            answers[:] = ["1234"]
            lock.change()
            check("taken away", (pu.settings()["pin"], pu._GUARD[0]), ("", None))
        finally:
            unswap(lock, saved)

    session(body, pin="")


run(globals())
