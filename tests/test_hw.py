try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for synthesizer, clock_ntp and sys_status.
# Run from the repo root with either interpreter:
#   python3 tests/test_hw.py
#   micropython tests/test_hw.py


# ── synthesizer ─────────────────────────────────

import synthesizer as synth


def test_rtttl_parse():
    notes = synth._rtttl_parse("t:d=4,o=5,b=120:8e6,p,4c#.5,a")
    check("count", len(notes), 4)
    check("e6 eighth", (int(notes[0][0]), notes[0][1]), (1318, 250))
    check("rest", notes[1], (0, 500))
    check("c#5 dotted quarter", (int(notes[2][0]), notes[2][1]), (554, 750))
    check("a5 default octave", int(notes[3][0]), 880)
    check("bad song", synth._rtttl_parse("nope"), None)


class _RecPWM:
    # machine.PWM stand-in that records what is done to the speaker pins
    log = []

    def __init__(self, pin):
        self.pin = pin

    def freq(self, hz):
        _RecPWM.log.append(("freq", self.pin))

    def duty_u16(self, duty):
        _RecPWM.log.append(("duty", self.pin, duty))

    def deinit(self):
        _RecPWM.log.append(("deinit", self.pin))


class _RecMachine:
    PWM = _RecPWM


_RecMachine.Pin = lambda n: n


class _InterruptedI2S:
    def write(self, data):
        raise KeyboardInterrupt


def test_synth_ctrl_c_stops_the_tune():
    def interrupted(ms):
        raise KeyboardInterrupt

    out = []
    saved = (sys.modules.get("machine"), synth._sleep_ms, synth._poll_key, synth._init_audio, synth._use_pwm)
    sys.modules["machine"] = _RecMachine
    synth._sleep_ms = interrupted
    synth._poll_key = lambda: None
    synth.print = lambda *args, **kw: out.append(" ".join(str(a) for a in args))
    del _RecPWM.log[:]
    try:
        try:
            synth._play_freq_pwm(440, 50)
            check("pwm: Ctrl+C reaches the caller", "returned", "KeyboardInterrupt")
        except KeyboardInterrupt:
            pass
        silent = [("duty", 26, 0), ("duty", 27, 0), ("deinit", 26), ("deinit", 27)]
        check("pwm: silenced and released first", _RecPWM.log[-4:], silent)
        del _RecPWM.log[:]
        check("seq stops", synth.seq("C D E F"), False)
        check("on its first note", (_RecPWM.log.count(("deinit", 26)), out[-1]), (1, "Stopped."))
        synth._init_audio = lambda: _InterruptedI2S()
        try:
            synth._play_freq_i2s(440, 50)
            check("i2s: Ctrl+C reaches the caller", "returned", "KeyboardInterrupt")
        except KeyboardInterrupt:
            pass
        synth._use_pwm = False
        synth._sleep_ms = lambda ms: None
        check("rtttl stops", synth.rtttl("t:d=4,o=5,b=120:c,d,e"), False)
    finally:
        if saved[0] is None:
            sys.modules.pop("machine", None)
        else:
            sys.modules["machine"] = saved[0]
        synth._sleep_ms, synth._poll_key, synth._init_audio, synth._use_pwm = saved[1:]
        del synth.print


class _RecI2S:
    # machine.I2S stand-in that records the pins it was given
    TX = MONO = 0
    made = []

    def __init__(self, bus, **settings):
        _RecI2S.made.append(settings)

    def deinit(self):
        pass


class _I2SMachine:
    I2S = _RecI2S


_I2SMachine.Pin = lambda n: n


