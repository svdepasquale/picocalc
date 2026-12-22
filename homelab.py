"""Homelab: the machines (up or not; those set up for it switched on and off
from here), a cluster's gauges and alerts from Prometheus or Grafana Cloud,
GitHub's open pull requests and failed checks. Everything is read only but a
machine's two keys: w, the wake-up packet, and o, a signed request to the
machine's own listener. What to look at is in homelab_config.json (README,
Homelab): each part is left out when it is not there."""

import gc
import json

from pico_utils import check_wifi as _check_wifi, clean as _clean, clip as _clip, drawn as _drawn
from pico_utils import confirm as _confirm, notice as _notice, sleep_ms as _sleep_ms
from pico_utils import footer as _footer, http_module as _http_module, load_json
from pico_utils import net_error as _net_error, paint as _paint, poll_key as _poll_key
from pico_utils import read_key as _read_key, screen_header as _screen_header
from pico_utils import select_list as _select_list, wait_key as _wait_key
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms, wrap_text as _wrap_text
from pico_utils import clock_synced as _clock_synced, local_time as _local_time, update_header as _update_header
from pico_utils import screen_is_off as _screen_is_off, wifi_connected as _wifi_connected
from pico_utils import BCYAN, BGREEN, BLUE, BRED, BWHITE, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-22.1"
CONFIG_FILE = "homelab_config.json"
GITHUB_URL = "https://api.github.com/graphql"
MAX_BODY = 24576
BOX_TIMEOUT_S = 2
FRESH_MS = 120000  # looked at again when older
LOOK_MS = 5000  # how often it sees whether they are, left open
MAX_BOXES = 2
_PARTS = tuple(range(MAX_BOXES)) + ("values", "github")  # what a look asks for
_QUIT = ("q", "Q", "esc", "eof", "left")
_STOPS = _QUIT + ("r", "w", "o", "d")
OFF_PORT = 8765  # where a box's own listener takes the shutdown request
ANSWER_S = 12  # it looks at what runs on the box before it answers
AWAY = "on another network"
WAKE_S = 120  # looked at for so long after the wake-up packet
DOWN_S = 120  # and after a shutdown
LET_GO_MS = 500  # no key for this long before a question that a held key could answer
# What is asked when the config names no query of its own: node_exporter, and
# kube-state-metrics for the counts. Gauges are percentages; counts are good
# at 0.
GAUGES = (
    ("CPU", '100 * (1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])))'),
    ("Memory", "100 * (1 - sum(node_memory_MemAvailable_bytes) / sum(node_memory_MemTotal_bytes))"),
    ("Disk", '100 * max(1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})'),
)
# "or 0 * count(...)": none is good only where the metric itself is there;
# without its exporter the count stays empty. Alerts have no series at all
# while nothing fires. The third text lists what was counted (d): the labels
# it leaves are what is shown.
COUNTS = (
    (
        "alerts",
        'count({__name__=~"ALERTS|GRAFANA_ALERTS",alertstate="firing"}) or vector(0)',
        'count by (alertname) ({__name__=~"ALERTS|GRAFANA_ALERTS",alertstate="firing"})',
    ),
    (
        "pods down",
        'count(kube_pod_status_ready{condition="false"} * on(namespace,pod) group_left()'
        ' (kube_pod_status_phase{phase="Running"} == 1) == 1) or 0 * count(kube_pod_status_ready)',
        'count by (namespace,pod) (kube_pod_status_ready{condition="false"} * on(namespace,pod) group_left()'
        ' (kube_pod_status_phase{phase="Running"} == 1) == 1)',
    ),
    (
        "unhealthy",
        'count(argocd_app_info{health_status!="Healthy"}) or 0 * count(argocd_app_info)',
        'count by (name,health_status) (argocd_app_info{health_status!="Healthy"})',
    ),
)
_GITHUB_QUERY = (
    'query{search(query:"is:pr is:open user:@me archived:false",type:ISSUE,first:20){issueCount nodes{'
    "... on PullRequest{title number repository{name} commits(last:1){nodes{commit{statusCheckRollup{state}}}}}}}"
    " viewer{repositories(first:25,ownerAffiliations:OWNER,isArchived:false,orderBy:{field:PUSHED_AT,direction:DESC})"
    "{nodes{name defaultBranchRef{target{... on Commit{statusCheckRollup{state}}}}}}}}"
)
# What was last read: boxes (up or not), notes (what a box says of itself),
# values, github, and when: at (ticks), time (for the header).
_STATE = {}


