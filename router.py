"""The router's own view of the line: is the internet up, since when, how fast
the line is and what goes through it now. A FRITZ!Box says so to anyone on its
network over UPnP (port 49000), with no password; nothing is changed there.
The public address it also offers is neither asked for nor shown."""

import gc

import pico_net as _net
from pico_utils import check_wifi as _check_wifi, clean as _clean, drawn as _drawn
from pico_utils import footer as _footer, net_error as _net_error, read_key as _read_key
from pico_utils import screen_header as _screen_header, wait_key as _wait_key
from pico_utils import BCYAN, BGREEN, BLUE, BRED, BWHITE, BYELLOW, GREY


MODULE_VERSION = "2026-12-18.1"
PORT = 49000
REFRESH_MS = 3000  # how often the router's own figures move
LINE_TURNS = 20  # the line itself is asked again every so many readings
HISTORY = 71  # readings in the graph, three and a half minutes
_LINK = "urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1"
_IP = "urn:schemas-upnp-org:service:WANIPConnection:1"
_QUIT = ("q", "Q", "esc", "eof", "left")


def _number(text):
    try:
        return int(text)
    except ValueError:
        return 0


def gateway():
    import network

    return network.WLAN(network.STA_IF).ifconfig()[2]


def line(host):
    """What does not change by the second: (up, seconds up, kind, down and up
    bits a second the line allows)."""
    base = "http://{}:{}/igdupnp/control/".format(host, PORT)
    text = _net.soap(base + "WANIPConn1", _IP, "GetStatusInfo")
    up = _net.xml_value(text, "NewConnectionStatus") == "Connected"
    since = _number(_net.xml_value(text, "NewUptime"))
    text = _net.soap(base + "WANCommonIFC1", _LINK, "GetCommonLinkProperties")
    return (
        up,
        since,
        _clean(_net.xml_value(text, "NewWANAccessType"))[:20],
        _number(_net.xml_value(text, "NewLayer1DownstreamMaxBitRate")),
        _number(_net.xml_value(text, "NewLayer1UpstreamMaxBitRate")),
    )


def traffic(host):
    """(down, up) bits a second right now."""
    url = "http://{}:{}/igdupnp/control/WANCommonIFC1".format(host, PORT)
    text = _net.soap(url, _LINK, "GetAddonInfos")
    return 8 * _number(_net.xml_value(text, "NewByteReceiveRate")), 8 * _number(_net.xml_value(text, "NewByteSendRate"))


def model(host):
    response = _net.get("http://{}:{}/igddesc.xml".format(host, PORT), timeout=5)
    if response.status_code != 200:
        response.close()
        raise OSError("HTTP {}".format(response.status_code))
    return _clean(_net.xml_value(response.text, "modelName"))[:30]


# ── words ───────────────────────────────────────


def speed(bits):
    """A rate in a few characters: 850 kbit, 20.7 Mbit."""
    if bits < 1000000:
        return "{} kbit".format(bits // 1000)
    if bits < 100000000:
        return "{}.{} Mbit".format(bits // 1000000, bits // 100000 % 10)
    return "{} Mbit".format(bits // 1000000)


def since(seconds):
    if seconds >= 86400:
        return "{}d {}h".format(seconds // 86400, seconds // 3600 % 24)
    return "{}h {}m".format(seconds // 3600, seconds // 60 % 60)


# ── screen ──────────────────────────────────────


def _draw_state(gfx, name, state):
    # state: line()'s answer, None when the router stopped answering
    import icons

    up = state is not None and state[0]
    gfx.card(6, 32, 308, 60)
    gfx.icon(icons.WIFI if up else icons.STORM, 18, 50, BGREEN if up else BRED)
    gfx.title(name or "Router", 56, 40)
    words = "It does not answer" if state is None else "Internet up for " + since(state[1]) if up else "No internet"
    gfx.text(words, 56, 60, BGREEN if up else BRED)
    if state is not None:
        gfx.text(state[2] + " line", 56, 74, GREY)


def _draw(gfx, name, state):
    _draw_state(gfx, name, state)
    _, _, _, down_max, up_max = state
    gfx.card(6, _GRAPH_Y, 308, _GRAPH_H)
    for i, (label, most) in enumerate((("Download", down_max), ("Upload", up_max))):
        y = 98 + i * 62
        gfx.card(6, y, 308, 56)
        gfx.text(label, 18, y + 8, GREY)
        if most:
            gfx.right("of " + speed(most), 302, y + 8, GREY)


_GRAPH_Y = 222
_GRAPH_H = 74


def _draw_graph(gfx, past):
    # The readings so far, the newest on the right: download as columns,
    # upload as a mark over them, on one scale.
    y, h = _GRAPH_Y + 18, _GRAPH_H - 24
    gfx.fill_rect(18, _GRAPH_Y + 4, 284, _GRAPH_H - 8, BLUE)
    top = max(max(pair) for pair in past) or 1
    gfx.text("last minutes", 18, _GRAPH_Y + 4, GREY)
    gfx.right("top " + speed(top), 302, _GRAPH_Y + 4, GREY)
    x = 302 - 4 * len(past)
    for down, up in past:
        high = down * h // top
        gfx.fill_rect(x, y + h - high, 3, high, BCYAN)
        gfx.fill_rect(x, y + h - 2 - up * (h - 2) // top, 3, 2, BYELLOW)
        x += 4


def _draw_traffic(gfx, state, now):
    for i, (bits, most, color) in enumerate(((now[0], state[3], BCYAN), (now[1], state[4], BYELLOW))):
        y = 98 + i * 62
        gfx.fill_rect(18, y + 20, 284, 30, BLUE)
        gfx.title(speed(bits), 18, y + 20, BWHITE)
        gfx.meter(18, y + 42, 284, min(1, bits / most) if most else 0, color, 6)


def show():
    """The router's screen, its traffic looked at every few seconds."""
    _screen_header("Router")
    if not _check_wifi():
        _wait_key()
        return None
    print("Asking the router ...")
    gc.collect()
    try:
        host = gateway()
        state = line(host)
        name = model(host)
        now = traffic(host)
    except (OSError, ValueError) as error:
        print("It does not say ({}).".format(_net_error(error)))
        print("This screen reads a FRITZ!Box.")
        _wait_key()
        return None
    gfx = _drawn()
    if gfx is None:
        print("{}: internet {}".format(name, "up " + since(state[1]) if state[0] else "down"))
        print("Line {}: {} down, {} up".format(state[2], speed(state[3]), speed(state[4])))
        print("Now: {} down, {} up".format(speed(now[0]), speed(now[1])))
        return state
    _screen_header("Router")
    _footer((("q", "back"),))
    _draw(gfx, name, state)
    past = []
    seen = state
    turns = 0
    while True:
        past.append(now)
        del past[:-HISTORY]
        _draw_traffic(gfx, state, now)
        _draw_graph(gfx, past)
        try:
            if _read_key(REFRESH_MS) in _QUIT:
                return state
        except KeyboardInterrupt:
            return state
        was = seen
        try:
            now = traffic(host)
            turns += 1
            if seen is None or turns % LINE_TURNS == 0:
                seen = line(host)
        except (OSError, ValueError):
            now, seen = (0, 0), None
        if seen is not None and seen[3:] != state[3:]:  # a new sync, another speed
            state = seen
            _draw(gfx, name, state)
        elif seen != was:
            _draw_state(gfx, name, seen)


# ── standard ────────────────────────────────────


def ver():
    print("router:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Router (a FRITZ!Box, no password) --")
    print("show()  s()   Internet, line, traffic now")


def h():
    return help()


s = show
