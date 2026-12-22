try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for rss_news' Miniflux side: the unread list and the digests.
# Run from the repo root with either interpreter:
#   python3 tests/test_miniflux.py
#   micropython tests/test_miniflux.py

import rss_news

# ── the unread list ─────────────────────────────


class LazyRaw:
    # head + n filler bytes + tail, made on demand: no big test allocation
    def __init__(self, head, fill, tail):
        self.data = head + tail  # for json() on short bodies only
        self.head, self.fill, self.tail = head, fill, tail
        self.pos = 0

    def readinto(self, buf):
        size = len(self.head) + self.fill + len(self.tail)
        n = min(len(buf), 4096, size - self.pos)
        for i in range(n):
            p = self.pos + i
            if p < len(self.head):
                buf[i] = self.head[p]
            elif p < len(self.head) + self.fill:
                buf[i] = 120
            else:
                buf[i] = self.tail[p - len(self.head) - self.fill]
        self.pos += n
        return n


_MF_BODY = (
    b'{"total": 7, "entries": [{"id": 11, "title": "Uno &amp; due",'
    b' "url": "https://a", "content": "<p>Testo <b>forte</b></p>",'
    b' "published_at": "2026-10-04T08:15:00Z", "feed": {"title": "Blog"}}]}'
)


SHELF = HERE + "/_tmp_news"


def _with_miniflux(fn, config=None):
    saved = swap(
        rss_news,
        {
            "MF_CONFIG_FILE": TMP,
            "check_wifi": lambda: True,
            "_http_module": None,
            "_LAST_ITEMS": [],
            "MF_DIR": SHELF,
            "MF_DIR_FLASH": SHELF,
            "_poll_key": lambda: None,
            "_screen_header": lambda *args: None,
        },
    )
    rm_tree(SHELF) if rss_news._is_dir(SHELF) else None
    try:
        pu.save_json(TMP, config or {"url": "https://feed.example", "token": "k"})
        fn()
    finally:
        unswap(rss_news, saved)
        rm_tmp(TMP)
        rm_tree(SHELF) if rss_news._is_dir(SHELF) else None


def test_miniflux_fetch_and_mark():
    def run():
        req = ScriptedRequests([HttpResponse(200, _MF_BODY), HttpResponse(204)])
        rss_news._http_module = lambda: req
        check("one entry", rss_news.mf(), 1)
        item = rss_news._LAST_ITEMS[0]
        check("title cleaned", item["title"], "Uno & due")
        check("content cleaned", item["summary"], "Testo forte")
        check("source", item["source"], "Blog")
        check("date", item["date"], "2026-10-04 08:15")
        method, url, kw = req.calls[0]
        check("auth header", kw["headers"]["X-Auth-Token"], "k")
        check("unread query", "status=unread" in url and "limit=3" in url, True)
        check("mark read", rss_news.mf_done(), True)
        method, url, kw = req.calls[1]
        check("PUT entries", (method, url), ("PUT", "https://feed.example/v1/entries"))
        check("ids sent", rss_news.json.loads(kw["data"]), {"entry_ids": [11], "status": "read"})
        check("not sent twice", rss_news.mf_done(), False)

    _with_miniflux(run)
    items = rss_news._mf_items({"entries": [{"title": "Vec<u8> &amp; co", "content": "<p>x</p>"}]})
    check("miniflux title keeps <", items[0]["title"], "Vec<u8> & co")


def test_miniflux_large_and_401():
    def run():
        def big():
            return HttpResponse(200, raw=LazyRaw(b'{"entries": [', rss_news.MF_MAX_BYTES + 10, b"]}"))

        req = ScriptedRequests([big(), HttpResponse(200, _MF_BODY)])
        rss_news._http_module = lambda: req
        check("falls back to 1", rss_news.mf(), 1)
        check("retry used limit=1", "limit=1" in req.calls[1][1], True)
        # no 48 KB block free: one entry in the smaller buffer, and the
        # failed allocation comes before any request
        real_buffer = rss_news._buffer

        def tight_buffer(limit):
            if limit > rss_news.MF_MIN_BYTES:
                raise MemoryError("memory allocation failed")
            return real_buffer(limit)

        rss_news._buffer = tight_buffer
        req = ScriptedRequests([HttpResponse(200, _MF_BODY)])
        rss_news._http_module = lambda: req
        try:
            check("low memory falls back", rss_news.mf(), 1)
            check("one request, for 1", [("limit=1" in c[1]) for c in req.calls], [True])
        finally:
            rss_news._buffer = real_buffer
        req = ScriptedRequests([HttpResponse(401, b"{}")])
        rss_news._http_module = lambda: req
        check("401 stops", rss_news.mf(), 0)
        check("no retry on 401", len(req.calls), 1)
        rss_news._LAST_ITEMS = [{"title": "old RSS item"}]
        req = ScriptedRequests([big(), big()])
        rss_news._http_module = lambda: req
        check("too large", rss_news.mf(), 0)
        check("no stale RSS items left", rss_news._LAST_ITEMS, [])

    _with_miniflux(run)


