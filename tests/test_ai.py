try:
    from harness import *  # noqa
except ImportError:  # on the device tools/test_device.sh puts harness.py in front
    pass

# Host checks for ai_chat: Claude's Messages API and OpenAI-compatible servers.
# Run from the repo root with either interpreter:
#   python3 tests/test_ai.py
#   micropython tests/test_ai.py

import ai_chat as ai


# Claude's stream as the API sends it (shape of a reply captured 2026-12-11,
# with the fallback beta on): event lines, a thinking block with no text,
# a ping, the text, the stop reason; a line after message_stop is not read
def _claude_events(*texts, stop="end_turn", extra=b""):
    out = [
        b"event: message_start\n",
        b'data: {"type":"message_start","message":{"model":"claude-opus-5-6","id":"msg_1","type":"message",'
        b'"role":"assistant","content":[],"stop_reason":null,"usage":{"input_tokens":72,"output_tokens":1}}}\n\n',
        b"event: content_block_start\n",
        b'data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":"","signature":""}}\n\n',
        b'event: ping\ndata: {"type": "ping"}\n\n',
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":""}}\n\n',
        b'data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"Q0FFU0FC"}}\n\n',
        b'data: {"type":"content_block_stop","index":0}\n\n',
        b'data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}\n\n',
    ]
    for text in texts:
        out.append(b"event: content_block_delta\n")
        out.append(b'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":' + text + b"}}\n\n")
    out.append(extra)
    out.append(b'data: {"type":"content_block_stop","index":1}\n\n')
    out.append(b'data: {"type":"message_delta","delta":{"stop_reason":"' + stop.encode() + b'","stop_sequence":null},"usage":{"output_tokens":12}}\n\n')
    out.append(b'event: message_stop\ndata: {"type":"message_stop"}\n\n')
    out.append(b'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"late"}}\n\n')
    return b"".join(out)


_CLAUDE_OK = _claude_events(b'"ok"')
_SSE_OK = b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n'


def _with_ai(config, body):
    # ask() against a scripted server; returns what ai_chat printed
    saved = (ai.CONFIG_FILE, ai.check_wifi, ai._http_module)
    out = []
    ai.CONFIG_FILE = TMP
    ai.check_wifi = lambda: True
    ai.print = lambda *a, **k: out.append(" ".join(str(x) for x in a))
    try:
        pu.save_json(TMP, config)
        body()
    finally:
        ai.CONFIG_FILE, ai.check_wifi, ai._http_module = saved
        del ai.print
        ai._HISTORY[:] = []
        ai._LAST_RESPONSES[:] = []
        ai._FALLBACKS[0] = True
        ai._STOP[0] = None
        rm_tmp(TMP)
    return out


def _sent(req, n=0):
    # (url, headers, payload) of request n
    method, url, kw = req.calls[n]
    return url, kw["headers"], ai.json.loads(kw["data"].decode())


ai._clock_synced = lambda: False  # no date in the prompts sent, but where a test sets it


# ── streams ─────────────────────────────────────


def test_claude_stream():
    got = []
    text = ai._sse_text(ChunkRaw(_claude_events(b'"Ciao"', b'" mondo"'), 5), got.append)
    check("claude text", text, "Ciao mondo")
    check("emitted", "".join(got), "Ciao mondo")
    check("stop reason", ai._STOP[0], "end_turn")
    err = b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}\n\n'
    shown = []
    ai.print = lambda *a, **k: shown.append(" ".join(str(x) for x in a))
    try:
        check("error event stops", ai._sse_text(ChunkRaw(err), lambda t: None), "")
    finally:
        del ai.print
    check("error said", shown, ["Err: Overloaded"])


def test_openai_stream():
    body = (
        b": OPENROUTER PROCESSING\n\n"
        b'data: {"choices":[{"delta":{"content":"Ciao"}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":" mondo"}}]}\n\n'
        b'data: {"choices":[{"delta":{}}]}\n\n'
        b"data: [DONE]\n\n"
        b'data: {"choices":[{"delta":{"content":"late"}}]}\n\n'
    )
    got = []
    text = ai._sse_text(ChunkRaw(body, 5), got.append)
    check("sse text", text, "Ciao mondo")
    check("sse emitted", "".join(got), "Ciao mondo")
    err = b'data: {"error":{"message":"quota"}}\n\n'
    check("sse error stops", ai._sse_text(ChunkRaw(err), lambda t: None), "")