def _fresh():
    at = _STATE.get("at")
    return at is not None and 0 <= _ticks_diff(_ticks_ms(), at) < FRESH_MS


def _can_ask():
    # by itself: with somebody looking, and a link for the answers
    return not _screen_is_off() and _wifi_connected()


# ── the machines ────────────────────────────────


def box_up(host, port=22):
    """True when something at host answers on port, also with a refusal."""
    import socket

    sock = None
    try:
        address = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
        sock = socket.socket(address[0], socket.SOCK_STREAM)
        sock.settimeout(BOX_TIMEOUT_S)
        sock.connect(address[-1])
        return True
    except OSError as error:
        return bool(error.args) and error.args[0] in (104, 111, 61)  # reset, refused
    finally:
        if sock is not None:
            sock.close()


def magic_packet(mac):
    """Wake-on-LAN's packet for a MAC address, None for a bad one."""
    import binascii

    digits = mac.replace(":", "").replace("-", "")
    try:
        raw = binascii.unhexlify(digits)
    except ValueError:
        return None
    return b"\xff" * 6 + raw * 16 if len(raw) == 6 else None


def _broadcast(address, mask):
    parts = []
    for a, m in zip(address.split("."), mask.split(".")):
        parts.append(str(int(a) | (255 - int(m))))
    return ".".join(parts)