def test_miniflux_content_cut():
    # a post opening with a long tag: the cut fell inside it, and the
    # unterminated tag read as the summary
    content = '<figure><img srcset="' + "x" * 8000 + '"></figure><p>Testo</p>'
    items = rss_news._mf_items({"entries": [{"title": "T", "content": content}]})
    check("no tag text as summary", items[0]["summary"], "")
    long_text = "<p>" + "parola " * 900 + "</p>"  # cut inside the text: kept
    items = rss_news._mf_items({"entries": [{"title": "T", "content": long_text}, {"title": "U", "content": None}]})
    check("summary from the head", items[0]["summary"][:13], "parola parola")
    check("no content", items[1]["summary"], "")

    def run():
        # cleaning the entries runs out of memory: no MemoryError out of mf()
        real_clean = rss_news._clean_text

        def no_memory(text, limit=0, html=True):
            raise MemoryError("memory allocation failed")

        rss_news._clean_text = no_memory
        rss_news._LAST_ITEMS = [{"title": "old RSS item"}]
        req = ScriptedRequests([HttpResponse(200, _MF_BODY)])
        rss_news._http_module = lambda: req
        try:
            check("out of memory while cleaning", rss_news.mf(), 0)
            check("no stale items", rss_news._LAST_ITEMS, [])
        finally:
            rss_news._clean_text = real_clean

    _with_miniflux(run)


# ── digests ─────────────────────────────────────
# Synthetic digests in the shape Miniflux sends (Go's JSON: <, > and & as
# < > &, raw UTF-8, a feed object after the content)

_DIGEST_HTML = (
    "<blockquote><p>Giorno calmo: meteo &amp; altro…</p></blockquote><hr/>"
    "<h2>\U0001f916 AI e tecnologia</h2>"
    '<h3><a href="https://a.example/x?y=1&amp;z=2" rel="noopener">Titolo «uno»</a></h3>'
    "<p><small>Fonte · 3 mar, 08:05</small></p>"
    "<p>Prima riga\ncon a capo e  spazi, 5€ e \x1b[40;1H fine.</p>"
    '<figure><img src="https://img.example/i.jpg" alt="foto"/><figcaption>no</figcaption></figure>'
    "<h2>\U0001f1ea\U0001f1fa Europa</h2><h3>Due</h3><p><small>Altra</small></p><p>Testo.</p><hr/>"
    "<p><small>2 storie da 2 fonti · Modello</small></p>"
)
_DIGEST_BLOCKS = [
    "oGiorno calmo: meteo & altro...",
    "sAI e tecnologia",
    "hTitolo «uno»",
    "mFonte · 3 mar, 08:05",
    "pPrima riga con a capo e spazi, 5EUR e [40;1H fine.",
    "sEuropa",
    "hDue",
    "mAltra",
    "pTesto.",
    "m2 storie da 2 fonti · Modello",
]


def _go_json(value):
    text = rss_news.json.dumps(value)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode()


def _entry(n, title, content=_DIGEST_HTML, status="unread"):
    return {
        "id": n,
        "user_id": 1,
        "feed_id": 7,
        "status": status,
        "title": title,
        "url": "https://digest.example/" + str(n),
        "published_at": "2026-12-11T06:00:00+01:00",
        "content": content,
        "tags": ["a", "b"],
        "feed": {"id": 7, "title": "Briefs", "rewrite_rules": "{x}", "category": {"id": 12, "title": "Briefs"}},
    }


def _digest_body(entries):
    return _go_json({"total": len(entries), "entries": entries})