def test_stream_printer_wraps():
    out = []
    printer = ai._StreamPrinter(width=10, out=out.append)
    printer("one two thr")
    printer("ee four\nfive")
    printer.close()
    check("wrapped lines", "".join(out), "one two\nthree four\nfive\n")


def test_stream_printer_keeps_indent():
    out = []
    printer = ai._StreamPrinter(width=20, out=out.append)
    printer("def f(x):\n  ")  # an indent split across two deltas
    printer("  if x:\n        return  1")
    printer.close()
    check("indentation streamed", "".join(out), "def f(x):\n    if x:\n        return 1\n")


def test_stream_guards():
    saved = (ai._poll_key, ai._ticks_ms)
    clock = [0]
    shown = []

    def tick():
        clock[0] += 60
        return clock[0]

    try:
        ai._ticks_ms = tick
        ai.print = lambda *a, **k: shown.append(" ".join(str(x) for x in a))
        ai._poll_key = lambda: None
        body = b'data: {"choices":[{"delta":{"content":"hi \\u001b[40;1H there"}}]}\n\ndata: [DONE]\n'
        got = []
        check("ESC dropped", ai._sse_text(ChunkRaw(body), got.append), "hi [40;1H there")
        keys = [None, "q"]
        ai._poll_key = lambda: keys.pop(0) if keys else None
        lines = b"".join(b'data: {"choices":[{"delta":{"content":"w "}}]}\n' for _ in range(20))
        got = []
        check("q stops", ai._sse_text(ChunkRaw(lines, 64), got.append), "w ")
        check("said so", shown[-1].endswith("(stopped)\x1b[0m"), True)
        # a stream that never ends a line: q still acts between reads
        raw = ChunkRaw(b"x" * (ai.MAX_LINE_BYTES - 100), 64)
        keys[:] = [None, None, "q"]
        check("q inside a line", ai._sse_text(raw, lambda t: None), "")
        check("stopped early", raw.pos < 1000, True)
        ai._poll_key = lambda: None
        shown[:] = []
        got = []
        good = b'data: {"choices":[{"delta":{"content":"ok "}}]}\n'
        check("endless line skipped", ai._sse_text(ChunkRaw(b"x" * (ai.MAX_LINE_BYTES + 600), 256), got.append), "")
        big = good + b'data: {"results":"' + b"x" * (2 * ai.MAX_LINE_BYTES) + b'"}\n' + good
        check("a long line between two", ai._sse_text(ChunkRaw(big, 64), got.append), "ok ok ")
        check("nothing said", shown, [])
        shown[:] = []
        many = b"".join(b'data: {"choices":[{"delta":{"content":"abcdefghij"}}]}\n' for _ in range(200))
        text = ai._sse_text(ChunkRaw(many), lambda t: None)
        check("long reply cut", len(text), ai.MAX_OUTPUT_CHARS)
        check("cut shown", shown[-1].endswith("(cut: too long)\x1b[0m"), True)
    finally:
        ai._poll_key, ai._ticks_ms = saved
        del ai.print


# ── requests ────────────────────────────────────


def test_claude_request():
    # requests sends len(data) as Content-Length: a str counts characters,
    # and MicroPython's json writes accents as raw UTF-8
    prompt = "perché — caffè"
    req = ScriptedRequests([HttpResponse(200, _CLAUDE_OK)])

    def run():
        ai._http_module = lambda: req
        check("reply", ai.ask(prompt), "ok")

    _with_ai({"key": "sk-ant-k"}, run)
    check("body is bytes", isinstance(req.calls[0][2]["data"], bytes), True)
    url, headers, payload = _sent(req)
    check("Anthropic URL", url, "https://api.anthropic.com/v1/messages")
    check("key header", headers.get("x-api-key"), "sk-ant-k")
    check("no bearer", "Authorization" in headers, False)
    check("version", headers.get("anthropic-version"), "2026-10-21")
    check("fallback beta", headers.get("anthropic-beta"), ai.FALLBACK_BETA)
    check("model", payload["model"], "claude-opus-5-6")
    check("system on top", payload["system"], ai.DEFAULT_SYSTEM_PROMPT)
    check("only the question", payload["messages"], [{"role": "user", "content": prompt}])
    check("effort", payload["output_config"], {"effort": "low"})
    check("fallbacks", payload["fallbacks"], "default")
    check("no temperature (400 on 2026-10-21)", "temperature" in payload, False)
    check("no thinking settings (it always thinks)", "thinking" in payload, False)
    check("room for thinking", payload["max_tokens"], 3000)
    check("wait for thinking", req.calls[0][2]["timeout"], 60)
    check("streamed", payload["stream"], True)