def test_synth_i2s_pins():
    out = []
    saved = (sys.modules.get("machine"), synth._i2s_pins, synth._BUSY_PINS)
    sys.modules["machine"] = _I2SMachine
    synth.print = lambda *args, **kw: out.append(" ".join(str(a) for a in args))
    try:
        synth._i2s_pins = None
        check("only GP28 free on a PicoCalc", [p for p in range(30) if p not in synth._BUSY_PINS], [28])
        check("no pins at first", (synth._init_audio(), out[-1]), (None, "No I2S pins: set_i2s(sck, sd)"))
        refused = "not free on the PicoCalc (only GP28 is)."
        check("the SD card's clock refused", (synth.set_i2s(16, 28), out[-1]), (None, "GP16: " + refused))
        check("WS on the radio refused", (synth.set_i2s(28, 8), out[-1]), (None, "GP29: " + refused))
        check("UART1, the keyboard MCU's, refused", (synth.set_i2s(8, 28), out[-1]), (None, "GP8: " + refused))
        check("UART0, the USB-C serial's, refused", (synth.set_i2s(0, 28), out[-1]), (None, "GP0: " + refused))
        synth._BUSY_PINS = ()  # a board with GP8, GP9 and GP28 free
        check("SD on WS refused", (synth.set_i2s(8, 9), out[-1]), (None, "SD differs from SCK and WS."))
        check("free pins", (synth.set_i2s(8, 28), out[-1]), ((8, 28), "I2S: SCK 8 WS 9 SD 28"))
        del _RecI2S.made[:]
        synth._init_audio()
        made = _RecI2S.made[-1]
        check("the DAC on them", (made["sck"], made["ws"], made["sd"]), (8, 9, 28))
        check("not a number", (synth.set_i2s("x", 1), synth._i2s_pins), ((8, 28), (8, 28)))
        check("mode line", (synth.use_pwm(False), out[-1]), (False, "Audio out: I2S SCK 8 SD 28"))
    finally:
        synth._deinit_audio()
        if saved[0] is None:
            sys.modules.pop("machine", None)
        else:
            sys.modules["machine"] = saved[0]
        synth._i2s_pins = saved[1]
        synth._BUSY_PINS = saved[2]
        synth._use_pwm = True
        del synth.print


# ── tools/stop_refresh.py ───────────────────────


class _DmaMem32:
    # machine.mem32 over the DMA registers: channel ch writes the panel's SPI1
    # data register (None: no channel does), and its CTRL_TRIG reads busy
    # from the busy_at-th read on (None: never)
    def __init__(self, ch, busy_at):
        self.ch = ch
        self.busy_at = busy_at
        self.reads = 0

    def __getitem__(self, addr):
        if self.ch is not None and addr == 0x50000004 + self.ch * 64:
            return 0x40088008
        if self.ch is not None and addr == 0x5000000C + self.ch * 64:
            self.reads += 1
            return 0x04000000 if self.busy_at is not None and self.reads >= self.busy_at else 0
        return 0


class _Panel:
    stops = 0

    def stopRefresh(self):
        _Panel.stops += 1


class _PanelDriver:
    display = _Panel()


class _MemMachine:
    mem32 = None


def test_stop_refresh_only_mid_frame():
    try:
        with open(HERE + "/../tools/stop_refresh.py") as f:
            source = f.read()
    except OSError:  # on the device it ran in front of this file
        return
    saved = (sys.modules.get("machine"), sys.modules.get("picocalc"))
    sys.modules["machine"] = _MemMachine

    def stop(ch, busy_at):
        _MemMachine.mem32 = _DmaMem32(ch, busy_at)
        _Panel.stops = 0
        try:
            exec(source, {})
        except RuntimeError as error:
            return (str(error).split(":")[0], _Panel.stops)
        return ("stopped", _Panel.stops)

    try:
        sys.modules["picocalc"] = _PanelDriver
        check("mid-frame", stop(5, 3), ("stopped", 1))
        check("no channel feeds the panel", stop(None, None), ("no DMA channel feeds the panel", 0))
        check("never busy", stop(5, None), ("the panel's DMA never got busy (stopped already?)", 0))
        del sys.modules["picocalc"]
        check("not a PicoCalc", stop(None, None), ("stopped", 0))
    finally:
        for name, module in (("machine", saved[0]), ("picocalc", saved[1])):
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class _PlayingMusic:
    # the music module while a track plays in the background
    def playing(self):
        return "a"


