# transfer: the Wi-Fi file server's request handling, on a fake client
# socket and a scratch folder standing in for the SD card.
try:
    from harness import *
except ImportError:
    pass  # on the device tools/test_device.sh puts harness.py in front

import transfer

ROOT = HERE + "/_tmp_sd"


class FakeClient:
    # a client socket: what it sends, then what the server writes back
    def __init__(self, data, stall=False):
        self.data = data
        self.pos = 0
        self.out = b""
        self.stall = stall

    def readline(self, limit=-1):
        end = self.data.find(b"\n", self.pos)
        end = len(self.data) if end < 0 else end + 1
        if limit >= 0:
            end = min(end, self.pos + limit)
        line = self.data[self.pos : end]
        self.pos = end
        return line

    def readinto(self, buf):
        if self.pos >= len(self.data) and self.stall:
            raise OSError(110)  # the socket timeout
        piece = self.data[self.pos : self.pos + min(len(buf), 1000)]
        buf[: len(piece)] = piece
        self.pos += len(piece)
        return len(piece)

    def write(self, data):
        self.out += bytes(data)
        return len(data)


def fresh_card():
    rm_tree(ROOT)
    os.mkdir(ROOT)
    os.mkdir(ROOT + "/music")
    write_file(ROOT + "/music/a.txt", "hello")
    write_file(ROOT + "/top.txt", "x")


def new_state(pin="123456"):
    # a computer that the PicoCalc allows when asked
    return {"pin": pin, "root": ROOT, "clients": {}, "peer": "10.0.0.2", "confirm": lambda question: True,
            "log": [], "buf": bytearray(256), "stop": None, "dirty": False, "abort": lambda: False}


def ask(state, text, body=b"", stall=False):
    client = FakeClient(text.encode() + body, stall)
    status = transfer.handle(client, state)
    head, _, rest = client.out.partition(b"\r\n\r\n")
    return status, rest


def test_names_and_decoding():
    for name in ("song.wav", "Caff\xe8 1.txt", "a" * 65, "b" * transfer.MAX_NAME):
        check("ok " + name[:10], transfer.valid_name(name), True)
    for name in ("", ".", "..", ".hidden", "a/b", "a\\b", "x\x1b[2J", "a" * (transfer.MAX_NAME + 1), None):
        check("bad " + repr(name)[:12], transfer.valid_name(name), False)
    check("percent", transfer.unquote("a%20b+c%C3%A8"), "a b c\xe8")
    check("broken percent kept", transfer.unquote("100%x%4"), "100%x%4")
    check("query", transfer.parse_query("dir=music&name=..%2Fx&pin=1"), {"dir": "music", "name": "../x", "pin": "1"})
    check("pin compare", (transfer.same_pin("123456", "123456"), transfer.same_pin("12345", "123456"), transfer.same_pin("1234567", "123456"), transfer.same_pin(None, "123456")), (True, False, False, False))
    pin = transfer.new_pin()
    check("pin shape", (len(pin), pin.isdigit()), (6, True))


def test_head_limits():
    check("garbage", transfer.read_head(FakeClient(b"hello\r\n\r\n")), None)
    check("no newline", transfer.read_head(FakeClient(b"GET / HTTP/1.1")), None)
    big = b"GET / HTTP/1.1\r\nX: " + b"a" * 5000 + b"\r\n\r\n"
    check("head too long", transfer.read_head(FakeClient(big)), None)
    many = b"GET / HTTP/1.1\r\n" + b"".join(b"H" + str(i).encode() + b": v\r\n" for i in range(40)) + b"\r\n"
    check("too many headers", transfer.read_head(FakeClient(many)), None)
    got = transfer.read_head(FakeClient(b"PUT /api/put?dir=music HTTP/1.1\r\nX-PIN: 1\r\nContent-Length: 5\r\n\r\n"))
    check("parsed", got, ("PUT", "/api/put", "dir=music", {"x-pin": "1", "content-length": "5"}))