def test_claude_memory_and_settings():
    req = ScriptedRequests([HttpResponse(200, _claude_events(b'"uno"')), HttpResponse(200, _claude_events(b'"due"'))])

    def run():
        ai._http_module = lambda: req
        ai.ask("primo")
        ai.ask("secondo")

    _with_ai({"key": "k", "model": "claude-sonnet-5-6", "effort": "medium", "system_prompt": "Be brief."}, run)
    url, headers, payload = _sent(req, 1)
    check(
        "history as plain text",
        payload["messages"],
        [
            {"role": "user", "content": "primo"},
            {"role": "assistant", "content": "uno"},
            {"role": "user", "content": "secondo"},
        ],
    )
    check("model set", payload["model"], "claude-sonnet-5-6")
    check("effort set", payload["output_config"]["effort"], "medium")
    check("more room at medium", (payload["max_tokens"], req.calls[1][2]["timeout"]), (6000, 90))
    check("system set", payload["system"], "Be brief.")


def test_key_routing():
    lan = "http://192.168.1.20:8080/v1/chat/completions"

    def sent(config):
        req = ScriptedRequests([HttpResponse(200, _CLAUDE_OK if "endpoint" not in config else _SSE_OK)])

        def run():
            ai._http_module = lambda: req
            ai.ask("hi")

        _with_ai(config, run)
        return _sent(req) if req.calls else None

    url, headers, payload = sent({"key": "sk-ant", "endpoint": lan})
    check("LAN server: not the Anthropic key", ("x-api-key" in headers, "Authorization" in headers), (False, False))
    check("LAN server: OpenAI shape", (url, payload["messages"][0]["role"], "temperature" in payload), (lan, "system", True))
    check("LAN server: its own limit", payload["max_tokens"], ai.MAX_TOKENS)
    url, headers, payload = sent({"key": "sk-ant", "endpoint": lan, "endpoint_key": "lan", "endpoint_model": "qwen"})
    check("LAN server: its own key", headers.get("Authorization"), "Bearer lan")
    check("LAN server: its model", payload["model"], "qwen")
    url, headers, payload = sent({"endpoint": "https://openrouter.ai/api/v1/chat/completions", "endpoint_key": "sk-or"})
    check("OpenRouter as an endpoint", (headers.get("Authorization"), "x-api-key" in headers), ("Bearer sk-or", False))
    check("no key, no request", sent({}), None)

    def run():
        ai.set_endpoint(lan, "lan", "qwen")
        check("key and model kept with their URL", (ai._load_config().get("endpoint_key"), ai._load_config().get("endpoint_model")), ("lan", "qwen"))
        ai.set_endpoint("http://10.0.0.2/v1/chat/completions")
        check("new URL drops them", ("endpoint_key" in ai._load_config(), "endpoint_model" in ai._load_config()), (False, False))
        ai.set_endpoint(lan, "lan")
        ai.set_endpoint()
        check("back to Claude", ai._load_config(), {"key": "sk-ant"})
        check("effort checked", ai.set_effort("huge"), False)
        check("effort saved", (ai.set_effort("High"), ai._load_config()["effort"]), (True, "high"))

    out = _with_ai({"key": "sk-ant"}, run)
    check("no key in what was printed", [line for line in out if "sk-ant" in line], [])


