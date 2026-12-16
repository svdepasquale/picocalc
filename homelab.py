"""Homelab: the machines (up or not, woken over the network), a cluster's
gauges and alerts from Prometheus or Grafana Cloud, GitHub's open pull
requests and failed checks. Everything is read only but the wake-up packet.
What to look at is in homelab_config.json (README, Homelab): each part is
left out when it is not there."""

import gc
import json

from pico_utils import check_wifi as _check_wifi, clean as _clean, clip as _clip, drawn as _drawn
from pico_utils import footer as _footer, http_module as _http_module, load_json
from pico_utils import net_error as _net_error, paint as _paint, poll_key as _poll_key
from pico_utils import read_key as _read_key, screen_header as _screen_header
from pico_utils import select_list as _select_list, wait_key as _wait_key
from pico_utils import ticks_diff as _ticks_diff, ticks_ms as _ticks_ms, wrap_text as _wrap_text
from pico_utils import BCYAN, BGREEN, BLUE, BRED, BWHITE, BYELLOW, GREY, WHITE


MODULE_VERSION = "2026-12-16.2"
CONFIG_FILE = "homelab_config.json"
GITHUB_URL = "https://api.github.com/graphql"
MAX_BODY = 24576
BOX_TIMEOUT_S = 2
FRESH_MS = 120000  # looked at again on opening when older
MAX_BOXES = 2
_QUIT = ("q", "Q", "esc", "eof", "left")
_STOPS = _QUIT + ("r", "w")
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
# while nothing fires.
COUNTS = (
    ("alerts", 'count({__name__=~"ALERTS|GRAFANA_ALERTS",alertstate="firing"}) or vector(0)'),
    (
        "pods down",
        'count(kube_pod_status_ready{condition="false"} * on(namespace,pod) group_left()'
        ' (kube_pod_status_phase{phase="Running"} == 1) == 1) or 0 * count(kube_pod_status_ready)',
    ),
    ("unhealthy", 'count(argocd_app_info{health_status!="Healthy"}) or 0 * count(argocd_app_info)'),
)
_GITHUB_QUERY = (
    'query{search(query:"is:pr is:open user:@me archived:false",type:ISSUE,first:20){issueCount nodes{'
    "... on PullRequest{title number repository{name} commits(last:1){nodes{commit{statusCheckRollup{state}}}}}}}"
    " viewer{repositories(first:25,ownerAffiliations:OWNER,isArchived:false,orderBy:{field:PUSHED_AT,direction:DESC})"
    "{nodes{name defaultBranchRef{target{... on Commit{statusCheckRollup{state}}}}}}}}"
)
_STATE = {}  # what was last read: boxes, values, github, and when (ticks)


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
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _ in range(3):
            sock.sendto(packet, (_broadcast(info[0], info[1]), 9))
    finally:
        sock.close()
    return True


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


def metrics(config):
    """The gauges' and counts' values in one request, None for one without:
    each query's answer is labelled with its place."""
    source = config["metrics"]
    gauges, counts = _queries(config)
    queries = [item[1] for item in gauges + counts]
    parts = ['label_replace(({}),"p","{}","","")'.format(query, i) for i, query in enumerate(queries)]
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if source.get("token"):
        import binascii

        pair = "{}:{}".format(source.get("user", ""), source["token"])
        headers["Authorization"] = "Basic " + binascii.b2a_base64(pair.encode()).decode().strip()
    data = _ask(source["url"].rstrip("/") + "/api/v1/query", headers, "query=" + _quote(" or ".join(parts)))
    values = [None] * len(queries)
    for row in data["data"]["result"]:
        try:
            value = float(row["value"][1])
            if value - value == 0:  # not NaN, not infinite
                values[int(row["metric"]["p"])] = value
        except (KeyError, ValueError, IndexError, TypeError):
            pass
    return values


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
    seen = any([pull[3] for pull in pulls])
    for node in data["viewer"]["repositories"]["nodes"]:
        branch = node.get("defaultBranchRef") if node else None
        state = _check(branch.get("target")) if branch else ""
        seen = seen or bool(state)
        if state in ("FAILURE", "ERROR"):
            failed.append(_clean(node["name"]))
    return data["search"]["issueCount"], pulls, failed, readable and seen