# The page's script over a made-up document and server, for node: a name with
# "full" is refused, one with "net" gets no answer, nothing does when `down`.
# Prints the last message and the requests of each step.
_NODE = r"""
const el={},out=[];let down=false,sent=[],last='';const card=['old.wav'];
function mk(){const e={options:[],rows:[],firstChild:null,appendChild(o){e.options.push(o);e.child=o},
 insertRow(){const r=[];e.rows.push(r);return{insertCell(){const c=mk();r.push(c);return c}}}};return e}
const doc={createElement:mk,getElementById(i){if(!el[i]){el[i]=mk();
 if(i=='msg')Object.defineProperty(el[i],'textContent',{set(t){last=t}})}return el[i]}};
class Xhr{constructor(){this.upload={};this.status=0;this.responseText=''}setRequestHeader(){}
 open(m,u){this.m=m;this.n=decodeURIComponent((u.match(/name=([^&]*)/)||[,''])[1])}
 answer(s,o){this.status=s;this.responseText=JSON.stringify(o);this.onload()}
 send(){sent.push(this.m+' '+this.n);if(down||/net/.test(this.n))return this.onerror();
 if(/full/.test(this.n))return this.answer(500,{error:'no room'});
 if(this.m=='GET')return this.answer(200,{dirs:[''],dir:'',files:card.map(n=>[n,1])});
 if(this.m=='PUT')card.push(this.n);this.answer(200,{})}}
const $=new Function('document','XMLHttpRequest','confirm','setTimeout','clearTimeout',PAGE+';return $')(doc,Xhr,()=>true,()=>0,()=>0);
function step(f){sent=[];f();out.push([last,sent])}
function up(names){$('f').files=names.map(n=>({name:n}));$('up').onclick()}
function del(name){el.t.rows=[];$('go').onclick();sent=[];el.t.rows.filter(r=>r[0].child.textContent==name)[0][2].child.onclick()}
step(()=>up(['a.wav','full.wav','net.wav','c.wav']));
step(()=>$('go').onclick());
step(()=>del('a.wav'));
card.push('full.mp3');step(()=>del('full.mp3'));
step(()=>$('dir').onchange());
down=true;step(()=>up(['d.wav']));
console.log(JSON.stringify(out));
"""


def test_page_says_what_failed():
    # what was not saved or deleted stays under the count of the files
    try:
        from shutil import which
        from subprocess import run as run_node

        node = which("node")
    except ImportError:  # MicroPython
        node = None
    if not node:
        return
    script = transfer.PAGE.split("<script>")[1].split("</script>")[0]
    done = run_node([node, "-e", "const PAGE=" + transfer.json.dumps(script) + ";" + _NODE], capture_output=True)
    if done.returncode:
        check("the script runs", done.stderr.decode(), "")
        return
    want = (
        ["3 files - not done:\nfull.wav: no room\nnet.wav: network error", ["PUT a.wav", "PUT full.wav", "PUT net.wav", "PUT c.wav", "GET "]],
        ["3 files", ["GET "]],
        ["3 files", ["DELETE a.wav", "GET "]],
        ["4 files - not done:\nfull.mp3: no room", ["DELETE full.mp3", "GET "]],
        ["4 files", ["GET "]],
        ["network error - not done:\nd.wav: network error", ["PUT d.wav", "GET "]],
    )
    for got, expected in zip(transfer.json.loads(done.stdout.decode()), want):
        check("the page after " + expected[1][0], got, expected)