def test_fallback_beta_retired():
    # the API stops taking the beta: asked again without it, and from then on
    gone = HttpResponse(400, b'{"type":"error","error":{"type":"invalid_request_error","message":"fallbacks: Extra inputs are not permitted"}}')
    req = ScriptedRequests([gone, HttpResponse(200, _CLAUDE_OK), HttpResponse(200, _CLAUDE_OK)])

    def run():
        ai._http_module = lambda: req
        check("answered", ai.ask("hi"), "ok")
        check("left out from now on", ai._FALLBACKS[0], False)
        ai.ask("again")

    out = _with_ai({"key": "k"}, run)
    check("first closed", gone.closed, True)
    for n in (1, 2):
        url, headers, payload = _sent(req, n)
        check("no beta " + str(n), ("anthropic-beta" in headers, "fallbacks" in payload), (False, False))
    check("nothing shown for it", [line for line in out if "HTTP" in line], [])
    other = HttpResponse(400, b'{"type":"error","error":{"type":"invalid_request_error","message":"max_tokens: too large"}}')
    req = ScriptedRequests([other])

    def run_other():
        ai._http_module = lambda: req
        check("other 400: no reply", ai.ask("hi"), None)

    out = _with_ai({"key": "k"}, run_other)
    check("other 400: one request", len(req.calls), 1)
    check("other 400: said", out[-2:], ["HTTP: 400", "Err: max_tokens: too large"])


def test_stop_reasons_and_fallback_note():
    switch = (
        b'data: {"type":"content_block_start","index":2,"content_block":{"type":"fallback",'
        b'"from":{"model":"claude-opus-5-6"},"to":{"model":"claude-opus-5-5"}}}\n\n'
        b'data: {"type":"content_block_delta","index":3,"delta":{"type":"text_delta","text":" two"}}\n\n'
    )
    req = ScriptedRequests(
        [
            HttpResponse(200, _claude_events(b'"part"', extra=switch)),
            HttpResponse(200, _claude_events(b'"long"', stop="max_tokens")),
            HttpResponse(200, _claude_events(b'"no"', stop="refusal")),
        ]
    )

    def run():
        ai._http_module = lambda: req
        check("fallback: both parts kept", ai.ask("a"), "part two")
        check("fallback: saved under the model that answered", ai._LAST_RESPONSES[-1]["model"], "claude-opus-5-5")
        check("max_tokens: kept", ai.ask("b"), "long")
        check("no fallback: saved under the model asked", ai._LAST_RESPONSES[-1]["model"], "claude-opus-5-6")
        check("refusal: no answer", ai.ask("c"), None)
        check("refusal not remembered", [m["content"] for m in ai._HISTORY], ["a", "part two", "b", "long"])

    out = _with_ai({"key": "k"}, run)
    joined = "\n".join(out)
    check("switch said", "(answered by claude-opus-5-5)" in joined, True)
    check("token limit said", "(cut: token limit)" in joined, True)
    check("refusal said", "(declined by the safety filter)" in joined, True)


def test_json_replies_and_one_pager():
    # stream off, or a server that ignores "stream": true, answers JSON
    claude = HttpResponse(
        200,
        b'{"content":[{"type":"thinking","thinking":"","signature":"x"},{"type":"text","text":"plain"}],"stop_reason":"end_turn"}',
    )
    claude.headers = {"Content-Type": "application/json"}
    openai = HttpResponse(200, b'{"choices":[{"message":{"content":"local"}}]}')
    openai.headers = {"Content-Type": "application/json"}
    req = ScriptedRequests([claude, openai])

    def run():
        ai._http_module = lambda: req
        check("Claude JSON reply", ai.ask("q"), "plain")
        ai.set_endpoint("http://10.0.0.2/v1/chat/completions")
        check("OpenAI JSON reply", ai.ask("q"), "local")

    _with_ai({"key": "k"}, run)
    got = []
    body = 'data: {"choices":[{"delta":{"content":"5\u20ac\\tok\u2026"}}]}\n\n'.encode()
    check("drawn widths", ai._sse_text(ChunkRaw(body), got.append), "5EUR    ok...")
    shown = []
    import reader

    saved = swap(reader, {"show_lines": lambda title, lines, *args: shown.extend(lines)})
    try:
        item = {"model": "m", "elapsed_ms": 7, "prompt": "q?", "answer": "a.", "sources": ["https://a.example/x"]}
        waited = ai._render_response_detail(item, 0, 1)
    finally:
        unswap(reader, saved)
    check("detail: one view", [plain(line) for line in shown], ["> q?", "", "a.", "https://a.example/x", "m, 7 ms"])
    check("it waited for its key", waited, True)