def test_tones_leave_background_music_alone():
    # The music's DMA owns the speakers' PWM slice: a beep set up there
    # silenced the track for the rest of it, the ► mark still shown (the
    # games' Sound checks the same, test_games.py)
    saved = (sys.modules.get("machine"), sys.modules.get("music"))
    sys.modules["machine"] = _RecMachine
    del _RecPWM.log[:]
    try:
        sys.modules["music"] = _PlayingMusic()
        check("no beep over the music", (synth._play_freq_pwm(880, 10), synth.beep(2, ms=1)), (False, True))
        check("the slice untouched", _RecPWM.log, [])
    finally:
        for name, module in (("machine", saved[0]), ("music", saved[1])):
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


# clock


class _ClockTime:
    # clock_ntp's time module in virtual milliseconds
    ms = 0

    def time(self):
        return _ClockTime.ms // 1000

    def gmtime(self, secs):
        import time

        return time.gmtime(secs)


def test_clock_live():
    # Across the end of EU summer time (2026-10-25 01:00 UTC) and two
    # minute changes.
    import time
    import clock_ntp

    start = 1792889998 * 1000 + 500  # 00:59:58.5 UTC
    switch = 1792890000 * 1000
    stop = switch + 60200  # a key at 01:01:00.2
    Clock = _ClockTime
    Clock.ms = start

    def sleep(ms):
        Clock.ms += ms

    def poll():
        return "q" if Clock.ms >= stop else None

    reads = []

    def offset():
        reads.append(Clock.ms)
        return 2 if Clock.ms < switch else 1

    drawn = []
    out = []
    saved = swap(
        clock_ntp,
        {
            "time": Clock(),
            "_get_offset": offset,
            "_sleep_ms": sleep,
            "_poll_key": poll,
            "_block_rows": lambda rows, row, col, fg: drawn.append((Clock.ms, rows)),
            "_screen_header": lambda title: out.append("<header>"),
            "_title_bar": lambda title: "<" + title + " bar>",
            "print": lambda *args, **kw: out.append("".join(str(a) for a in args)),
        },
    )
    try:
        check("live returns", clock_ntp.live(), True)
    finally:
        unswap(clock_ntp, saved)
    text = "".join(out)

    def digits(secs):
        t = time.gmtime(secs)
        return clock_ntp.big_lines("{:02d}:{:02d}:{:02d}".format(t[3], t[4], t[5]))

    check("zone read once a minute", len(reads), 3)
    check("one draw a second", len(drawn), 63)
    check("each within 50 ms of its second", max(ms % 1000 for ms, rows in drawn[1:]) < 50, True)
    check("summer time to its last second", drawn[1][1], digits(switch // 1000 - 1 + 7200))
    check("winter time from the switch", drawn[2][1], digits(switch // 1000 + 3600))
    check("title bar repainted each minute", text.count("\x1b[1;1H<Clock bar>"), 2)
    check("date line only when it changes", text.count("\x1b[3;1H"), 2)
    check("hint printed once", text.count("any key"), 1)


def _held(key, start, up):
    # a key down from start to up, as the driver gives it: again every 100 ms after 300
    return [(start, key)] + [(t, key) for t in range(start + 300, up, 100)]


def test_piano_keeps_up_with_the_keys():
    # each note blocks for its 200 ms: what is typed meanwhile waits
    import synthesizer as sy

    def play(*typed):
        now = [0]
        typed = sorted(sum(typed, [])) + [(20000, "q")]
        notes = []

        def poll():
            return typed.pop(0)[1] if typed and typed[0][0] <= now[0] else None

        def read():
            now[0] = max(now[0], typed[0][0])
            return typed.pop(0)[1]

        def note(hz, ms):
            notes.append((now[0], names[int(hz)]))
            now[0] += ms

        names = dict([(int(sy._midi_freq((sy._oct + 1) * 12 + semi)), key) for key, semi in sy._KEYS.items()])
        saved = swap(sy, {"_play_freq": note, "_poll_key": poll, "_read_key": read, "_speakers_busy": lambda: False, "_clear_screen": lambda: None, "_screen_header": lambda *a: None, "print": lambda *a, **k: None})
        try:
            sy.piano()
        finally:
            unswap(sy, saved)
        return notes, now[0]

    def tune(*typed):
        return "".join([key for when, key in play(*typed)[0]])

    notes = play(_held("z", 0, 3000))[0]
    check("a held key plays on", len(notes) > 12, True)
    check("and stops when it is let go", notes[-1][0] <= 3200, True)
    notes = play(_held("z", 0, 2000), _held("c", 50, 2000), _held("b", 90, 2000))[0]
    check("three held keys too, soon after", notes[-1][0] <= 2000 + 5 * sy._dur, True)
    notes = play(_held("Z", 0, 1500), [(1600, "x")])[0]
    check("the next key right after it", (notes[-1][1], notes[-1][0] <= 1900), ("x", True))
    check("a double tap plays twice", tune([(0, "z"), (150, "z")]), "zz")
    check("of the next key too", tune([(0, "z"), (20, "x"), (170, "x")]), "zxx")
    check("a run typed ahead", tune([(0, "z"), (50, "x"), (100, "c"), (150, "x"), (190, "z")]), "zxcxz")
    for run in ("zxcvbnm", "zsxdcvgbhnjm", "zxcvbnmnbvcxz", "zzxxccvvbb"):
        for ms in (40, 60, 100):
            check("a quick run, {} ms a key".format(ms), tune([(i * ms, run[i]) for i in range(len(run))]), run)
    for key in ("q", "esc"):
        check("q and Esc at once", play(_held("z", 0, 900), [(950, "x"), (960, key)])[1] <= 1200, True)
    volume = []
    real = swap(sy, {"volume": volume.append})
    try:
        check("another key in its turn", (tune([(0, "z"), (50, "z"), (60, "up"), (70, "x")]), volume), ("zzx", [min(100, sy._vol + 10)]))
    finally:
        unswap(sy, real)


def test_countdown_left_running():
    import clock_ntp as c

    class Music:
        ways = [False, True]  # a track on the screen needs a moment

        def make_way(self):
            return Music.ways.pop(0)

    now = [1000]
    rang = []
    alarms = []
    changed = {"_ticks_ms": lambda: now[0], "_beep": lambda: rang.append(now[0]), "_set_alarm": lambda *a: alarms.append(a)}
    changed.update({"_screen_on": lambda: None, "_activity": lambda: None, "_LEFT_ON": [61000, 60, None]})
    saved = swap(c, changed)
    real = sys.modules.get("music")
    sys.modules["music"] = Music()
    try:
        check("what is left", (c.countdown_left(), c.countdown_line()), (60, "timer: 1 min left"))
        now[0] = 61000
        c._ring()
        check("it waits for the track to stop", (rang, alarms), ([], [(61300, c._ring)]))
        c._ring()
        check("then rings, once", (rang, len(alarms), c.countdown_left()), ([61000], 1, None))
        check("and is said for a while", c.countdown_line(), "timer: 1:00 are over")
        now[0] += c.RANG_MS
        check("not for ever", c.countdown_line(), "")
    finally:
        unswap(c, saved)
        if real is None:
            del sys.modules["music"]
        else:
            sys.modules["music"] = real


def test_alarm():
    import games

    went = []
    saved = swap(pu, {"_ALARM": pu._ALARM})
    try:
        pu.set_alarm(pu.ticks_add(pu.ticks_ms(), 60000), lambda: went.append(1))
        pu.check_alarm(pu.ticks_ms())
        check("not before its time", went, [])
        check("it keeps its module loaded", pu._ALARM[1] in pu.background_work(), True)
        pu.set_alarm(pu.ticks_ms(), lambda: went.append(2))
        pad = games.Pad()
        pad.kbd = None
        real = games._poll_key
        games._poll_key = lambda: None
        try:
            pad.poll()
            pad.poll()
        finally:
            games._poll_key = real
        check("in a game too, once", went, [2])
        pu.set_alarm(pu.ticks_ms(), lambda: 1 / 0)
        pu.check_alarm(pu.ticks_ms())
        check("one that raises is gone", pu._ALARM[0], None)
    finally:
        pu.set_alarm(None, None)
        unswap(pu, saved)


def test_clock_zone_saves():
    import clock_ntp

    saves = []
    ok = [True]
    out = []

    def save(data):
        saves.append(dict(data))
        return ok[0]

    saved = swap(
        clock_ntp,
        {
            "_load_config": lambda: {"utc_offset": 1, "dst": "eu"},
            "_save_config": save,
            "print": lambda *args, **kw: out.append(" ".join(str(a) for a in args)),
        },
    )
    try:
        check("same offset: no flash write", (clock_ntp.set_utc_offset(1), saves), (True, []))
        check("same summer time: no flash write", (clock_ntp.set_dst(True), saves), (True, []))
        ok[0] = False
        check("failed save reported", (clock_ntp.set_utc_offset(0), out[-1]), (False, "UTC offset not saved."))
        check("failed DST save reported", (clock_ntp.set_dst(False), out[-1]), (None, "EU DST not saved."))
        ok[0] = True
        check("new offset saved", (clock_ntp.set_utc_offset(0), saves[-1]), (True, {"utc_offset": 0, "dst": "eu"}))
        check("summer time off saved", (clock_ntp.set_dst(False), saves[-1]), (False, {"utc_offset": 1}))
    finally:
        unswap(clock_ntp, saved)


# system


class _KeyPresses:
    # _key_byte() for the key test: a press's bytes come together, then a
    # pause (a read with a timeout gets None)
    def __init__(self, presses):
        self.presses = list(presses)
        self.tail = []

    def __call__(self, timeout_ms=None):
        if timeout_ms is not None:
            return self.tail.pop(0) if self.tail else None
        press = self.presses.pop(0)
        self.tail = list(press[1:])
        return press[0]


class _LogFile:
    writes = []

    def __init__(self, path, mode):
        self.path = path
        self.mode = mode

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, text):
        _LogFile.writes.append((self.path, self.mode, text))
        return len(text)

    def flush(self):
        pass

    def close(self):
        pass


def test_status_key_log_batches():
    import sys_status

    out = []
    saved = swap(
        sys_status,
        {
            "open": _LogFile,
            "print": lambda *args, **kw: out.append(" ".join(str(a) for a in args)),
            "screen_header": lambda title: None,
        },
    )
    del _LogFile.writes[:]
    try:
        pu._key_byte = _KeyPresses([b"a", b"\x1b[A", b"q"])
        sys_status.keys()
        log = "61               'a'\n1b 5b 41         'up'\n71               'q'\n"
        check("one write at the end", _LogFile.writes, [("keylog.txt", "a", log)])
        del _LogFile.writes[:]
        pu._key_byte = _KeyPresses([b"x"] * 44 + [b"q"])
        sys_status.keys()
        check("a write per 20 keys", [w[2].count("\n") for w in _LogFile.writes], [20, 20, 5])
        del _LogFile.writes[:]
        pu._key_byte = _KeyPresses([b"q"])
        sys_status.keys(log=False)
        check("no log, no write", _LogFile.writes, [])
    finally:
        pu._key_byte = REAL_KEY_BYTE
        unswap(sys_status, saved)


def test_status_colour_samples():
    import sys_status

    out = []
    saved = swap(
        sys_status,
        {
            "print": lambda *args, **kw: out.append(" ".join(str(a) for a in args)),
            "screen_header": lambda title: None,
        },
    )
    try:
        sys_status.colors()
    finally:
        unswap(sys_status, saved)
    black = [n for n in range(16) if pu.paint(" sample ", pu.BLACK, n) in out[n]]
    white = [n for n in range(16) if pu.paint(" sample ", pu.BWHITE, n) in out[n]]
    check("black text on the light colours", black, [7, 10, 11, 13, 14, 15])
    check("white on the rest", white, [0, 1, 2, 3, 4, 5, 6, 8, 9, 12])


def test_status_text_battery():
    saved = (pu.battery, pu.wifi_connected, pu.clock_synced, pu.utc_offset_hours)
    try:
        pu.battery = lambda: (87, True)
        pu.wifi_connected = lambda: True
        pu.clock_synced = lambda: False
        pu.utc_offset_hours = lambda: 0
        pu.refresh_status()
        check("battery labelled", pu.status_text(), "Wi-Fi  Bat 87%+")
        pu.battery = lambda: None
        pu.refresh_status()
        check("no reading, no battery", pu.status_text(), "Wi-Fi")
    finally:
        pu.battery, pu.wifi_connected, pu.clock_synced, pu.utc_offset_hours = saved
        pu.refresh_status()

run(globals())