def test_page_pin_and_lockout():
    fresh_card()
    state = new_state()
    try:
        status, body = ask(state, "GET / HTTP/1.1\r\n\r\n")
        check("page without a PIN", (status, b"PicoCalc SD" in body), (200, True))
        check("favicon is no strike", ask(state, "GET /favicon.ico HTTP/1.1\r\n\r\n")[0], 404)
        replies = []
        for _ in range(transfer.MAX_STRIKES - 1):
            replies.append(ask(state, "GET /api/ls?dir= HTTP/1.1\r\nX-PIN: 000000\r\n\r\n"))
        check("strikes counted", state["clients"]["10.0.0.2"], transfer.MAX_STRIKES - 1)
        replies.append(ask(state, "GET /api/ls HTTP/1.1\r\n\r\n"))
        check("wrong PIN", replies[-1][0], 401)
        right = "GET /api/ls?dir= HTTP/1.1\r\nX-PIN: 123456\r\n\r\n"
        check("that address locked out", ask(state, right)[0], 403)
        check("the server stays open", state["stop"], None)
        check("no PIN in the page", b"123456" in body, False)
        asked = []
        answers = [None, True]
        state["confirm"] = lambda question: asked.append(question) or answers.pop(0)
        state["peer"] = "10.0.0.3"
        check("no answer on the PicoCalc", ask(state, right)[0], 403)
        check("asked again, allowed", ask(state, right)[0], 200)
        check("then not asked", (ask(state, right)[0], asked), (200, ["Allow 10.0.0.3?", "Allow 10.0.0.3?"]))
        bad = right.replace("123456", "000000")
        check("a typo there is no strike", (ask(state, bad)[0], state["clients"]["10.0.0.3"]), (401, transfer._ALLOWED))
        state["peer"] = "10.0.0.4"
        state["confirm"] = lambda question: asked.append(question) or False
        check("refused on the PicoCalc", ask(state, right)[0], 403)
        check("refused for good, not asked again", (ask(state, right)[0], len(asked)), (403, 3))
        for n in range(transfer.MAX_CLIENTS):
            state["clients"]["10.1.0.{}".format(n)] = 1
        state["peer"] = "10.0.0.5"
        check("too many addresses", ask(state, right), (403, b'{"error": "too many computers"}'))
        state["peer"] = "10.0.0.3"
        check("an allowed one goes on", ask(state, right)[0], 200)
        check("logged", state["log"], ["10 wrong PINs: 10.0.0.2 locked out", "no answer: 10.0.0.3", "allowed 10.0.0.3", "refused 10.0.0.4"])
        check("no PIN in the refusals", [r for r in replies if r[0] != 401 or b"123456" in r[1]], [])
        client = FakeClient(b"GET / HTTP/1.1\r\n\r\n")
        transfer.handle(client, new_state())
        check("never framed", b"frame-ancestors 'none'" in client.out, True)
        real = transfer._listing

        def huge(root, folder, name):
            raise MemoryError("memory allocation failed")

        transfer._listing = huge
        try:
            got = ask(new_state(), "GET /api/ls?dir= HTTP/1.1\r\nX-PIN: 123456\r\n\r\n")
        finally:
            transfer._listing = real
        check("a folder too big is an answer", (got[0], b"too many files" in got[1]), (500, True))
    finally:
        rm_tree(ROOT)


def test_list_get_delete():
    fresh_card()
    state = new_state()
    pin = "X-PIN: 123456\r\n"
    try:
        status, body = ask(state, "GET /api/ls?dir= HTTP/1.1\r\n" + pin + "\r\n")
        import json as _json

        data = _json.loads(body)
        check("card root", (status, data["dirs"], data["files"]), (200, ["", "music"], [["top.txt", 1]]))
        status, body = ask(state, "GET /api/get?dir=music&name=a.txt&pin=123456 HTTP/1.1\r\n\r\n")
        check("download by link", (status, body), (200, b"hello"))
        for bad in ("..", "..%2Fmusic", "%2Fetc", ".x"):
            check("folder " + bad, ask(state, "GET /api/ls?dir={} HTTP/1.1\r\n{}\r\n".format(bad, pin))[0], 404)
        check("traversal name", ask(state, "GET /api/get?dir=music&name=..%2Ftop.txt HTTP/1.1\r\n" + pin + "\r\n")[0], 400)
        check("no such file", ask(state, "GET /api/get?dir=music&name=zz HTTP/1.1\r\n" + pin + "\r\n")[0], 404)
        check("a folder is no file", ask(state, "DELETE /api/rm?dir=&name=music HTTP/1.1\r\n" + pin + "\r\n")[0], 404)
        check("delete", ask(state, "DELETE /api/rm?dir=music&name=a.txt HTTP/1.1\r\n" + pin + "\r\n")[0], 200)
        check("gone", os.listdir(ROOT + "/music"), [])
        check("query PIN only for downloads", ask(state, "DELETE /api/rm?dir=&name=top.txt&pin=123456 HTTP/1.1\r\n\r\n")[0], 401)
    finally:
        rm_tree(ROOT)


