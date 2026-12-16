try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for speed (the saved clock at start, and giving it up) and
# batlog (the battery's log and the time left).
#   python3 tests/test_speed.py
#   micropython tests/test_speed.py

import batlog
import speed

TRY = HERE + "/_tmp_try"
LOG = HERE + "/_tmp_bat.csv"


def test_start():
    store = {"mhz": 200, "fast_screen": True}
    set_to = []
    added = []
    changed = {"TRY_FILES": (HERE + "/_tmp_none/try", TRY), "_settings": lambda: store, "_set_setting": lambda k, v: store.update({k: v})}
    changed.update({"apply": lambda mhz, fast: set_to.append((mhz, fast)), "_add_service": added.append})
    saved = swap(speed, changed)
    rm_tmp(TRY)
    try:
        check("the saved speed", (speed.start(), set_to, len(added)), ("", [(200, True)], 1))
        speed.settle()
        speed.start()
        speed.start()
        check("two starts that did not settle still try", len(set_to), 3)
        said = speed.start()
        check("the third gives it up and says so", ("back to 150" in said, len(set_to)), (True, 3))
        check("for good", store, {"mhz": 150, "fast_screen": False})
        check("and is as made from then on", (speed.start(), len(set_to)), ("", 3))
        store["mhz"] = 999
        check("a speed it does not know", (speed.start(), len(set_to)), ("", 3))
    finally:
        unswap(speed, saved)
        rm_tmp(TRY)


def test_settled():
    removed = []
    saved = swap(speed, {"settle": lambda: removed.append(1), "_STARTED": [1000]})
    try:
        mod = sys.modules["speed"]
        check("not yet", (speed._settled(1000 + speed.SETTLED_MS - 1, True), removed), (True, []))
        check("then it holds", (speed._settled(1000 + speed.SETTLED_MS, True), removed), (False, [1]))
        sys.modules["speed"] = mod
    finally:
        unswap(speed, saved)


def test_refused():
    saved = swap(speed, {"_speakers_busy": lambda: True})
    try:
        check("not under the music", speed.apply(200), False)
    finally:
        unswap(speed, saved)
    check("not any number", speed.apply(250), False)


def _left(rows):
    with open(LOG, "w") as f:
        f.write(batlog.HEAD)
        for up, level, charging in rows:
            f.write("0,{},{},{},150,9,0,1000,menu\n".format(up, level, charging))
    saved = swap(batlog, {"FILE": LOG})
    try:
        return batlog.left()
    finally:
        unswap(batlog, saved)


def test_time_left():
    cases = (
        ("ten points in an hour", [(0, 90, 0), (30, 85, 0), (60, 80, 0)], 480),
        ("too little yet", [(0, 90, 0), (60, 85, 0)], None),
        ("charging", [(0, 90, 0), (60, 70, 0), (61, 71, 1)], None),
        ("from the last charge on", [(0, 50, 0), (9, 90, 1), (10, 90, 0), (110, 80, 0)], 800),
        ("from this start on", [(500, 99, 0), (1, 90, 0), (51, 80, 0)], 400),
        ("no line", [], None),
        ("a point back up is no charge", [(0, 90, 0), (30, 80, 0), (31, 81, 0), (60, 70, 0)], 210),
    )
    for name, rows, want in cases:
        check(name, _left(rows), want)
    rm_tmp(LOG)
    saved = swap(batlog, {"FILE": LOG})
    try:
        check("no file", batlog.left(), None)
    finally:
        unswap(batlog, saved)


def test_log():
    lines = []
    info = [(80, False)]
    busy = [False]
    changed = {"write": lines.append, "_battery": lambda: info[0], "_speakers_busy": lambda: busy[0], "_LAST": [None] * 3}
    changed["_clock_synced"] = lambda: False
    saved = swap(batlog, changed)
    try:
        batlog.app("News")
        batlog._service(0, False)
        check("only while a key is waited for", lines, [])
        batlog._service(1000, True)
        batlog._service(62000, True)
        check("nothing new, nothing written", len(lines), 1)
        check("what a line says", (lines[0][:7], lines[0].strip()[-5:]), ("0,0,80,", ",News"))
        info[0] = (79, False)
        batlog._service(63000, True)
        check("looks once a minute", len(lines), 1)
        batlog._service(125000, True)
        check("a change is written", len(lines), 2)
        batlog._service(125000 + batlog.WRITE_MS, True)
        check("and every five minutes anyway", len(lines), 3)
        busy[0] = True
        batlog._service(10**7, True)
        check("not while music plays", len(lines), 3)
        check("the service stays", batlog._service(10**7, True), True)
    finally:
        unswap(batlog, saved)
        batlog.app("")


def test_log_file():
    old = LOG.replace(".csv", ".old.csv")
    saved = swap(batlog, {"FILE": LOG, "MAX_BYTES": 70})
    rm_tmp(LOG)
    rm_tmp(old)
    try:
        batlog.write("1,2\n")
        batlog.write("3,4\n" * 3)
        with open(LOG) as f:
            check("a head, then the lines", f.read(), batlog.HEAD + "1,2\n" + "3,4\n" * 3)
        batlog.write("5,6\n")
        with open(LOG) as f:
            check("too long: a new one", f.read(), batlog.HEAD + "5,6\n")
        check("the old one kept", os.stat(old)[6] > 70, True)
    finally:
        unswap(batlog, saved)
        rm_tmp(LOG)
        rm_tmp(old)


run(globals())