# ── screen ──────────────────────────────────────

_BOX_H = 30
_STATES = {"SUCCESS": ("ok", BGREEN), "PENDING": ("running", BYELLOW), "EXPECTED": ("running", BYELLOW), "": ("", GREY)}


def _boxes(config):
    boxes = config.get("boxes")
    return [box for box in boxes if isinstance(box, dict) and box.get("host")][:MAX_BOXES] if isinstance(boxes, list) else []


def _draw_box(gfx, y, box, up):
    import icons

    tint, words = (GREY, "asking ...") if up is None else (BGREEN, "up") if up else (GREY, "no answer")
    gfx.card(6, y, 308, _BOX_H - 4)
    gfx.icon(icons.SERVER, 12, y + 1, tint)
    gfx.title(_clip(_clean(box.get("name") or box["host"]), 18), 46, y + 5)
    gfx.right(words, 302, y + 7, tint)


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
        self.values_y = 30 + len(self.boxes) * _BOX_H
        self.github_y = self.values_y + (106 if config.get("metrics") else 0)

    def draw(self):
        _screen_header("Homelab")
        keys = (("r", "refresh"),)
        if any(box.get("mac") for box in self.boxes):
            keys += (("w", "wake"),)
        if self.config.get("github"):
            keys += (("p", "pull requests"),)
        _footer(keys + (("q", "back"),))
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

    def part(self, name, i=0):
        gfx = self.gfx
        if name == "box":
            ups = _STATE.get("boxes") or {}
            if gfx is None:
                print("{}: {}".format(_clean(self.boxes[i].get("name") or self.boxes[i]["host"]), {None: "...", True: "up", False: "no answer"}[ups.get(i)]))
            else:
                _draw_box(gfx, 30 + i * _BOX_H, self.boxes[i], ups.get(i))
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

    def look(self):
        """Ask for everything, each part drawn as it comes. A key that means
        something here stops it: that key."""
        config = self.config
        _STATE.clear()
        self.draw()
        _STATE["boxes"] = {}
        for i, box in enumerate(self.boxes):
            try:
                _STATE["boxes"][i] = box_up(str(box["host"]), int(box.get("port", 22)))
            except (TypeError, ValueError):
                _STATE["boxes"][i] = False
            self.part("box", i)
            key = _poll_key()
            if key in _STOPS:
                return key
        for name, ask, wanted in (("values", metrics, "metrics"), ("github", github, "github")):
            if not config.get(wanted):
                continue
            gc.collect()
            try:
                _STATE[name] = ask(config)
            except MemoryError:
                _STATE[name] = "out of memory"
            except Exception as error:
                _STATE[name] = _clean(_net_error(error))
            self.part(name)
            key = _poll_key()
            if key in _STOPS:
                return key
        _STATE["at"] = _ticks_ms()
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


def _wake(boxes):
    able = [box for box in boxes if box.get("mac")]
    if not able:
        return
    which = 0
    if len(able) > 1:
        which = _select_list("Wake", [_clean(box.get("name") or box["host"]) for box in able])
        if which is None:
            return
    box = able[which]
    _screen_header("Wake")
    print("")
    try:
        sent = wake(str(box["mac"]))
    except OSError as error:
        print("Not sent:", _net_error(error))
        sent = None
    if sent:
        print("Wake-up sent to {}.".format(_clean(box.get("name") or box["host"])))
        print("Give it a minute, then r.")
    elif sent is False:
        print("Its MAC address in the config is not one.")
    _wait_key()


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
    at = _STATE.get("at")
    key = None
    if at is None or not 0 <= _ticks_diff(_ticks_ms(), at) < FRESH_MS:
        key = screen.look()
    else:
        screen.draw()
    while True:
        try:
            key = key or _read_key()
        except KeyboardInterrupt:
            key = "esc"
        if key in _QUIT:
            return None
        pressed, key = key, None
        if pressed == "r":
            key = screen.look()
        elif pressed == "w":
            _wake(screen.boxes)
            screen.draw()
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
    print("Config: homelab_config.json (README)")


def h():
    return help()


s = show