class FakeCard:
    # a fake os for a folder listing: the ilistdir tuples carry the type and
    # the size with the name, and stat() counts the calls a listing costs
    def __init__(self, folders):
        self.folders = folders
        self.stats = []

    def ilistdir(self, folder):
        for item in self.folders[folder]:
            yield item

    def listdir(self, folder):
        return [item[0] for item in self.folders[folder]]

    def stat(self, path):
        self.stats.append(path)
        return (0x8000, 0, 0, 0, 0, 0, 999, 0, 0, 0)


def test_listing_one_pass():
    import json as _json

    files = [
        ("e.wav", 0x8000, 0, 5),
        ("a.wav", 0x8000, 0, 3),
        ("b.wav", 0x8000, 0, 4),
        (".hidden.wav", 0x8000, 0, 6),
        ("sub", 0x4000, 0, 0),
    ]
    card = FakeCard({"/sd": [("music", 0x4000, 0, 0), ("top.txt", 0x8000, 0, 1)], "/sd/music": files})
    old = swap(transfer, {"os": card})
    try:
        data = _json.loads(transfer._listing("/sd", "/sd/music", "music"))
    finally:
        unswap(transfer, old)
    check("no stat for a listed file", card.stats, [])
    check("names and sizes, by name", data["files"], [["a.wav", 3], ["b.wav", 4], ["e.wav", 5]])
    check("dirs read too", data["dirs"], ["", "music"])
    check("nothing cut", data["more"], False)

    many = [("f%04d.wav" % i, 0x8000, 0, i) for i in range(transfer.MAX_LIST + 1)]
    big = FakeCard({"/sd": [], "/sd/music": many})
    old = swap(transfer, {"os": big})
    try:
        data = _json.loads(transfer._listing("/sd", "/sd/music", "music"))
    finally:
        unswap(transfer, old)
    check("listing capped", (len(data["files"]), data["more"]), (transfer.MAX_LIST, True))
    check("cap without stat", big.stats, [])

    thin = FakeCard({"/sd": [("music", 0x4000, 0)], "/sd/music": [("a.wav", 0x8000, 0)]})
    old = swap(transfer, {"os": thin})
    try:
        data = _json.loads(transfer._listing("/sd", "/sd/music", "music"))
    finally:
        unswap(transfer, old)
    check("size from stat where ilistdir has none", (data["files"], thin.stats), ([["a.wav", 999]], ["/sd/music/a.wav"]))


