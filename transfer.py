"""Transfer: files between a computer and the SD card over Wi-Fi. serve()
runs a small web server while its screen is up: the PicoCalc shows an
address and a PIN, and a browser on the same network lists, downloads,
uploads and deletes files on the card (curl works too, see help()). SD card
only, never the flash; every request but the page itself needs the PIN. The
PIN travels in clear (plain HTTP), so it is not enough alone: a computer's
first request asks on the PicoCalc (y allows that address until the server
closes), and so does every upload of code (.py, .mpy: Apps and Files run
it). 10 wrong PINs lock an address out; q or Esc closes the server. USB
serial manages ~8 KB/s: a song took an hour that way."""

import gc
import os

import pico_utils as _pu
from pico_utils import DISPLAY_WIDTH
from pico_utils import check_wifi as _check_wifi, clean as _clean, clip as _clip
from pico_utils import drawn as _drawn, footer as _footer, format_bytes as _format_bytes
from pico_utils import preview_lines as _preview_lines
from pico_utils import paint as _paint, poll_key as _poll_key, sort_by as _sort_by
from pico_utils import screen_header as _screen_header, ticks_diff as _ticks_diff
from pico_utils import ticks_add as _ticks_add, ticks_ms as _ticks_ms, wait_key as _wait_key
from pico_utils import activity as _activity, read_key as _read_key, screen_on as _screen_on
from pico_utils import picture_lost as _picture_lost, unlocked as _unlocked
from pico_utils import BCYAN, BLACK, BRED, BWHITE, BYELLOW, GREY, WHITE

try:
    import ujson as json
except ImportError:
    import json


MODULE_VERSION = "2026-12-22.1"
PORT = 80
SD_ROOT = "/sd"
MAX_UPLOAD = 64 * 1024 * 1024
MAX_HEAD = 4096  # request line and headers
MAX_HEADERS = 30
MAX_NAME = 250  # FAT's longest name is 255: an upload writes name + ".part" first
MAX_LIST = 400  # files listed per folder
CHUNK = 8192  # SD writes of 8 KB: 270 KB/s up, 4 KB gave 185 (measured)
WAIT = 0.25  # seconds per socket wait: q/Esc and the deadlines are checked between
HEAD_MS = 10000  # a request head must arrive whole within this
IDLE_MS = 10000  # a transfer may stall this long
ACCEPT_WAIT = 0.25  # seconds per accept(): q/Esc is read in between
MAX_STRIKES = 10  # wrong PINs before an address is locked out
MAX_CLIENTS = 32  # addresses remembered: a new one past them is refused
ASK_MS = 60000  # a question on the PicoCalc waits this long for a key
# A key answers only after this long without one: those typed before the
# question, or a y held through two of them (it comes again every 100 ms
# after 300), answer nothing. q/Esc act at once.
ASK_QUIET_MS = 500
MAX_DRAIN = 65536  # a refused body read up to this, so the client sees why
DRAIN_MS = 3000  # and within this in all: a trickled one held the server for days
_ALLOWED = -1  # state["clients"]: allowed on the PicoCalc
_REFUSED = -2  # refused there, or MAX_STRIKES wrong PINs
SD_FAST = 8000000  # SPI clock while serving: 214 KB/s measured, 89 KB/s at the default
SD_DEFAULT = 1320000
LOG_LINES = 6
_QUIT = ("q", "Q", "esc", "eof")
_HEX = "0123456789abcdefABCDEF"
_REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found", 405: "Method Not Allowed", 411: "Length Required", 413: "Too Large", 500: "Server Error"}

PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>PicoCalc SD</title><style>body{font:15px system-ui,sans-serif;margin:1em auto;max-width:42em;padding:0 1em}
table{border-collapse:collapse;width:100%}td{padding:.3em;border-bottom:1px solid #ccc}td.n{text-align:right;white-space:nowrap}
progress{width:100%}#msg{white-space:pre-line}input,select,button{font:inherit}</style>
<h3>PicoCalc SD card</h3>
<p><input id=pin size=7 placeholder=PIN inputmode=numeric autocomplete=off> <select id=dir></select> <button id=go>Open</button></p>
<p><input type=file id=f multiple> <button id=up>Upload</button></p><progress id=p max=1 value=0></progress>
<p id=msg></p><table id=t></table>
<script>
var $=function(i){return document.getElementById(i)},bad=[];
function say(t){$('msg').textContent=t}
function why(x){var t=x.responseText;try{t=JSON.parse(t).error||t}catch(e){}return x.status?t||'error '+x.status:'network error'}
function done(n,x){var ok=x.status==200,t=n+': '+(ok?'done':why(x));if(!ok)bad.push(t);say(t)}
function end(t){say(bad.length?t+' - not done:\\n'+bad.join('\\n'):t)}
function api(m,u,b,cb,pr){var x=new XMLHttpRequest(),w;function t(){clearTimeout(w);w=setTimeout(function(){say('Waiting... if the PicoCalc asks, y there allows it')},1500)}
x.open(m,u);x.setRequestHeader('X-PIN',$('pin').value);x.upload.onprogress=function(e){t();if(pr)pr(e)};
x.onload=x.onerror=function(){clearTimeout(w);cb(x)};t();x.send(b)}
function q(n){return 'dir='+encodeURIComponent($('dir').value)+(n==null?'':'&name='+encodeURIComponent(n))}
function ls(){api('GET','/api/ls?'+q(),null,function(x){if(x.status!=200){end(why(x));return}
var d=JSON.parse(x.responseText),s=$('dir'),t=$('t');
if(!s.options.length){d.dirs.forEach(function(n){var o=document.createElement('option');o.value=n;o.textContent=n||'(card)';s.appendChild(o)});s.value=d.dir}
while(t.firstChild)t.removeChild(t.firstChild);
d.files.forEach(function(e){var r=t.insertRow(),a=document.createElement('a'),b=document.createElement('button'),c;
a.textContent=e[0];a.href='/api/get?'+q(e[0])+'&pin='+encodeURIComponent($('pin').value);a.download=e[0];r.insertCell().appendChild(a);
c=r.insertCell();c.className='n';c.textContent=(e[1]/1024).toFixed(1)+' KB';b.textContent='delete';
b.onclick=function(){if(!confirm('Delete '+e[0]+'?'))return;bad=[];api('DELETE','/api/rm?'+q(e[0]),null,function(x){done(e[0],x);ls()})};
r.insertCell().appendChild(b)});end(d.files.length+' files'+(d.more?' (the first ones)':''))})}
$('go').onclick=$('dir').onchange=function(){bad=[];ls()};
$('up').onclick=function(){var fs=$('f').files,i=0;bad=[];(function next(){if(i>=fs.length){ls();return}var f=fs[i++];
api('PUT','/api/put?'+q(f.name),f,function(x){done(f.name,x);$('p').value=0;next()},
function(e){$('p').value=e.total?e.loaded/e.total:0})})()};
</script>
"""


# ── names and requests ──────────────────────────


def new_pin():
    """Six digits from the hardware random source."""
    return "{:06d}".format(int.from_bytes(os.urandom(4), "big") % 1000000)


def same_pin(given, pin):
    """Compared whole: no early exit at the first wrong digit."""
    given = str(given or "")
    diff = len(given) ^ len(pin)
    for i in range(len(pin)):
        diff |= (ord(given[i]) if i < len(given) else 0x100) ^ ord(pin[i])
    return diff == 0


def unquote(text):
    """Percent-decoding of a query value ("+" is a space); UnicodeError when
    the bytes are not UTF-8."""
    if "%" not in text and "+" not in text:
        return text
    parts = text.replace("+", " ").split("%")
    out = bytearray(parts[0].encode())
    for part in parts[1:]:
        if len(part) >= 2 and part[0] in _HEX and part[1] in _HEX:
            out.append(int(part[:2], 16))
            out.extend(part[2:].encode())
        else:
            out.extend(b"%" + part.encode())
    return str(out, "utf-8")


def parse_query(query):
    out = {}
    for pair in query.split("&"):
        if pair:
            key, _, value = _partition(pair, "=")
            try:
                out[unquote(key)] = unquote(value)
            except UnicodeError:
                out[key] = None  # not UTF-8: no valid name
    return out


def _partition(text, sep):
    at = text.find(sep)
    if at < 0:
        return text, "", ""
    return text[:at], sep, text[at + len(sep) :]


def valid_name(name):
    """A plain file or folder name: no path, no hidden files, no control
    characters, 1 to MAX_NAME characters."""
    if not isinstance(name, str) or not 0 < len(name) <= MAX_NAME:
        return False
    if name in (".", "..") or name[0] == "." or "/" in name or "\\" in name:
        return False
    for ch in name:
        if ch < " " or ch == "\x7f":
            return False
    return True


def _is_dir(path):
    try:
        return (os.stat(path)[0] & 0x4000) != 0
    except OSError:
        return False


def _is_file(path):
    try:
        return (os.stat(path)[0] & 0x4000) == 0
    except OSError:
        return False


def folder_path(root, name):
    """The card folder a request means: "" is the card itself, else a folder
    directly in it. None for anything else."""
    if name == "":
        return root
    if not valid_name(name):
        return None
    path = root.rstrip("/") + "/" + name
    return path if _is_dir(path) else None


def read_head(conn):
    """(method, path, query, headers) of a request, headers lowercase; None
    when it is not one (too long, too many headers, garbage, closed)."""
    line = conn.readline(MAX_HEAD)
    used = len(line)
    if not line.endswith(b"\n"):
        return None
    parts = line.split()
    if len(parts) != 3 or not parts[2].startswith(b"HTTP/"):
        return None
    try:
        method = str(parts[0], "ascii")
        target = str(parts[1], "ascii")
    except UnicodeError:
        return None
    headers = {}
    while True:
        line = conn.readline(MAX_HEAD - used + 1)
        used += len(line)
        if used > MAX_HEAD or len(headers) > MAX_HEADERS or not line.endswith(b"\n"):
            return None
        line = line.strip()
        if not line:
            break
        colon = line.find(b":")
        if colon <= 0:
            return None
        try:
            key = str(line[:colon], "ascii").strip().lower()
        except UnicodeError:
            return None
        try:
            headers[key] = str(line[colon + 1 :], "utf-8").strip()
        except UnicodeError:
            headers[key] = ""  # a value this server never reads
    path, _, query = _partition(target, "?")
    return method, path, query, headers


# ── the client connection ───────────────────────


def _timed_out(error):
    # a socket wait that ran out: lwIP's ETIMEDOUT/EAGAIN, CPython's message
    code = error.args[0] if error.args else None
    return code in (110, 11) or code == "timed out"


class _Client:
    # The accepted socket, read and written in short waits: q/Esc acts (and
    # closes the server) while a client is connected, a request head must
    # arrive within HEAD_MS (a refused body within DRAIN_MS) and no transfer
    # may stall IDLE_MS. A client that trickled bytes kept the server, and
    # the keys, for hours.
    # Non-blocking, with poll() for the waits: readinto() then fills the
    # caller's buffer with what has come, no allocation per TCP segment (recv()
    # halved the upload speed, 292 -> 142 KB/s measured).
    def __init__(self, sock, state):
        self.sock = sock
        self.state = state
        self.pending = b""
        self.by = _ticks_add(_ticks_ms(), HEAD_MS)  # reads done by then (None: no limit)
        sock.setblocking(False)
        try:
            import select

            self.poller = select.poll()
            self.poller.register(sock, select.POLLIN)
            self.events = (select.POLLIN, select.POLLOUT)
        except Exception:  # the tests' fake sockets
            self.poller = None

    def _ready(self, writing):
        # up to WAIT seconds for the socket to have data (or room)
        if self.poller is not None:
            self.poller.modify(self.sock, self.events[1 if writing else 0])
            self.poller.poll(int(WAIT * 1000))

    def _late(self):
        if self.by is not None and _ticks_diff(_ticks_ms(), self.by) > 0:
            raise OSError("request too slow")

    def _wait(self, since):
        if self.state["abort"]():
            self.state["stop"] = ""
            raise OSError("stopped")
        self._late()
        if _ticks_diff(_ticks_ms(), since) > IDLE_MS:
            raise OSError("client too slow")

    def _read(self, view):
        # what has come, into view; 0 when the client closed. The deadline
        # at every read: bytes that always keep coming never reach _wait.
        self._late()
        since = _ticks_ms()
        while True:
            try:
                n = self.sock.readinto(view)
            except OSError as error:
                if not _timed_out(error):
                    raise
                n = None
            if n is not None:
                return n
            self._ready(False)
            self._wait(since)

    def head_done(self):
        self.by = None

    def read_by(self, ms):
        # what is read from now on comes within ms in all (each read alone
        # may wait IDLE_MS)
        self.by = _ticks_add(_ticks_ms(), ms)

    def readline(self, limit):
        while True:
            nl = self.pending.find(b"\n")
            if nl >= 0 or len(self.pending) >= limit:
                end = min(nl + 1 if nl >= 0 else limit, limit)
                line, self.pending = self.pending[:end], self.pending[end:]
                return line
            buf = bytearray(512)
            n = self._read(memoryview(buf))
            if not n:
                line, self.pending = self.pending, b""
                return line
            self.pending += bytes(buf[:n])

    def readinto(self, view):
        # what has come, up to len(view): b"" (0) when the client closed
        if self.pending:
            n = min(len(view), len(self.pending))
            view[:n] = self.pending[:n]
            self.pending = self.pending[n:]
            return n
        return self._read(view)

    def write(self, data):
        view = memoryview(data)
        since = _ticks_ms()
        while len(view):
            try:
                n = self.sock.write(view)
            except OSError as error:
                if not _timed_out(error):
                    raise
                n = None
            if n:
                view = view[n:]
                since = _ticks_ms()
            else:
                self._ready(True)
                self._wait(since)
        return len(data)


# ── responses ───────────────────────────────────


def _send(conn, status, body=b"", kind="application/json", extra=""):
    if isinstance(body, str):
        body = body.encode()
    head = "HTTP/1.0 {} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n{}\r\n".format(
        status, _REASONS.get(status, "Error"), kind, len(body), extra
    )
    conn.write(head.encode())
    if body:
        conn.write(body)
    return status


def _error(conn, status, text):
    return _send(conn, status, json.dumps({"error": text}))


def _entries(folder):
    """(name, is_dir, size) for every entry of a card folder, in the order the
    card gives them. ilistdir reports the type and the size with the name, so
    the folder is read once; os.stat() searches a FAT directory again from its
    first entry, which makes a listing cost one scan per file (tens of seconds
    for a few hundred files at the card's 8 MHz). A port whose ilistdir has no
    size field falls back to stat()."""
    if hasattr(os, "ilistdir"):
        for item in os.ilistdir(folder):
            is_dir = (item[1] & 0x4000) != 0
            if is_dir or len(item) > 3:
                yield item[0], is_dir, item[3] if len(item) > 3 else 0
            else:
                yield item[0], False, os.stat(folder.rstrip("/") + "/" + item[0])[6]
        return
    for name in os.listdir(folder):
        st = os.stat(folder.rstrip("/") + "/" + name)
        yield name, (st[0] & 0xF000) == 0x4000, st[6]


def _listing(root, folder, name):
    dirs = [""]
    try:
        dirs.extend(_sort_by([item[0] for item in _entries(root) if item[1] and valid_name(item[0])]))
    except OSError:
        pass
    entries = []
    try:
        for item in _entries(folder):
            if not item[1] and not item[0].startswith("."):
                entries.append((item[0], item[2]))
    except OSError:
        pass
    files = _sort_by(entries, lambda entry: entry[0])
    more = len(files) > MAX_LIST
    if more:
        files = files[:MAX_LIST]
    return json.dumps({"dir": name, "dirs": dirs, "files": [[f[0], f[1]] for f in files], "more": more})


# ── the server's work ───────────────────────────


def handle(conn, state):
    """Answer one request on conn (socket-like: readline(n), readinto(buf),
    write(data)). state: pin, root, clients (address -> wrong PINs so far,
    or _ALLOWED / _REFUSED), peer (this client's address), confirm (asks on
    the PicoCalc: True for y, False for another key, None for none), log
    (list), buf, stop, abort (a function: True stops a transfer). Returns the
    status sent."""
    req = read_head(conn)
    if req is None:
        return _error(conn, 400, "bad request")
    if hasattr(conn, "head_done"):
        conn.head_done()
    method, path, query, headers = req
    if path == "/" and method == "GET":
        return _send(
            conn,
            200,
            PAGE,
            "text/html; charset=utf-8",
            # frame-ancestors: no other page frames this one (a PIN typed
            # into a framed copy); default-src does not cover it
            "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\nReferrer-Policy: no-referrer\r\n",
        )
    if not path.startswith("/api/"):
        return _error(conn, 404, "not found")
    args = parse_query(query)
    peer = state["peer"]
    clients = state["clients"]
    seen = clients.get(peer)
    if seen == _REFUSED:
        return _refuse(conn, state, headers, 403, "refused")
    if seen is None and len(clients) >= MAX_CLIENTS:
        return _refuse(conn, state, headers, 403, "too many computers")
    pin = headers.get("x-pin")
    if pin is None and method == "GET" and path == "/api/get":
        pin = args.get("pin")  # plain download links
    if not same_pin(pin, state["pin"]):
        if seen != _ALLOWED:  # a typo on an allowed computer is no strike
            seen = (seen or 0) + 1
            clients[peer] = seen if seen < MAX_STRIKES else _REFUSED
            if seen >= MAX_STRIKES:
                _log(state, "{} wrong PINs: {} locked out".format(MAX_STRIKES, peer))
        return _refuse(conn, state, headers, 401, "wrong PIN")
    if seen != _ALLOWED:
        # the PIN went in clear: whoever saw it still needs a y here
        answer = state["confirm"]("Allow " + peer + "?")
        if not answer:
            if answer is not None:
                clients[peer] = _REFUSED
            _log(state, ("refused " if answer is not None else "no answer: ") + peer)
            return _refuse(conn, state, headers, 403, "not allowed on the PicoCalc")
        clients[peer] = _ALLOWED
        _log(state, "allowed " + peer)
    folder = folder_path(state["root"], args.get("dir", ""))
    if folder is None:
        return _error(conn, 404, "no such folder")
    name = args.get("name")
    if isinstance(name, str):
        # what FAT saves: "x.py" and 40 spaces is x.py, and so it is asked
        name = name.rstrip(". ")
    if path == "/api/ls" and method == "GET":
        try:
            listing = _listing(state["root"], folder, args.get("dir", ""))
        except MemoryError:  # thousands of names: it escaped serve() and closed it
            gc.collect()
            return _error(conn, 500, "too many files to list")
        return _send(conn, 200, listing)
    if not valid_name(name):
        return _error(conn, 400, "bad name")
    target = folder.rstrip("/") + "/" + name
    if path == "/api/get" and method == "GET":
        return _download(conn, state, target, name)
    if path == "/api/put" and method == "PUT":
        if is_code(name):
            # code the toolkit can run: asked each time, the name's end shown
            where = (args.get("dir", "") + "/" + name).lstrip("/")
            shown = where if len(where) <= 30 else ".." + where[-28:]
            answer = state["confirm"]("Save code " + shown + "?")
            if not answer:
                _log(state, "not saved: " + shown)
                return _refuse(conn, state, headers, 403, "not saved: refused on the PicoCalc")
        return _upload(conn, state, headers, target, name)
    if path == "/api/rm" and method == "DELETE":
        if not _is_file(target):
            return _error(conn, 404, "no such file")
        try:
            os.remove(target)
        except OSError as error:
            return _error(conn, 500, str(error))
        _log(state, "deleted " + name)
        return _send(conn, 200, json.dumps({"deleted": name}))
    return _error(conn, 405, "not allowed")


def is_code(name):
    """True for a name the toolkit can run: .py and .mpy (Apps, Files' r, an
    app's own imports), whatever the case. FAT drops trailing dots and
    spaces, so "x.py." is saved as x.py."""
    low = name.rstrip(". ").lower()
    return low.endswith(".py") or low.endswith(".mpy")


def _refuse(conn, state, headers, status, text):
    # An error answer after reading the body (up to MAX_DRAIN, within
    # DRAIN_MS in all): with it left unread the connection is reset, and the
    # browser shows only that.
    try:
        left = int(headers.get("content-length", "0"))
    except ValueError:
        left = 0
    if 0 < left <= MAX_DRAIN:
        if hasattr(conn, "read_by"):
            conn.read_by(DRAIN_MS)
        view = memoryview(state["buf"])
        try:
            while left > 0:
                n = conn.readinto(view[: min(len(view), left)])
                if not n:
                    break
                left -= n
        except OSError:  # too slow, or gone: answered all the same
            pass
        if hasattr(conn, "head_done"):
            conn.head_done()
    return _error(conn, status, text)


def _download(conn, state, target, name):
    if not _is_file(target):
        return _error(conn, 404, "no such file")
    size = os.stat(target)[6]
    started = _ticks_ms()
    quoted = name.replace("\\", "_").replace('"', "_")
    conn.write(
        "HTTP/1.0 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: {}\r\nContent-Disposition: attachment; filename=\"{}\"\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n".format(
            size, quoted
        ).encode()
    )
    buf = state["buf"]
    view = memoryview(buf)
    sent = 0
    with open(target, "rb") as f:
        while True:
            n = f.readinto(buf)
            if not n:
                break
            conn.write(view[:n])
            sent += n
            if state["abort"]():
                state["stop"] = ""  # q closes the server, not just this file
                break
    _log(state, "sent {} {}".format(name, _rate(sent, started)))
    return 200


def _upload(conn, state, headers, target, name):
    if "transfer-encoding" in headers:
        return _error(conn, 411, "send a Content-Length, not chunks")
    try:
        length = int(headers.get("content-length", ""))
    except ValueError:
        return _error(conn, 411, "Content-Length needed")
    if length < 0 or length > MAX_UPLOAD:
        return _error(conn, 413, "too large: {} at most".format(_format_bytes(MAX_UPLOAD)))
    part = target + ".part"
    buf = state["buf"]
    view = memoryview(buf)
    left = length
    started = _ticks_ms()
    done = False
    try:
        with open(part, "wb") as f:
            while left > 0:
                # the buffer filled before each SD write: 8 KB writes (CHUNK),
                # not one per TCP segment
                want = min(len(buf), left)
                n = 0
                while n < want:
                    got = conn.readinto(view[n:want])
                    if not got:
                        break
                    n += got
                if not n:
                    raise OSError("connection closed")
                f.write(view[:n])
                left -= n
                if state["abort"]():
                    state["stop"] = ""  # q closes the server, not just this file
                    raise OSError("stopped")
        try:
            os.remove(target)  # a FAT rename never replaces a file
        except OSError:
            pass
        os.rename(part, target)
        done = True
    except OSError as error:
        _log(state, "failed {}: {}".format(name, error))
        try:
            return _error(conn, 500, "upload failed: {}".format(error))
        except OSError:
            return 500
    finally:
        if not done:
            try:
                os.remove(part)
            except OSError:
                pass
    _log(state, "got {} {}".format(name, _rate(length, started)))
    return _send(conn, 200, json.dumps({"saved": name, "bytes": length}))


def _rate(size, started):
    ms = max(1, _ticks_diff(_ticks_ms(), started))
    return "{} {} KB/s".format(_format_bytes(size), size * 1000 // ms // 1024)


def _log(state, line):
    state["log"].append(_clean(line))
    del state["log"][:-LOG_LINES]
    state["dirty"] = True


# ── screen and loop ─────────────────────────────


def _draw(url, pin, state):
    _screen_header("Transfer")
    gfx = _drawn()
    if gfx is not None:
        gfx.card(6, 30, 308, 66)
        gfx.text("On a computer on the same Wi-Fi, open", 16, 36, GREY)
        gfx.title(url, 16, 53, BCYAN)
        gfx.text("SD card only. New computers and code ask here.", 16, 77, GREY)
        gfx.card(6, 102, 308, 92)
        gfx.text("PIN", 16, 108, GREY)
        gfx.digits(pin, (gfx.WIDTH - len(pin) * 32) // 2, 118, BYELLOW, True, _pu.BLUE)
        gfx.text("Activity", 16, 202, GREY)
        _footer((("q", "stop"),))
        _draw_log(state)
        return
    print(" On a computer on the same Wi-Fi, open:")
    print("   " + _paint(url, BCYAN))
    print(" PIN   " + _paint("  ".join(pin), BYELLOW))
    print("")
    print(_paint(" SD card only. curl: help() in the REPL.", GREY))
    print(_paint(" A new computer, or code, asks here: y allows.", GREY))
    _footer((("q", "stop"),))
    _draw_log(state)


def _draw_log(state):
    gfx = _drawn()
    if gfx is not None:
        gfx.fill_rect(0, 216, gfx.WIDTH, LOG_LINES * 13, BLACK)
        for i, line in enumerate(state["log"]):
            gfx.text(line[:48], 16, 216 + i * 13, WHITE)
        state["dirty"] = False
        return
    print("\x1b[12;1H", end="")
    for i in range(LOG_LINES):
        line = state["log"][i] if i < len(state["log"]) else ""
        print("\x1b[K " + _clip(line, DISPLAY_WIDTH - 2))
    state["dirty"] = False


def _sd(speed):
    try:
        import picocalc

        picocalc.sd.sd.init_spi(speed)
    except Exception:
        pass


def _quit_pressed():
    return _poll_key() in _QUIT


def _draw_question(state, question):
    gfx = _drawn()
    if gfx is not None:
        lines = [(line, BWHITE) for line in _preview_lines(question, 44, 3)]
        gfx.box(lines, (("y", "yes"), ("n", "no")), BYELLOW)
    else:
        _log(state, question + " y/n")
        _draw_log(state)


def _answer(state, question):
    # The PicoCalc's answer: True for y, False for another key (q/Esc also
    # close the server), None when none came within ASK_MS. A key counts
    # only after ASK_QUIET_MS without one (see there).
    _screen_on()
    _activity()
    if not _unlocked():
        return None  # nobody there with the PIN
    _picture_lost()
    _draw_question(state, question)
    start = last = _ticks_ms()
    while True:
        left = ASK_MS - _ticks_diff(_ticks_ms(), start)
        key = _read_key(left) if left > 0 else None
        if key is None:
            return None
        if key in _QUIT:
            state["stop"] = ""
            return False
        now = _ticks_ms()
        if _picture_lost():  # the lock came over it: not an answer to it
            _draw_question(state, question)
        elif _ticks_diff(now, last) >= ASK_QUIET_MS:
            return key in ("y", "Y")
        last = now  # typed before the question, or still held


def serve(port=PORT, root=SD_ROOT):
    """The server, until q/Esc."""
    import socket

    if not _check_wifi():
        _wait_key()
        return None
    if not _is_dir(root):
        _screen_header("Transfer")
        print("No SD card.")
        _wait_key()
        return None
    import network

    ip = network.WLAN(network.STA_IF).ifconfig()[0]
    url = "http://{}/".format(ip) if port == 80 else "http://{}:{}/".format(ip, port)
    gc.collect()
    state = {"pin": new_pin(), "root": root, "clients": {}, "peer": "", "log": [], "buf": bytearray(CHUNK), "stop": None, "dirty": False}
    polled = [_ticks_ms()]

    def abort():
        # during a transfer: q/Esc, at most every 250 ms (an I2C read each)
        now = _ticks_ms()
        if _ticks_diff(now, polled[0]) < 250:
            return False
        polled[0] = now
        return _quit_pressed()

    state["abort"] = abort

    def confirm(question):
        answer = _answer(state, question)
        if _drawn() is not None:
            _draw(url, state["pin"], state)  # the box was over it
        return answer

    state["confirm"] = confirm
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _sd(SD_FAST)
    try:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(socket.getaddrinfo("0.0.0.0", port)[0][-1])
        server.listen(1)
        server.settimeout(ACCEPT_WAIT)
        _draw(url, state["pin"], state)
        while state["stop"] is None:
            if _quit_pressed():
                break
            try:
                conn, addr = server.accept()
            except OSError:  # the accept wait ran out
                continue
            state["peer"] = str(addr[0]) if isinstance(addr, tuple) else str(addr)
            try:
                handle(_Client(conn, state), state)
            except (OSError, MemoryError) as error:  # one request lost, not the server
                _log(state, "dropped: {}".format(str(error) or "out of memory"))
            finally:
                conn.close()
                gc.collect()
            if state["dirty"]:
                _draw_log(state)
    finally:
        server.close()
        _sd(SD_DEFAULT)
        state["buf"] = None
    if state["stop"]:
        print(_paint(state["stop"], BRED))
        _wait_key()
    return True


# ── standard ────────────────────────────────────


def ver():
    print("transfer:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Transfer (SD card over Wi-Fi) --")
    print("serve()  s()   Server until q; shows address, PIN")
    print("In a browser: the address shown, then the PIN.")
    print("A new computer, or code (.py .mpy), asks")
    print("on the PicoCalc: y allows it.")
    print("curl -T song.wav -H 'X-PIN: 123456' \\")
    print(" 'http://IP/api/put?dir=music&name=song.wav'")
    print("Also /api/ls?dir=D  /api/get  /api/rm (DELETE)")


def h():
    return help()


s = serve