def test_digest_text_and_lines():
    blocks = rss_news._digest_text(_DIGEST_HTML.split("<"))
    check("blocks", blocks, _DIGEST_BLOCKS)
    lines = [line.replace("\x1b[0m", "").replace("\x1b[38;5;14m", "S:").replace("\x1b[38;5;15m", "H:").replace("\x1b[38;5;8m", "M:")
             for line in rss_news._digest_lines(blocks[:5] + blocks[-1:])]
    check("first lines", lines[:6], ["Giorno calmo: meteo & altro...", "", "S:AI e tecnologia", "", "H:Titolo «uno»", "M:Fonte · 3 mar, 08:05"])
    # wrapped to the screen: 32 columns on the host, 52 on the PicoCalc
    paragraph = lines[6 : lines.index("", 6)]
    check("the paragraph", " ".join(paragraph), "Prima riga con a capo e spazi, 5EUR e [40;1H fine.")
    check("its lines fit", max(len(line) for line in paragraph) <= pu.DISPLAY_WIDTH, True)
    check("small print after a paragraph: a gap", lines[-2:], ["", "M:2 storie da 2 fonti · Modello"])
    check("lines fit", max(len(pu.clean(line)) for line in rss_news._digest_lines(blocks)) <= pu.DISPLAY_WIDTH + 12, True)
    check("a bare < is text", rss_news._digest_text("<p>a < b</p>".split("<")), ["pa < b"])