def test_uploads():
    fresh_card()
    state = new_state()
    pin = "X-PIN: 123456\r\n"
    asked = []
    state["confirm"] = lambda question: asked.append(question) or True
    state["clients"][state["peer"]] = transfer._ALLOWED  # only code is asked
    try:
        data = b"0123456789" * 300
        head = "PUT /api/put?dir=music&name=new.bin HTTP/1.1\r\n{}Content-Length: {}\r\n\r\n".format(pin, len(data))
        check("saved, not asked", (ask(state, head, data)[0], asked), (200, []))
        with open(ROOT + "/music/new.bin", "rb") as f:
            check("same bytes", f.read(), data)
        head = "PUT /api/put?dir=music&name=new.bin HTTP/1.1\r\n{}Content-Length: 3\r\n\r\n".format(pin)
        check("replaced", (ask(state, head, b"abc")[0], open(ROOT + "/music/new.bin").read()), (200, "abc"))
        check("no length", ask(state, "PUT /api/put?dir=&name=x HTTP/1.1\r\n" + pin + "\r\n")[0], 411)
        check("chunked", ask(state, "PUT /api/put?dir=&name=x HTTP/1.1\r\n" + pin + "Transfer-Encoding: chunked\r\n\r\n")[0], 411)
        big = "PUT /api/put?dir=&name=x HTTP/1.1\r\n{}Content-Length: {}\r\n\r\n".format(pin, transfer.MAX_UPLOAD + 1)
        check("too large", ask(state, big)[0], 413)
        short = "PUT /api/put?dir=&name=cut.bin HTTP/1.1\r\n{}Content-Length: 100\r\n\r\n".format(pin)
        check("client stalls", ask(state, short, b"only ten..", stall=True)[0], 500)
        check("closed early", ask(state, short.replace("cut", "cut2"), b"short")[0], 500)
        check("no partial files", sorted(os.listdir(ROOT)), ["music", "top.txt"])
        stopped = new_state()
        stopped["abort"] = lambda: True
        check("q stops it", ask(stopped, head.replace("new.bin", "q.bin"), b"abc")[0], 500)
        check("nothing left", "q.bin.part" in os.listdir(ROOT + "/music") or "q.bin" in os.listdir(ROOT + "/music"), False)
        check("logged", [line for line in state["log"] if line.startswith("got new.bin")] != [], True)
        longest = "n" * transfer.MAX_NAME
        head = "PUT /api/put?dir=music&name={} HTTP/1.1\r\n{}Content-Length: 3\r\n\r\n".format(longest, pin)
        check("longest name saved", (ask(state, head, b"abc")[0], longest in os.listdir(ROOT + "/music")), (200, True))
        check("longer name refused", ask(state, head.replace(longest, longest + "n"), b"abc")[0], 400)
        asked = []
        state["confirm"] = lambda question: asked.append(question) or False
        code = "PUT /api/put?dir=music&name=X.PY. HTTP/1.1\r\n{}Content-Length: 5\r\n\r\n".format(pin)
        client = FakeClient(code.encode() + b"print")
        check("code refused on the PicoCalc", transfer.handle(client, state), 403)
        check("its body read: the browser sees why", client.pos, len(client.data))
        check("asked with the name FAT saves", asked, ["Save code music/X.PY?"])
        check("not saved", [n for n in os.listdir(ROOT + "/music") if n.upper().startswith("X.PY")], [])
        state["confirm"] = lambda question: asked.append(question) or True
        check("code allowed", ask(state, code.replace("X.PY.", "ok.mpy"), b"print")[0], 200)
        check(".mpy asked", asked[1:], ["Save code music/ok.mpy?"])
        state["confirm"] = lambda question: asked.append(question) or False
        ask(state, code.replace("X.PY.", "sp.py" + "%20" * 40), b"print")
        check("trailing spaces: asked as saved", asked[-1], "Save code music/sp.py?")
        name = "a" * 60 + ".py"
        ask(state, code.replace("X.PY.", name), b"print")
        check("a long name: its end shown", asked[-1], "Save code .." + name[-28:] + "?")
        names = ("a.py", "A.MPY", "b.py. ", "c.pyc", "d.txt", "py")
        check("what is code", [transfer.is_code(n) for n in names], [True, True, True, False, False, False])
    finally:
        rm_tree(ROOT)



class SlowSocket:
    # a non-blocking socket as _Client sees it: readinto() gives what has
    # come (None: nothing yet, as lwIP's EAGAIN), write() takes 7 bytes a call
    def __init__(self, pieces):
        self.pieces = list(pieces)
        self.sent = b""
        self.waits = 0
        self.blocking = True

    def setblocking(self, flag):
        self.blocking = flag

    def readinto(self, view):
        if not self.pieces:
            return 0
        piece = self.pieces.pop(0)
        if piece is None:
            self.waits += 1
            return None
        n = min(len(view), len(piece))
        view[:n] = piece[:n]
        if len(piece) > n:
            self.pieces.insert(0, piece[n:])
        return n

    def write(self, data):
        self.sent += bytes(data[:7])
        return min(7, len(data))