def wake(mac):
    """Send the wake-up packet to the network the PicoCalc is on."""
    import network
    import socket

    packet = magic_packet(mac)
    if packet is None:
        return False
    info = network.WLAN(network.STA_IF).ifconfig()
    to = _broadcast(info[0], info[1])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if hasattr(socket, "SO_BROADCAST"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for _ in range(3):
            for port in (9, 7):
                sock.sendto(packet, (to, port))
            _sleep_ms(100)
    finally:
        sock.close()
    return True


def _sign(key, text):
    # HMAC-SHA256 in hex: the firmware has hashlib, not hmac
    import binascii
    import hashlib

    key = key.encode()
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + bytes(64 - len(key))
    inner = hashlib.sha256(bytes([b ^ 0x36 for b in key]))
    inner.update(text.encode())
    outer = hashlib.sha256(bytes([b ^ 0x5C for b in key]))
    outer.update(inner.digest())
    return binascii.hexlify(outer.digest()).decode()


def _off_key(box):
    """The key of a box that can be switched off from here, or None."""
    off = box.get("off")
    key = off.get("key") if isinstance(off, dict) else None
    return key if isinstance(key, str) and key else None


def _open(host, port):
    import socket

    address = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
    sock = socket.socket(address[0], socket.SOCK_STREAM)
    try:
        sock.settimeout(BOX_TIMEOUT_S)
        sock.connect(address[-1])
        sock.settimeout(ANSWER_S)
    except OSError:
        sock.close()
        raise
    return sock


def ask_box(box, command):
    """One request to the box's listener: "status", "off" (refused while the
    box is in use) or "force". The lines of its answer, none when it took the
    request and nothing came back; OSError or ValueError with the reason when
    it was not asked. The box sends a number used once and the request comes
    back signed with it: the key never travels, and a request heard on the
    network is worth nothing later."""
    try:
        port = int(box["off"].get("port") or OFF_PORT)
    except (TypeError, ValueError):
        raise ValueError("its port is not a number")
    sock = _open(str(box["host"]), port)
    try:
        stream = sock.makefile("rb")
        hello = stream.readline(80).decode().split()
        if len(hello) != 3 or hello[:2] != ["box", "1"]:
            raise ValueError("not the listener it should be")
        line = "{} {}\n".format(command, _sign(_off_key(box), hello[2] + " " + command))
        sock.sendall(line.encode())
        lines = []
        try:
            while len(lines) < 12:
                line = stream.readline(160)
                if not line:
                    break
                lines.append(_clean(line.decode()).strip())
        except (OSError, ValueError):  # cut off: what came stands
            if command == "status":  # but half of it would say idle
                raise
    finally:
        sock.close()
    if lines and lines[0] == "refused":
        raise ValueError("it refuses the key")
    return lines


def _since(seconds):
    # how long it has been on, in two units at most
    minutes = seconds // 60
    if minutes < 60:
        return "{} min".format(minutes)
    if minutes < 1440:
        return "{} h {} min".format(minutes // 60, minutes % 60)
    return "{} d {} h".format(minutes // 1440, minutes // 60 % 24)


def _reasons(lines):
    # "- a game is running: ..." per line
    return [line[2:] if line.startswith("- ") else line for line in lines if line]


def _status(box):
    # (seconds it has been on, why it is in use); ValueError for anything else
    lines = ask_box(box, "status")
    words = lines[0].split() if lines else []
    if len(words) != 2 or words[0] != "on" or not words[1].isdigit():
        raise ValueError("no answer from it")
    return int(words[1]), _reasons(lines[1:])


def _near(host):
    """False when host is an address outside the network the PicoCalc is on
    (the phone's hotspot, a second router): the wake-up packet, a broadcast,
    does not get there. True when it cannot be told."""
    try:
        import network

        mine, mask = network.WLAN(network.STA_IF).ifconfig()[:2]
        parts = [[int(part) for part in address.split(".")] for address in (host, mine, mask)]
        return all([a & m == b & m for a, b, m in zip(*parts)])
    except Exception:
        return True


def box_note(box):
    """What a box that can be switched off says of itself: (the words, whether
    it is in use); (why it cannot be asked, None)."""
    try:
        uptime, reasons = _status(box)
    except (OSError, ValueError) as error:
        return "can't ask it: " + _clean(_net_error(error)), None
    if not reasons:
        return "idle, on for " + _since(uptime), False
    more = " (+{})".format(len(reasons) - 1) if len(reasons) > 1 else ""
    return _clip("in use: " + reasons[0], 42 - len(more)) + more, True


# ── Prometheus ──────────────────────────────────


def _quote(text):
    # for a form: everything but letters and digits as %XX
    out = []
    for byte in text.encode():
        if 48 <= byte <= 57 or 65 <= byte <= 90 or 97 <= byte <= 122:
            out.append(chr(byte))
        else:
            out.append("%{:02X}".format(byte))
    return "".join(out)


def _queries(config):
    metrics = config["metrics"]
    return list(metrics.get("gauges") or GAUGES)[:3], list(metrics.get("counts") or COUNTS)[:3]


def _metrics_headers(source):
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if source.get("token"):
        import binascii

        pair = "{}:{}".format(source.get("user", ""), source["token"])
        headers["Authorization"] = "Basic " + binascii.b2a_base64(pair.encode()).decode().strip()
    return headers


def metrics(config):
    """The gauges' and counts' values in one request, None for one without:
    each query's answer is labelled with its place."""
    source = config["metrics"]
    gauges, counts = _queries(config)
    queries = [item[1] for item in gauges + counts]
    parts = ['label_replace(({}),"p","{}","","")'.format(query, i) for i, query in enumerate(queries)]
    data = _ask(source["url"].rstrip("/") + "/api/v1/query", _metrics_headers(source), "query=" + _quote(" or ".join(parts)))
    values = [None] * len(queries)
    for row in data["data"]["result"]:
        try:
            value = float(row["value"][1])
            if value - value == 0:  # not NaN, not infinite
                values[int(row["metric"]["p"])] = value
        except (KeyError, ValueError, IndexError, TypeError):
            pass
    return values


def counted(config):
    """What the counts counted, where they have a third text: [(the count's
    name, [the labels of each series, as text])]."""
    source = config["metrics"]
    wanted = [item for item in _queries(config)[1] if len(item) > 2 and item[2]]
    parts = ['label_replace(({}),"p","{}","","")'.format(item[2], i) for i, item in enumerate(wanted)]
    found = [[] for _ in wanted]
    if parts:
        data = _ask(source["url"].rstrip("/") + "/api/v1/query", _metrics_headers(source), "query=" + _quote(" or ".join(parts)))
        for row in data["data"]["result"]:
            labels = row["metric"]
            names = sorted([name for name in labels if name not in ("p", "__name__")])
            text = _clean(" ".join([str(labels[name]) for name in names]))
            if wanted[int(labels["p"])] in COUNTS and float(row["value"][1]) > 1:
                text += " (x{})".format(int(float(row["value"][1])))
            found[int(labels["p"])].append(text)
    return [(str(item[0]), sorted(lines)) for item, lines in zip(wanted, found)]


def _ask(url, headers, body):
    # A POST's JSON answer; OSError or ValueError with the reason
    response = _http_module().post(url, data=body, headers=headers, timeout=15, max_bytes=MAX_BODY)
    try:
        if response.status_code in (401, 403):
            raise ValueError("the token is refused")
        if response.status_code != 200:
            raise ValueError("HTTP {}".format(response.status_code))
        return response.json()
    finally:
        response.close()
        gc.collect()


# ── GitHub ──────────────────────────────────────


def _check(node):
    # SUCCESS, FAILURE, ERROR, PENDING... of a commit, "" without checks
    rollup = node.get("statusCheckRollup") if isinstance(node, dict) else None
    return str(rollup.get("state") or "") if isinstance(rollup, dict) else ""


def github(config):
    """(open pull requests, [(repository, number, title, state)], [repository
    whose default branch fails], whether the token could read the checks)."""
    headers = {"Authorization": "Bearer " + config["github"]["token"], "Content-Type": "application/json"}
    answer = _ask(GITHUB_URL, headers, json.dumps({"query": _GITHUB_QUERY}))
    data = answer.get("data")
    if not data:
        errors = answer.get("errors") or [{}]
        raise ValueError(_clip(_clean(errors[0].get("message", "no data")), 40))
    readable = not answer.get("errors")
    pulls = []
    for node in data["search"]["nodes"]:
        if not node:
            continue
        commits = node["commits"]["nodes"]
        # A commit the token may not read comes as null, beside the errors
        state = _check(commits[0].get("commit")) if commits and commits[0] else ""
        pulls.append((_clean(node["repository"]["name"]), node["number"], _clean(node["title"]), state))
    failed = []
    seen = False  # the pull requests' checks say nothing of the branches'
    for node in data["viewer"]["repositories"]["nodes"]:
        branch = node.get("defaultBranchRef") if node else None
        state = _check(branch.get("target")) if branch else ""
        seen = seen or bool(state)
        if state in ("FAILURE", "ERROR"):
            failed.append(_clean(node["name"]))
    return data["search"]["issueCount"], pulls, failed, readable and seen


# ── screen ──────────────────────────────────────

_BOX_H = 30
_NOTE_H = 12  # more for a box with a line about itself
_STATES = {"SUCCESS": ("ok", BGREEN), "PENDING": ("running", BYELLOW), "EXPECTED": ("running", BYELLOW), "": ("", GREY)}


def _boxes(config):
    boxes = config.get("boxes")
    return [box for box in boxes if isinstance(box, dict) and box.get("host")][:MAX_BOXES] if isinstance(boxes, list) else []


def _name(box):
    return _clean(box.get("name") or box["host"])


def _box_high(box):
    return _BOX_H + (_NOTE_H if _off_key(box) else 0)


def _box_key(box, up):
    """The key a box takes in this state, (key, what it does), or None: the
    card says it, so it is plain which machine it is for."""
    if up is False and box.get("mac"):
        return "w", "switch on"
    if up is True and _off_key(box):
        return "o", "switch off"
    return None


def _box_words(up):
    # up: None while asked, True, False, or a text (switching on 12 s; AWAY)
    if type(up) is str:
        return up, GREY if up == AWAY else BYELLOW
    return ("asking ...", GREY) if up is None else ("on", BGREEN) if up else ("no answer", GREY)


def _draw_box(gfx, y, box, up, note):
    import icons

    words, tint = _box_words(up)
    gfx.card(6, y, 308, _box_high(box) - 4)
    gfx.icon(icons.SERVER, 12, y + 1, tint)
    x = 302
    key = _box_key(box, up)
    if key:
        x -= gfx.keys_width((key,))
        gfx.key_bar((key,), x, y + 6, WHITE, BLUE)
        x -= 10
    x = gfx.right(words, x, y + 6, tint)
    gfx.title(_clip(_name(box), max(1, (x - 54) // 8)), 46, y + 5)
    if note and up is True:
        gfx.text(_clip(note[0], 42), 46, y + 24, BYELLOW if note[1] else GREY)


def _draw_values(gfx, y, config, values):
    # Gauges as bars, then the counts side by side. values: None while asked,
    # a text when it failed
    gauges, counts = _queries(config)
    gfx.card(6, y, 308, 62)
    if type(values) is str:
        gfx.text("Metrics: " + values[:38], 16, y + 25, BYELLOW)
        values = None
    else:
        for i, item in enumerate(gauges):
            value = values[i] if values else None
            at = y + 7 + i * 18
            gfx.text(str(item[0])[:9], 16, at, GREY)
            share = min(1, max(0, (value or 0) / 100))
            gfx.meter(80, at + 3, 180, share, BGREEN if share < 0.8 else BYELLOW if share < 0.9 else BRED, 7)
            gfx.right("{}%".format(int(value + 0.5)) if value is not None else "n/a" if values else "...", 302, at, BWHITE)
    y += 66
    for i, item in enumerate(counts):
        value = values[len(gauges) + i] if values else None
        x = 6 + i * 104
        gfx.card(x, y, 100, 36)
        if value is not None:
            gfx.title(str(int(value)), x + 10, y + 10, BGREEN if value == 0 else BRED)
        gfx.right(str(item[0])[:10], x + 92, y + 12, GREY if not value else BWHITE)


def _draw_github(gfx, y, state):
    import icons

    high = 296 - y
    gfx.card(6, y, 308, high)
    gfx.icon(icons.GITHUB, 12, y + 4, BWHITE)
    if state is None:
        gfx.text("asking GitHub ...", 46, y + 10, GREY)
        return
    if type(state) is str:
        gfx.text("GitHub: " + state[:36], 46, y + 10, BYELLOW)
        return
    count, pulls, failed, readable = state
    words = "no open pull request" if not count else "1 open pull request" if count == 1 else "{} open pull requests".format(count)
    gfx.text(words, 46, y + 4, BWHITE)
    if failed:
        gfx.text(_clip("failing: " + ", ".join(failed), 42), 46, y + 17, BRED)
    elif readable:
        gfx.text("every main branch is fine", 46, y + 17, BGREEN)
    else:
        gfx.text("no checks seen: can the token read them?", 46, y + 17, GREY)
    at = y + 34
    for repo, number, title, check in pulls:
        if at + 12 > y + high - 2:
            break
        word, color = _STATES.get(check, ("failed", BRED))
        gfx.fill_rect(14, at + 3, 6, 6, color)
        x = gfx.text("{} #{}".format(_clip(repo, 16), number), 26, at, BCYAN) + 8
        gfx.text(_clip(title, (308 - x) // 6), x, at, WHITE)
        at += 13


class _Screen:
    # Where each part is, and what it says

    def __init__(self, config, gfx):
        self.config = config
        self.gfx = gfx
        self.boxes = _boxes(config)
        self.box_y = []
        y = 30
        for box in self.boxes:
            self.box_y.append(y)
            y += _box_high(box)
        self.values_y = y
        self.github_y = self.values_y + (106 if config.get("metrics") else 0)
        self.old = set()  # what is on the screen and to be asked again
        self.asked = _ticks_ms()  # when the last look began

    def draw(self):
        _screen_header("Homelab", note=_STATE.get("time", ""))
        self.keys()
        for i in range(len(self.boxes)):
            self.part("box", i)
        self.part("values")
        self.part("github")
        if not (self.config.get("metrics") or self.config.get("github")):
            words = "Metrics and GitHub: see the README"
            if self.gfx is None:
                print(words)
            else:
                self.gfx.center(words, 180, GREY)

    def keys(self):
        # The boxes' own keys are on their cards; d only with something to list
        keys = (("r", "refresh"),)
        if self.trouble():
            keys += (("d", "details"),)
        if self.config.get("github"):
            keys += (("p", "pull requests"),)
        _footer(keys + (("q", "back"),))

    def trouble(self):
        """True when a count that can be listed is not 0."""
        values = _STATE.get("values")
        if type(values) is not list or not self.config.get("metrics"):
            return False
        gauges, counts = _queries(self.config)
        return any([len(item) > 2 and bool(item[2]) and bool(value) for item, value in zip(counts, values[len(gauges) :])])

    def part(self, name, i=0):
        gfx = self.gfx
        if name == "box":
            box = self.boxes[i]
            up = (_STATE.get("boxes") or {}).get(i)
            note = (_STATE.get("notes") or {}).get(i)
            if gfx is None:
                key = _box_key(box, up)
                print("{}: {}{}".format(_name(box), _box_words(up)[0], " ({}: {})".format(*key) if key else ""))
                if note and up is True:
                    print("  " + note[0])
            else:
                _draw_box(gfx, self.box_y[i], box, up, note)
        elif name == "values" and self.config.get("metrics"):
            values = _STATE.get("values")
            if gfx is not None:
                _draw_values(gfx, self.values_y, self.config, values)
            elif type(values) is list:
                gauges, counts = _queries(self.config)
                for item, value in zip(gauges + counts, values):
                    print("{}: {}".format(item[0], "n/a" if value is None else int(value + 0.5)))
            else:
                print("Metrics:", values or "...")
        elif name == "github" and self.config.get("github"):
            state = _STATE.get("github")
            if gfx is not None:
                _draw_github(gfx, self.github_y, state)
            elif type(state) is tuple:
                for line in _pull_lines(state):
                    print(line)
            else:
                print("GitHub:", state or "...")

    def up(self, box):
        try:
            return box_up(str(box["host"]), int(box.get("port", 22)))
        except (TypeError, ValueError):  # a port that is no number
            return False

    def down(self, box):
        # What a box that does not answer is: w can do nothing from elsewhere
        return False if _near(str(box["host"])) else AWAY

    def note(self, i):
        """Draw box i, then ask it about itself if it can be asked."""
        self.part("box", i)
        if _STATE["boxes"][i] is True and _off_key(self.boxes[i]):
            _STATE["notes"][i] = box_note(self.boxes[i])
            self.part("box", i)

    def which(self, key):
        """The box a key is for: the one whose card shows it, asked when both
        do. None for none."""
        ups = _STATE.get("boxes") or {}
        able = [i for i, box in enumerate(self.boxes) if (_box_key(box, ups.get(i)) or ("",))[0] == key]
        if len(able) < 2:
            return able[0] if able else None
        at = _select_list("Switch on" if key == "w" else "Switch off", [_name(self.boxes[i]) for i in able])
        self.draw()
        return None if at is None else able[at]

    def wait(self, i, up, words, limit_s):
        """Look at box i until it answers (up) or stops to, its card counting
        the seconds. True once it did, False after limit_s, else the key that
        ended the wait."""
        start = _ticks_ms()
        seen = 0
        while True:
            passed = _ticks_diff(_ticks_ms(), start) // 1000
            _STATE["boxes"][i] = "{} {} s".format(words, passed)
            self.part("box", i)
            # a box on its way down may miss one connection and take the next
            seen = seen + 1 if self.up(self.boxes[i]) == up else 0
            if seen >= (1 if up else 2):
                return True
            # after the look: the PIN lock may have held the wait past its end
            if passed >= limit_s and not seen:
                return False
            key = _read_key(1000)
            if key in _QUIT or key == "r":
                return key

    def wake(self, i):
        """Switch box i on and look at it until it answers."""
        box = self.boxes[i]
        try:
            problem = "" if wake(str(box["mac"])) else "Its MAC address in the config is not one."
        except OSError as error:
            problem = "Not sent: " + _clean(_net_error(error))
        if problem:
            _notice(problem)
            self.draw()
            return None
        done = self.wait(i, True, "switching on", WAKE_S)
        if type(done) is str:
            return self.left(i, done)
        _STATE["boxes"][i] = done
        self.note(i)
        if done is False:
            _notice("No answer from {} yet.".format(_name(box)), "After a power cut it may need its own button once.")
            self.draw()
        return None

    def left(self, i, key):
        # A wait ended by a key: box i is neither on nor off, and the next
        # time everything is asked again
        _STATE["boxes"][i] = None
        _STATE.pop("at", None)
        return key

    def agreed(self, name, reasons):
        """The y to switch a box off; two of them while it is in use."""
        questions = (("Switch {} off?", "It is not in use."),)
        if reasons:
            detail = "\n".join([_clip(reason, 80) for reason in reasons[:3]])
            questions = (("{} is in use. Switch it off?", detail), ("Really switch {} off?", "What runs on it ends there."))
        for question, detail in questions:
            _let_go()
            agreed = _confirm(question.format(name), detail)
            self.draw()
            if not agreed:
                return False
        return True

    def switch_off(self, i):
        """Ask, then ask box i to shut down and look at it until it has."""
        box = self.boxes[i]
        name = _name(box)
        _STATE["notes"][i] = ("asking ...", None)
        self.part("box", i)
        try:
            reasons = _status(box)[1]
            while True:
                if not self.agreed(name, reasons):
                    self.note(i)
                    return None
                answer = ask_box(box, "force" if reasons else "off")
                if not answer or answer[0] != "busy":
                    break
                reasons = _reasons(answer[1:]) or ["it did not say why"]  # someone began to use it meanwhile
            if answer and answer[0] != "off":
                raise ValueError("it could not shut down")
            # no answer at all: it may be shutting down; the wait tells
        except (OSError, ValueError) as error:
            _notice("{} was not switched off.".format(name), _net_error(error))
            self.draw()
            self.note(i)
            return None
        done = self.wait(i, False, "switching off", DOWN_S)
        if type(done) is str:
            return self.left(i, done)
        _STATE["boxes"][i] = self.down(box) if done else True
        self.note(i)
        if done is False:
            _notice("{} still answers.".format(name), "It took the request: something on it may be holding the shutdown.")
            self.draw()
        return None

    def details(self):
        """The alerts, pods and apps behind the counts."""
        _screen_header("What is wrong")
        print("Asking ...")
        lines = []
        try:
            for name, found in counted(self.config):
                if found:
                    lines.append(_paint(_clean(name), BRED))
                    for text in found:
                        lines.extend(_wrap_text("- " + text))
                    lines.append("")
            if not lines:  # over since: the counts are asked again
                _STATE.pop("values", None)
                _STATE.pop("at", None)
        except MemoryError:
            lines = ["Out of memory."]
        except Exception as error:
            lines = _wrap_text("Not read: " + _clean(_net_error(error)))
        import reader

        reader.show_lines("What is wrong", lines or ["Nothing any more."])
        self.draw()

    def stop(self):
        # The key that stops a look: one that means something by now
        key = _poll_key()
        if key in ("p", "enter") and type(_STATE.get("github")) is tuple:
            return key
        return key if key in _STOPS and (key != "d" or self.trouble()) else None

    def look(self, again=True):
        """Ask for everything (again=False: what was not asked yet, or is in
        `old`), each part drawn as it comes. A key that means something here
        stops it: that key."""
        config = self.config
        old = self.old
        self.asked = _ticks_ms()
        if again:
            _STATE.clear()
            old.clear()
            self.draw()
        ups = _STATE.setdefault("boxes", {})
        _STATE.setdefault("notes", {})
        for i, box in enumerate(self.boxes):
            if ups.get(i) is not None and i not in old:
                continue
            ups[i] = self.up(box) or self.down(box)
            old.discard(i)
            self.note(i)
            key = self.stop()
            if key:
                return key
        for name, ask, wanted in (("values", metrics, "metrics"), ("github", github, "github")):
            if not config.get(wanted) or (name in _STATE and name not in old):
                continue
            gc.collect()
            trouble = self.trouble()
            try:
                _STATE[name] = ask(config)
            except MemoryError:
                _STATE[name] = "out of memory"
            except Exception as error:
                _STATE[name] = _clean(_net_error(error))
            old.discard(name)
            self.part(name)
            if self.trouble() != trouble:
                self.keys()
            key = self.stop()
            if key:
                return key
        _STATE["at"] = _ticks_ms()
        if _clock_synced():
            _STATE["time"] = note = "as of {:02d}:{:02d}".format(*_local_time()[3:5])
            if self.gfx is None:
                print(note)
            else:
                _update_header("Homelab", note=note)
        return None


def _pull_lines(state):
    count, pulls, failed, readable = state
    lines = []
    if failed:
        lines.extend([_paint(line, BRED) for line in _wrap_text("Failing: " + ", ".join(failed))])
        lines.append("")
    for repo, number, title, check in pulls:
        word, color = _STATES.get(check, ("failed", BRED))
        lines.append(_paint("{} #{}".format(repo, number), BCYAN) + "  " + _paint(word, color))
        lines.extend(_wrap_text(title))
        lines.append("")
    if not pulls:
        lines.append("No open pull request.")
    return lines


def _let_go():
    # A key held down comes again every 100 ms: it must not answer a question
    while _read_key(LET_GO_MS) is not None:
        pass


def show():
    """The homelab's screen."""
    config = load_json(CONFIG_FILE)
    if not isinstance(config, dict) or not (_boxes(config) or config.get("metrics") or config.get("github")):
        _screen_header("Homelab")
        print("")
        print("Nothing to look at yet.")
        print("Write " + CONFIG_FILE + " on the PicoCalc:")
        print("the README's Homelab section has one to copy.")
        _wait_key()
        return None
    if not _check_wifi():
        _wait_key()
        return None
    screen = _Screen(config, _drawn())
    key = None
    if _fresh():
        screen.draw()
    else:
        key = screen.look()
    while True:
        if key is None and _STATE.get("at") is None and _can_ask():
            if _ticks_diff(_ticks_ms(), screen.asked) >= FRESH_MS:
                screen.old.update(_PARTS)  # read before a list left open for long
            key = screen.look(False)  # what a key had stopped
        try:
            key = key or _read_key(LOOK_MS)
        except KeyboardInterrupt:
            key = "esc"
        if key in _QUIT:
            return None
        if key is None:
            # left open, or awake after hours: all of it again, once Wi-Fi is back
            if not _fresh() and _can_ask():
                screen.old.update(_PARTS)
                _STATE.pop("at", None)
            continue
        pressed, key = key, None
        if pressed == "r":
            key = screen.look()
        elif pressed in ("w", "o"):
            at = screen.which(pressed)
            if at is not None:
                key = screen.wake(at) if pressed == "w" else screen.switch_off(at)
        elif pressed == "d" and screen.trouble():
            screen.details()
        elif pressed in ("p", "enter") and type(_STATE.get("github")) is tuple:
            import reader

            reader.show_lines("Pull requests", _pull_lines(_STATE["github"]))
            screen.draw()


# ── standard ────────────────────────────────────


def ver():
    print("homelab:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Homelab --")
    print("show()  s()   Machines, cluster, GitHub")
    print("wake(mac)     Wake-on-LAN packet")
    print("box_up(host, port)")
    print("ask_box(box, 'status')  A box's listener")
    print("Config: homelab_config.json (README)")


def h():
    return help()


s = show
