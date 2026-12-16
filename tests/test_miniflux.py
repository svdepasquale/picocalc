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


def _with_miniflux(fn, config=None):
    saved = (rss_news.MF_CONFIG_FILE, rss_news.check_wifi, rss_news._http_module, rss_news._LAST_ITEMS, rss_news._DIGESTS)
    rss_news.MF_CONFIG_FILE = TMP
    rss_news.check_wifi = lambda: True
    try:
        pu.save_json(TMP, config or {"url": "https://feed.example", "token": "k"})
        fn()
    finally:
        (rss_news.MF_CONFIG_FILE, rss_news.check_wifi, rss_news._http_module, rss_news._LAST_ITEMS, rss_news._DIGESTS) = saved
        rm_tmp(TMP)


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
            check("split ids {}/{}".format(read, size), [item["id"] for item in got], want)
            check("split count {}/{}".format(read, size), count, len(want))
    finally:
        rss_news.MF_READ_BYTES = saved
    got = runs[(7, 4096)]
    check("title with quotes and brackets", got[1]["title"], tricky)
    check("title with a dot", got[2]["title"], "Tre \u00b7 11 dicembre")
    check("blocks", got[0]["blocks"], _DIGEST_BLOCKS)
    check("unread", got[0]["unread"], True)
    bad = b'{"entries":[{"id":1,"title":"x" broken},{"id":4,"title":"ok","content":"","status":"read"}]}'
    got = []
    rss_news._mf_split(ChunkRaw(bad), bytearray(512), lambda v: got.append(rss_news._digest_item(v)))
    check("bad entry skipped", [(i["id"], i["unread"]) for i in got if i], [(4, False)])


def _digest_config():
    return {"url": "https://feed.example", "token": "k", "digest": "Briefs"}


def test_digests_fetch_and_cache():
    cats = HttpResponse(200, b'[{"id":3,"title":"News"},{"id":12,"title":"briefs"}]')
    body = _digest_body([_entry(10, "News · 11 dicembre"), _entry(11, "Tech · 11 dicembre", status="read")])

    def run():
        req = ScriptedRequests([cats, HttpResponse(200, body), HttpResponse(200, body)])
        rss_news._http_module = lambda: req
        check("has digests", rss_news.has_digests(), True)
        check("two digests", rss_news.digests(show=False), 2)
        check("titles", [d["title"] for d in rss_news._DIGESTS], ["News · 11 dicembre", "Tech · 11 dicembre"])
        check("unread marks", [d["unread"] for d in rss_news._DIGESTS], [True, False])
        check("category looked up", req.calls[0][1], "https://feed.example/v1/categories")
        check("entries asked", req.calls[1][1], "https://feed.example/v1/entries?category_id=12&order=published_at&direction=desc&limit=9")
        check("key sent", req.calls[1][2]["headers"]["X-Auth-Token"], "k")
        check("id kept", pu.load_json(TMP).get("digest_id"), 12)
        rss_news.digests(show=False)
        check("next time: one request", len(req.calls), 3)

    _with_miniflux(run, _digest_config())

    def stale():
        # nothing under the kept id: the category is looked up again
        config = _digest_config()
        config["digest_id"] = 5
        pu.save_json(TMP, config)
        empty = HttpResponse(200, b'{"total":0,"entries":[]}')
        req = ScriptedRequests([empty, HttpResponse(200, b'[{"id":30,"title":"Briefs"}]'), HttpResponse(200, body)])
        rss_news._http_module = lambda: req
        check("found again", rss_news.digests(show=False), 2)
        check("new id kept", pu.load_json(TMP).get("digest_id"), 30)

    _with_miniflux(stale, _digest_config())

    def missing():
        req = ScriptedRequests([HttpResponse(200, b'[{"id":3,"title":"News"}]')])
        rss_news._http_module = lambda: req
        check("no such category", rss_news.digests(show=False), None)

    _with_miniflux(missing, _digest_config())
    _with_miniflux(lambda: check("no digest set", rss_news.has_digests(), False))


def test_digests_titles_only_when_short_of_memory():
    body = _digest_body([_entry(1, "Uno"), _entry(2, "Due"), _entry(3, "Tre")])
    real = rss_news._digest_item
    calls = [0]

    def tight(view, with_text=True, topics=None):
        calls[0] += 1
        if with_text and calls[0] == 2:
            raise MemoryError("memory allocation failed")
        return real(view, with_text, topics)

    def run():
        config = _digest_config()
        config["digest_id"] = 12
        pu.save_json(TMP, config)
        one = _go_json(_entry(2, "Due"))
        req = ScriptedRequests([HttpResponse(200, body), HttpResponse(200, one)])
        rss_news._http_module = lambda: req
        rss_news._digest_item = tight
        try:
            check("all listed", rss_news.digests(show=False), 3)
        finally:
            rss_news._digest_item = real
        check("no text kept", [d["blocks"] for d in rss_news._DIGESTS], [None, None, None])
        shown = []
        saved = swap(rss_news, {"_paged_lines": shown.extend, "_screen_header": lambda *a: None, "_wait_key": lambda *a: None})
        try:
            rss_news._digest_read(rss_news._DIGESTS[1])
        finally:
            unswap(rss_news, saved)
        check("fetched alone", req.calls[1][1], "https://feed.example/v1/entries/2")
        check("then shown", shown[0], "Giorno calmo: meteo & altro...")

    _with_miniflux(run, _digest_config())