def _web_body():
    def event(text):
        return b"data: " + text + b"\n\n"

    return (
        event(b'{"type":"message_start","message":{"role":"assistant","content":[]}}')
        + event(b'{"type":"content_block_start","index":0,"content_block":{"type":"server_tool_use","id":"s1","name":"web_search","input":{}}}')
        + event(b'{"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{}"}}')
        + event(b'{"type":"content_block_start","index":1,"content_block":{"type":"web_search_tool_result","content":[{"encrypted_content":"' + b"A" * 9000 + b'"}]}}')
        + event(b'{"type":"content_block_start","index":2,"content_block":{"type":"text","text":""}}')
        + event(b'{"type":"content_block_delta","index":2,"delta":{"type":"citations_delta","citation":{"url":"https://www.news.example/a/1","title":"A"}}}')
        + event(b'{"type":"content_block_delta","index":2,"delta":{"type":"citations_delta","citation":{"url":"https://www.news.example/a/1","title":"A"}}}')
        + event(b'{"type":"content_block_delta","index":2,"delta":{"type":"text_delta","text":"It rained."}}')
        + event(b'{"type":"message_delta","delta":{"stop_reason":"end_turn"}}')
        + event(b'{"type":"message_stop"}')
    )


def test_web_search():
    req = ScriptedRequests([HttpResponse(200, _web_body()), HttpResponse(200, _web_body())])

    def run():
        ai._http_module = lambda: req
        ai._clock_synced = lambda: True
        ai._local_time = lambda: (2026, 3, 9, 1, 2, 3, 0, 0)
        ai.ask("rain?")
        check("off until asked for", "tools" in _sent(req)[2], False)
        ai.set_web(True)
        check("reply", ai.ask("rain?"), "It rained.")
        sent = _sent(req, 1)[2]
        check("the tool goes along", sent["tools"], [ai.WEB_TOOL])
        check("the date too", "Today is 2026-03-09." in sent["system"], True)
        check("the second turn is text only", [type(m["content"]) is str for m in sent["messages"]], [True] * 3)
        check("sources kept once", ai._LAST_RESPONSES[-1]["sources"], ["https://www.news.example/a/1"])

    saved = swap(ai, {"_clock_synced": None, "_local_time": None})
    try:
        out = [plain(line) for line in _with_ai({"key": "k"}, run)]
    finally:
        unswap(ai, saved)
    check("says it searches", "(searching the web ...)" in out, True)
    check("says where from", "From news.example" in out, True)


def test_chat_reads_back():
    import reader

    shown = []
    del ai._LAST_RESPONSES[:]
    ai._response_append("first?", "one", "m", 5)
    ai._response_append("second?", "two", "m", 5)
    asked = []
    saved = swap(reader, {"show_lines": lambda title, lines, keys, pos: shown.append((lines, pos))})
    saved_ai = swap(ai, {"ask": asked.append, "_load_config": lambda: {}})
    saved_pu = pu.print if hasattr(pu, "print") else None
    try:
        pu.print = ai.print = lambda *args, **kw: None
        keys_from(b"hi\x1b[A there\r\r")  # typed, up, typed on, sent; an empty line
        ai.chat()
    finally:
        pu._key_byte = REAL_KEY_BYTE
        del pu.print, ai.print
        if saved_pu:
            pu.print = saved_pu
        unswap(ai, saved_ai)
        unswap(reader, saved)
        del ai._LAST_RESPONSES[:]
    lines, pos = shown[0]
    check("from the last question", plain(lines[pos]), "> second?")
    check("all of it", [plain(line) for line in lines][:3], ["> first?", "", "one"])
    check("what was typed stays", asked, ["hi there"])


def test_network_errors_in_words():
    def run():
        ai._http_module = lambda: FailingRequests(OSError(110))
        check("no reply", ai.ask("hi"), None)
        raw = CutRaw(b'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"Hal"}}\n', OSError(104))
        check("text before the cut", ai._sse_text(raw, lambda t: None), "Hal")

    out = _with_ai({"key": "k"}, run)
    check("request error", "Err: timed out" in out, True)
    check("stream cut", "Cut: connection reset" in out, True)


def test_launcher_hint():
    import menu

    config = [None]
    saved = swap(menu, {"_load_json": lambda name: config[0] if name == "ai_config.json" else None})
    try:
        got = []
        for value in (None, {"key": "k"}, {"key": "k", "model": "claude-sonnet-5-6"}, {"endpoint": "http://x", "endpoint_model": "qwen"}, {"endpoint": "http://x"}):
            config[0] = value
            got.append(menu._hint_ai())
    finally:
        unswap(menu, saved)
    check("hints", got, ["", "opus-5-6", "sonnet-5-6", "qwen", "local"])


run(globals())