def test_client_waits_and_deadlines():
    state = new_state()
    clock = [0]
    saved = transfer._ticks_ms
    transfer._ticks_ms = lambda: clock[0]
    try:
        sock = SlowSocket([b"GET /api/ls HTTP/1.1\r\nX-PIN: 1", None, None, b"23456\r\n\r\nbody"])
        client = transfer._Client(sock, state)
        check("non-blocking", sock.blocking, False)
        got = transfer.read_head(client)
        check("head across waits", (got[0], got[3]["x-pin"], sock.waits), ("GET", "123456", 2))
        view = memoryview(bytearray(10))
        check("the rest after the head", (client.readinto(view), bytes(view[:4])), (4, b"body"))
        check("write in pieces", (client.write(b"0123456789abcdef"), sock.sent), (16, b"0123456789abcdef"))
        slow = transfer._Client(SlowSocket([b"GET / HT"] + [None] * 100), state)
        clock[0] += transfer.HEAD_MS + 1
        try:
            transfer.read_head(slow)
            got = "read"
        except OSError as error:
            got = str(error)
        check("a trickled head is dropped", got, "request too slow")
        state["abort"] = lambda: True
        quit = transfer._Client(SlowSocket([None, b"x"]), state)
        try:
            quit.readinto(memoryview(bytearray(4)))
            got = "read"
        except OSError as error:
            got = str(error)
        check("q while a client waits", (got, state["stop"]), ("stopped", ""))
        state = new_state()
        head = b"PUT /api/put?dir=&name=a.bin HTTP/1.1\r\nX-PIN: 000000\r\nContent-Length: 65536\r\n\r\n"
        sock = TrickleSocket(head, clock)
        clock[0] = 0
        got = transfer.handle(transfer._Client(sock, state), state)
        check("a body trickled to a refusal: answered in time", (got, clock[0] <= transfer.DRAIN_MS + 1000, b"wrong PIN" in sock.sent), (401, True, True))
        sock = SlowSocket([head.replace(b"65536", b"3000"), b"x" * 3000])
        got = transfer.handle(transfer._Client(sock, state), state)
        check("one that comes at once is read whole", (got, sock.pieces), (401, []))
    finally:
        transfer._ticks_ms = saved


class TrickleSocket(SlowSocket):
    # the head at once, then a byte a second of the fake clock, for ever
    def __init__(self, head, clock):
        SlowSocket.__init__(self, [head])
        self.clock = clock

    def readinto(self, view):
        if self.pieces:
            return SlowSocket.readinto(self, view)
        self.clock[0] += 1000
        view[0] = 0x78
        return 1


def test_questions_on_the_picocalc():
    fresh_card()
    state = new_state()
    clock = [0]
    keys = []  # (when, key) from the PicoCalc's keyboard

    def read_key(timeout):
        if not keys or keys[0][0] > clock[0] + timeout:
            clock[0] += timeout
            return None
        when, key = keys.pop(0)
        clock[0] = max(clock[0], when)
        return key

    def answer(script):
        clock[0] = 0
        keys[:] = script
        return transfer._answer(state, "Allow 10.0.0.9?")

    saved = (transfer._ticks_ms, transfer._read_key, transfer._screen_on, transfer._activity)
    transfer._ticks_ms = lambda: clock[0]
    transfer._read_key = read_key
    transfer._screen_on = transfer._activity = lambda: None
    transfer.print = lambda *a, **k: None
    try:
        check("y after a pause", answer([(1500, "y")]), True)
        check("another key: no", answer([(800, "n")]), False)
        check("keys typed before answer nothing", (answer([(0, "y"), (0, "y")]), clock[0]), (None, transfer.ASK_MS))
        check("a key after them, past the pause, does", answer([(0, "n"), (900, "y")]), True)
        check("q at once", (answer([(0, "y"), (40, "q")]), state["stop"]), (False, ""))
        state["stop"] = None
        # a y held through two questions: pressed at 1000, again at 1300, 1400
        clock[0] = 0
        keys[:] = [(1000, "y"), (1300, "y"), (1400, "y")]
        state["confirm"] = lambda question: transfer._answer(state, question)
        state["peer"] = "10.0.0.9"
        code = "PUT /api/put?dir=music&name=held.py HTTP/1.1\r\nX-PIN: 123456\r\nContent-Length: 5\r\n\r\n"
        got = ask(state, code, b"print")
        check("a held y answers one question, not two", (got[0], b"not saved" in got[1], state["clients"]["10.0.0.9"]), (403, True, transfer._ALLOWED))
        check("the code not saved", "held.py" in os.listdir(ROOT + "/music"), False)
    finally:
        transfer._ticks_ms, transfer._read_key, transfer._screen_on, transfer._activity = saved
        del transfer.print
        rm_tree(ROOT)


run(globals())