def test_digest_split():
    tricky = 'quote \\"x\\" {not} [an] object, slash \\\\'
    entries = [_entry(1, "Uno"), _entry(2, tricky, content="<p>" + "y" * 3000 + "</p>"), _entry(3, "Tre \u00b7 11 dicembre")]
    body = _digest_body(entries)  # 1252, 3362 and 1270 bytes an entry
    saved = rss_news.MF_READ_BYTES
    runs = {}
    try:
        for read, size in ((7, 4096), (1024, 4096), (5, 2048)):
            rss_news.MF_READ_BYTES = read
            got = []
            count = rss_news._mf_split(ChunkRaw(body, 5), bytearray(size), lambda v: got.append(rss_news._digest_item(v)))
            runs[(read, size)] = got
            want = [1, 2, 3] if size > 3400 else [1, 3]  # an entry bigger than the buffer is left out
            check("split ids {}/{}".format(read, size), [item[0] for item in got], want)
            check("split count {}/{}, that one too".format(read, size), count, 3)
    finally:
        rss_news.MF_READ_BYTES = saved
    got = runs[(7, 4096)]
    check("title with quotes and brackets", got[1][1], tricky)
    check("title with a dot", got[2][1], "Tre \u00b7 11 dicembre")
    check("unread, its blocks", got[0][2:], (True, _DIGEST_BLOCKS))
    got = []
    try:
        rss_news._mf_split(ChunkRaw(body[: len(body) // 2]), bytearray(4096), lambda v: got.append(1))
    except ValueError as error:
        got.append(str(error))
    check("closed half way: said", got, [1, "the answer is cut short"])
    bad = b'{"entries":[{"id":1,"title":"x" broken},{"id":4,"title":"ok","content":"","status":"read"}]}'
    got = []
    rss_news._mf_split(ChunkRaw(bad), bytearray(512), lambda v: got.append(rss_news._digest_item(v)))
    check("bad entry skipped", [(i[0], i[2]) for i in got if i], [(4, False)])


def _digest_config():
    return {"url": "https://feed.example", "token": "k", "digest": "Briefs"}


def _kept():
    return pu.load_json(SHELF + "/index.json")["items"]


def test_digests_are_kept():
    cats = HttpResponse(200, b'[{"id":3,"title":"News"},{"id":12,"title":"briefs"}]')
    # the first time, newest first; then only what came after it, oldest first
    first = _digest_body([_entry(11, "Tech · 11 dicembre", status="read"), _entry(10, "News · 11 dicembre")])
    then = _digest_body([_entry(20, "News · 12 dicembre"), _entry(21, "Tech · 12 dicembre")])

    def run():
        req = ScriptedRequests([cats, HttpResponse(200, first), HttpResponse(200, then)])
        rss_news._http_module = lambda: req
        check("has digests", rss_news.has_digests(), True)
        check("two digests", rss_news.digests(show=False), 2)
        check("newest first", _kept(), [[11, "Tech · 11 dicembre", False], [10, "News · 11 dicembre", True]])
        check("category looked up", req.calls[0][1], "https://feed.example/v1/categories")
        most = rss_news.MF_FIRST if rss_news._is_dir("/sd") else rss_news.MF_KEEP_FLASH
        want = "https://feed.example/v1/entries?category_id=12&order=id&direction=desc&limit={}".format(most)
        check("entries asked", req.calls[1][1], want)
        check("key sent", req.calls[1][2]["headers"]["X-Auth-Token"], "k")
        check("id kept", pu.load_json(TMP).get("digest_id"), 12)
        with open(SHELF + "/10.txt") as f:
            check("its text, a block a line", f.read().split("\n")[:-1], _DIGEST_BLOCKS)
        rss_news._wifi_connected = lambda: False
        check("no Wi-Fi: the ones kept", (rss_news.digests(show=False), len(req.calls)), (2, 2))
        config = rss_news._mf_config()
        shelf = rss_news._Shelf(config)
        check("new ones", rss_news._digests_sync(config, shelf), 2)
        check("only those asked for", req.calls[2][1], "https://feed.example/v1/entries?category_id=12&order=id&direction=asc&limit=100&after_entry_id=11")
        check("on top", [item[0] for item in _kept()], [21, 20, 11, 10])

    saved = swap(rss_news, {"_wifi_connected": lambda: True})
    try:
        _with_miniflux(run, _digest_config())
    finally:
        unswap(rss_news, saved)

    gone = b'{"error_message":"invalid category ID"}'  # Miniflux 2.3.6, an id it does not know

    def stale():
        # the category made again: its new id is looked up, with digests kept
        # already or none
        for answer in ((400, gone), (404, b"{}"), (200, b'{"total":0,"entries":[]}')):
            for kept in ((), ((4, "News \xb7 4", True),)):
                if kept and answer[0] == 200:
                    continue  # nothing new, as on most days
                rm_tree(SHELF) if rss_news._is_dir(SHELF) else None
                config = _digest_config()
                config["digest_id"] = 5
                pu.save_json(TMP, config)
                _shelf(*kept)
                req = ScriptedRequests([HttpResponse(*answer), HttpResponse(200, b'[{"id":30,"title":"Briefs"}]'), HttpResponse(200, first)])
                rss_news._http_module = lambda: req
                config = rss_news._mf_config()
                check("found again after {}".format(answer[0]), rss_news._digests_sync(config, rss_news._Shelf(config)), 2)
                check("under the new id, kept", ("category_id=30&" in req.calls[2][1], pu.load_json(TMP).get("digest_id")), (True, 30))
        refused = ScriptedRequests([HttpResponse(400, gone), HttpResponse(200, b'[{"id":30,"title":"Briefs"}]'), HttpResponse(400, gone)])
        rss_news._http_module = lambda: refused
        check("refused again: no third time", (rss_news._digests_sync(config, rss_news._Shelf(config)), len(refused.calls)), (None, 3))

    _with_miniflux(stale, _digest_config())

    def missing():
        req = ScriptedRequests([HttpResponse(200, b'[{"id":3,"title":"News"}]')])
        rss_news._http_module = lambda: req
        check("no such category", rss_news.digests(show=False), None)

    _with_miniflux(missing, _digest_config())
    _with_miniflux(lambda: check("no digest set", rss_news.has_digests(), False))


def _shelf(*digests):
    shelf = rss_news._Shelf(rss_news._mf_config())
    for number, title, unread in digests:
        shelf.add((number, title, unread, ["pText of " + str(number)]), True)
    shelf.synced = 0
    shelf.save()
    return shelf


def test_digests_cut_short():
    body = _digest_body([_entry(n, "News \xb7 {}".format(n)) for n in (5, 6, 7)])

    def run():
        config = _digest_config()
        config["digest_id"] = 12
        pu.save_json(TMP, config)
        shelf = _shelf((4, "News \xb7 4", True))
        # the connection drops in the third one: the next time goes on from 6
        cut = HttpResponse(200, raw=CutRaw(body[: 2 * len(body) // 3 + 200], OSError(104)))
        req = ScriptedRequests([cut, HttpResponse(200, _digest_body([_entry(7, "News \xb7 7")]))])
        rss_news._http_module = lambda: req
        check("cut", rss_news._digests_sync(config, shelf), None)
        check("what came is kept", [item[0] for item in _kept()], [6, 5, 4])
        check("not called up to date", shelf.synced, 0)
        shelf = rss_news._Shelf(config)
        check("the rest", (rss_news._digests_sync(config, shelf), req.calls[1][1].endswith("after_entry_id=6")), (1, True))
        shelf.most = 2
        shelf.changed = True
        shelf.save()
        check("old ones go, their files too", (len(_kept()), sorted(os.listdir(SHELF))), (2, ["6.txt", "7.txt", "index.json"]))
        other = dict(config)
        other["url"] = "https://other.example"
        check("another server's: none of them", (rss_news._Shelf(other).items, os.listdir(SHELF)), ([], ["index.json"]))

    _with_miniflux(run, _digest_config())


def test_first_look_stopped():
    def run():
        config = _digest_config()
        config["digest_id"] = 12
        pu.save_json(TMP, config)
        body = _digest_body([_entry(n, "News \xb7 {}".format(n)) for n in (9, 8, 7)])
        rest = _digest_body([_entry(n, "News \xb7 {}".format(n)) for n in (8, 7)])
        req = ScriptedRequests([HttpResponse(200, body), HttpResponse(200, rest), HttpResponse(200, _digest_body([_entry(10, "News \xb7 10")]))])
        rss_news._http_module = lambda: req
        keys = ["q"]
        saved = swap(rss_news, {"_poll_key": lambda: keys.pop(0) if keys else None})
        try:
            rss_news._digests_sync(config, rss_news._Shelf(config))
            shelf = rss_news._Shelf(config)
            check("stopped after one", ([item[0] for item in shelf.items], shelf.whole, shelf.synced), ([9], False, 0))
            check("the older ones, then the new", rss_news._digests_sync(config, shelf), 3)
            check("in order", [item[0] for item in _kept()], [10, 9, 8, 7])
            check("asked for", [call[1].split("&direction=")[1].split("&limit=")[0] + call[1][call[1].rindex("&") :] for call in req.calls[1:]],
                  ["desc&before_entry_id=9", "asc&after_entry_id=9"])
            check("all there", rss_news._Shelf(config).whole, True)
        finally:
            unswap(rss_news, saved)
        data = pu.load_json(SHELF + "/index.json")
        data["items"].append(["../x", "odd", True])
        pu.save_json(SHELF + "/index.json", data)
        check("a name that is no number", len(rss_news._Shelf(config).items), 4)
        saved = swap(rss_news, {"save_json": lambda *a: False})
        try:
            shelf.changed = True
            shelf.save()
            check("an index not written is tried again", shelf.changed, True)
        finally:
            unswap(rss_news, saved)

    _with_miniflux(run, _digest_config())


class DigestServer:
    # Miniflux with these entries: the ones after after_entry_id, `limit` of them
    def __init__(self, entries):
        self.entries = entries
        self.after = []

    def request(self, method, url, **kw):
        after = int(url.split("after_entry_id=")[1])
        self.after.append(after)
        limit = int(url.split("limit=")[1].split("&")[0])
        return HttpResponse(200, _digest_body([entry for entry in self.entries if entry["id"] > after][:limit]))


def test_more_new_digests_than_one_look_brings():
    def look(entries, keys=()):
        # (how many came, the newest kept, what was asked, called up to date)
        config = _digest_config()
        config["digest_id"] = 12
        rm_tree(SHELF) if rss_news._is_dir(SHELF) else None
        shelf = _shelf((1, "News \xb7 1", False))
        server = DigestServer(entries)
        rss_news._http_module = lambda: server
        keys = list(keys)
        rss_news._poll_key = lambda: keys.pop(0) if keys else None
        came = rss_news._digests_sync(config, shelf)
        return came, _kept()[0][0], server.after, shelf.synced > 0

    def some(first, last, **kw):
        return [_entry(n, "News \xb7 {}".format(n), "<p>x</p>", **kw) for n in range(first, last + 1)]

    def run():
        check("three looks", look(some(2, 13)), (12, 13, [1, 6, 11], True))
        check("one", look(some(2, 5)), (4, 5, [1], True))
        check("just full: one more to know", look(some(2, 6)), (5, 6, [1, 6], True))
        big = some(2, 7)
        big[3]["content"] = "<p>" + "y" * 3000 + "</p>"  # left out, but it was one of the five
        check("one left out", look(big), (5, 7, [1, 6], True))
        for entry in big:
            entry["title"], entry["content"] = "z" * 3000, ""
        check("none that can be kept: no second look, not up to date", look(big), (0, 1, [1], False))
        check("stopped with q: not up to date", look(some(2, 13), (None, None, None, None, "q")), (5, 6, [1], False))

    saved = swap(rss_news, {"MF_LOOK": 5, "MF_ENTRY_BYTES": 2048, "_clock_synced": lambda: True})
    try:
        _with_miniflux(run, _digest_config())
    finally:
        unswap(rss_news, saved)


def test_digest_read():
    import reader

    shown = []

    def run():
        shelf = _shelf((1, "Uno", True), (2, "Due", True))
        req = ScriptedRequests([HttpResponse(200, _go_json(_entry(1, "Uno")))])
        rss_news._http_module = lambda: req
        check("the key that left it", rss_news._digest_read(shelf, shelf.items[0], True), "n")
        check("shown", shown[-1], ("Due", ["Text of 2"], (("n", "next"),)))
        check("seen here", shelf.items[0][2], False)
        os.remove(SHELF + "/1.txt")
        rss_news._digest_read(shelf, shelf.items[1], False)
        check("its file gone: fetched alone", req.calls[0][1], "https://feed.example/v1/entries/1")
        check("then shown, no next", (shown[-1][1][0], shown[-1][2]), ("Giorno calmo: meteo & altro...", ()))
        check("and kept again", shelf.read(1), _DIGEST_BLOCKS)

    saved = swap(reader, {"show_lines": lambda title, lines, keys=(), pos=0: (shown.append((title, lines, keys)), ("n", 0))[1]})
    try:
        _with_miniflux(run, _digest_config())
    finally:
        unswap(reader, saved)


def test_digest_topics():
    check("a topic", [rss_news._topic(t) for t in ("Tech \u00b7 11 dicembre", "Independent news \u00b7 x", "AI")], ["Tech", "Independent news", "AI"])

    def run():
        out = []
        rss_news.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
        try:
            check("none set: all", (rss_news.mf_topics(), out[-1]), ([], "Digests: all"))
            check("set, each once", (rss_news.mf_topics("News", " tech ", "", "news"), out[-1]), (["News", "tech"], "Digests: News, tech"))
            rss_news.mf_setup("https://feed.example", "k", "Briefs")
            check("a new key keeps them", pu.load_json(TMP).get("topics"), ["News", "tech"])
            _shelf((1, "News \u00b7 11", True), (2, "Independent news \u00b7 11", True), (3, "Tech \u00b7 11", False), (4, "News \u00b7 12", True))
            check("those topics only", rss_news.digests(show=False), 3)
            starts = [rss_news._about(title, ["news"]) for title in ("NEWS: x", "News", "Newsletter", "The news")]
            check("what it starts with", starts, [True, True, False, False])
            rss_news.mf_topics("Sport")
            check("none of them", (rss_news.digests(show=False), out[-1]), (None, "No digests yet."))
            check("all again", (rss_news.mf_topics(""), "topics" in pu.load_json(TMP), rss_news.digests(show=False)), ([], False, 4))
        finally:
            del rss_news.print

    _with_miniflux(run, _digest_config())


def test_digest_list_keys():
    seen = []
    script = [("enter", 0), ("d", 1), ("t", 1), ("t", 0), ("t", 0), ("D", 0), ("f", 0)]

    def run():
        _shelf((1, "News \xb7 1", True), (2, "Tech \xb7 1", True), (3, "News \xb7 2", True))
        req = ScriptedRequests([HttpResponse(204), HttpResponse(204)])
        rss_news._http_module = lambda: req
        saved = swap(
            rss_news,
            {
                "_pick": lambda title, labels, hints, footer, pos, marks: (seen.append((title, hints)), script.pop(0))[1],
                "_digest_read": lambda shelf, item, more: seen.append(item[0]),
                "_wifi_connected": lambda: False,
            },
        )
        try:
            check("f leaves for the feeds", rss_news.digests(), "f")
        finally:
            unswap(rss_news, saved)
        check("opened, then one marked", seen[:4], [("Digests", ["new"] * 3), 3, ("Digests", ["new"] * 3), ("Digests", ["new", "", "new"])])
        check("by topic, then all", [title for title, hints in seen[4:]], ["News", "Tech", "Digests", "Digests"])
        sent = [(call[0], rss_news.json.loads(call[2]["data"])["entry_ids"]) for call in req.calls]
        check("marked on the server", sent, [("PUT", [2]), ("PUT", [3, 2, 1])])
        check("and kept so", [item[2] for item in _kept()], [False] * 3)

    _with_miniflux(run, _digest_config())


def test_full_text():
    check("a value alone", rss_news._json_text(bytearray(b'{"content":"a \\"b\\" \\u003cp\\u003e","x":1}'), 41, "content"), 'a "b" <p>')
    cut = bytearray(b'{"content":"one two thr\\u003')
    check("one cut: whole words", rss_news._json_text(cut, len(cut), "content"), "one two")
    check("none", rss_news._json_text(bytearray(b"{}"), 2, "content"), None)

    def run():
        req = ScriptedRequests([HttpResponse(200, _go_json({"reading_time": 3, "content": "<h1>T</h1><p>Testo</p>"})), HttpResponse(500, b"{}")])
        rss_news._http_module = lambda: req
        check("the article", [plain(line) for line in rss_news._mf_article(7)], ["T", "Testo"])
        check("asked, nothing changed there", req.calls[0][:2], ("GET", "https://feed.example/v1/entries/7/fetch-content"))
        check("a site that says no", rss_news._mf_article(7), None)
        long = "<p>" + "</p><p>".join(["word " * 60] * 60) + "</p>"
        req.responses.append(HttpResponse(200, _go_json({"content": long})))
        check("a long one says it is cut", "the rest is" in " ".join([plain(line) for line in rss_news._mf_article(7)[-3:]]), True)

    _with_miniflux(run)


def test_mf_setup_digest():
    def run():
        check("saved", rss_news.mf_setup("https://feed.example/", "k2", "Briefs"), True)
        check("config", pu.load_json(TMP), {"url": "https://feed.example", "token": "k2", "digest": "Briefs"})
        check("null title shows nothing", rss_news._mf_items({"entries": [{"title": None, "url": None}]})[0]["title"], "")
        out = []
        rss_news.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
        try:
            config = rss_news._mf_config()
            config.update({"digest_id": 12, "topics": ["News"]})
            pu.save_json(TMP, config)
            check("a new key", (rss_news.mf_setup("https://feed.example", "k3"), rss_news.has_digests()), (True, True))
            check("keeps the category and the topics, not the id", pu.load_json(TMP), {"url": "https://feed.example", "token": "k3", "digest": "Briefs", "topics": ["News"]})
            check("says it", out[-1], "Digests from: Briefs")
            rss_news.mf_setup("https://feed.example", "k3", "")
            check("'' takes it off", (rss_news.has_digests(), out[-1]), (False, "No digest category."))
            rss_news.mf_setup("https://feed.example", "k3", "Briefs")
            rss_news.mf_setup("https://other.example", "k4")
            check("another server's is not this one's", pu.load_json(TMP), {"url": "https://other.example", "token": "k4", "topics": ["News"]})
        finally:
            del rss_news.print

    _with_miniflux(run)


def test_news_opens_on_digests():
    import menu

    calls = []

    class News:
        def __init__(self, digests, result):
            self.on, self.result = digests, result

        def has_digests(self):
            return self.on

        def digests(self):
            calls.append("digests")
            return self.result

    got = []
    for on, result in ((False, None), (True, "q"), (True, "f"), (True, None)):
        calls[:] = []
        saved = swap(
            menu,
            {
                "_load": lambda name: News(on, result),
                "_choose": lambda title, body, keys: calls.append("chooser"),
                "_wait_key": lambda *a: calls.append("wait"),
            },
        )
        try:
            menu._news()
        finally:
            unswap(menu, saved)
        got.append(calls[:])
    check(
        "routes",
        got,
        [["chooser"], ["digests"], ["digests", "chooser"], ["digests", "wait", "chooser"]],
    )


run(globals())