def test_digest_topics():
    check("a topic is a word", [rss_news._topic(t, ["news", "tech", "ai"]) for t in ("Tech \u00b7 11 dicembre", "Technica \u00b7 x", "Independent news \u00b7 x", "AI", "NEWS: x")], ["tech", None, None, "ai", "news"])
    titles = ["News \u00b7 11 dicembre", "Independent news \u00b7 11 dicembre", "Tech \u00b7 11 dicembre", "AI \u00b7 11 dicembre", "News \u00b7 10 dicembre"]
    body = _digest_body([_entry(20 + i, title) for i, title in enumerate(titles)])

    def run():
        config = _digest_config()
        config["digest_id"] = 12
        pu.save_json(TMP, config)
        out = []
        rss_news.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
        made = []
        read = []
        real = (rss_news._digest_text, rss_news._digest_item)
        rss_news._digest_text = lambda parts: made.append(1) or real[0](parts)
        rss_news._digest_item = lambda view, with_text=True, topics=None: read.append(1) or real[1](view, with_text, topics)
        try:
            check("none set: all", (rss_news.mf_topics(), out[-1]), ([], "Digests: all"))
            check("set", (rss_news.mf_topics("News", " tech ", ""), out[-1]), (["News", "tech"], "Digests: News, tech"))
            check("saved", pu.load_json(TMP).get("topics"), ["News", "tech"])
            check("each once", (rss_news.mf_topics("News", "news", "Tech"), rss_news._mf_topics({"topics": ["News", " news ", "Tech"]})), (["News", "Tech"], ["news", "tech"]))
            rss_news.mf_setup("https://feed.example", "k", "Briefs")
            check("a new key keeps them", pu.load_json(TMP).get("topics"), ["News", "Tech"])
            config = pu.load_json(TMP)
            config["digest_id"] = 12
            pu.save_json(TMP, config)
            response = HttpResponse(200, body)
            rss_news._http_module = lambda: ScriptedRequests([response])
            check("two listed", rss_news.digests(show=False), 2)
            check("those topics", [d["id"] for d in rss_news._DIGESTS], [20, 22])
            check("their texts only", len(made), 2)
            check("stopped after Tech, its third entry", (0 < response.raw.pos < len(body), len(read)), (True, 3))
            rss_news.mf_topics("News", "Sport")
            response = HttpResponse(200, body)
            rss_news._http_module = lambda: ScriptedRequests([response])
            check("one listed", rss_news.digests(show=False), 1)
            check("the newest News only", [d["id"] for d in rss_news._DIGESTS], [20])
            check("read to the end for Sport", response.raw.pos, len(body))
            rss_news.mf_topics("Sport")
            scripted = ScriptedRequests([HttpResponse(200, body)])
            rss_news._http_module = lambda: scripted
            check("none of them", (rss_news.digests(show=False), out[-1]), (None, "No digests of: Sport"))
            check("one read of the list, no category lookup", len(scripted.calls), 1)
            check("all again", (rss_news.mf_topics(""), "topics" in pu.load_json(TMP)), ([], False))
        finally:
            rss_news._digest_text, rss_news._digest_item = real
            del rss_news.print

    _with_miniflux(run, _digest_config())


def test_digest_list_keys():
    def run():
        rss_news._DIGESTS = [{"id": 1, "title": "Uno", "unread": True, "blocks": ["pA"]}, {"id": 2, "title": "Due", "unread": True, "blocks": ["pB"]}]
        keys = [("enter", 0), ("d", 1), ("down", 1), ("f", 0)]
        seen = []
        req = ScriptedRequests([HttpResponse(204)])
        rss_news._http_module = lambda: req
        saved = swap(
            rss_news,
            {
                "_load_digests": lambda: True,
                "_pick": lambda title, labels, hints, footer, pos, marks: (seen.append(hints), keys.pop(0))[1],
                "_digest_read": lambda item: seen.append(item["id"]),
            },
        )
        try:
            check("f leaves for the feeds", rss_news.digests(), "f")
        finally:
            unswap(rss_news, saved)
        check("opened, then marked", seen[:3], [["new", "new"], 1, ["new", "new"]])
        check("marked read", (req.calls[0][0], rss_news.json.loads(req.calls[0][2]["data"])), ("PUT", {"entry_ids": [2], "status": "read"}))
        check("mark shown", seen[3], ["new", ""])

    _with_miniflux(run, _digest_config())


def test_mf_setup_digest():
    def run():
        check("saved", rss_news.mf_setup("https://feed.example/", "k2", "Briefs"), True)
        check("config", pu.load_json(TMP), {"url": "https://feed.example", "token": "k2", "digest": "Briefs"})
        check("null title shows nothing", rss_news._mf_items({"entries": [{"title": None, "url": None}]})[0]["title"], "")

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
    cases = ((False, None, 0), (True, "q", 1 << 20), (True, "f", 1 << 20), (True, None, 1 << 20), (True, "q", 0))
    for on, result, free in cases:
        calls[:] = []
        saved = swap(
            menu,
            {
                "_load": lambda name: News(on, result),
                "_choose": lambda title, body, keys: calls.append("chooser"),
                "_wait_key": lambda *a: calls.append("wait"),
                "_mem_free": lambda: free,
                "_unload_idle": lambda keep: calls.append("unload " + keep),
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
        [["chooser"], ["digests"], ["digests", "chooser"], ["digests", "wait", "chooser"], ["unload rss_news", "digests"]],
    )


run(globals())
