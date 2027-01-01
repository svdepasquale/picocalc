import gc

from pico_utils import clean as _clean, clip as _clip, poll_key as _poll_key
from pico_utils import clock_synced as _clock_synced, local_time as _local_time
from pico_utils import read_line as _read_line
from pico_utils import paged_print as _paged_print
from pico_utils import paged_lines as _paged_lines, wrap_text as _wrap_text
from pico_utils import preview_print as _preview_print
from pico_utils import browse_items as _browse_items
from pico_utils import load_json, save_json, http_module as _http_module, check_wifi
from pico_utils import http_request as _http_request, net_error as _net_error
from pico_utils import ticks_ms as _ticks_ms, ticks_diff as _ticks_diff
from pico_utils import screen_header as _screen_header, clear_screen as _clear_screen
from pico_utils import DISPLAY_WIDTH, PAGE_LINES, footer as _footer
from pico_utils import paint as _paint, GREY, BCYAN

try:
    import ujson as json
except ImportError:
    import json


CONFIG_FILE = "ai_config.json"
# Claude through Anthropic's Messages API: the Anthropic key goes to this URL
# and nowhere else. set_endpoint() points the chat at an OpenAI-compatible
# server instead (a local llama-server, LM Studio, OpenRouter), with its own key.
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
# When Claude's safety classifiers decline a request, another model answers it
# on the same stream. A beta: if the API stops taking the header, ask() asks
# again without it, and leaves it out until the module is loaded again.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MODEL = "claude-opus-5-6"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_EFFORT = "low"  # a chat: quick first words, short thinking
DEFAULT_SYSTEM_PROMPT = (
    "Reply in plain text, without markdown, tables or emoji, in at most 120 words"
    " unless asked for more: it is read on a 52-column handheld screen."
)
MAX_SYSTEM_CHARS = 220
# Claude searches the web by itself when a question needs it (set_web). The
# basic tool: the newer one filters pages with code, more than a chat needs.
WEB_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 2}
WEB_PROMPT = " Search the web only when the answer depends on recent or changing facts."
MAX_SOURCES = 3
MAX_PROMPT_CHARS = 480
MAX_OUTPUT_CHARS = 1400
MAX_TOKENS = 1500  # an OpenAI-compatible server's replies
# per read: a non-streamed reply sends nothing until generation ends
AI_TIMEOUT = 60
# Claude's max_tokens and wait per read (s), by effort. Thinking counts toward
# max_tokens, and the stream says nothing while Claude thinks: measured
# 2026-12-11 on Opus 5.5, 17-352 thinking tokens for a ~110-word reply at low,
# 535 at high with 4.7 s without a byte. The text is cut at MAX_OUTPUT_CHARS.
EFFORT_LIMITS = {
    "low": (3000, 60),
    "medium": (6000, 90),
    "high": (12000, 180),
    "xhigh": (24000, 300),
    "max": (32000, 300),
}
MAX_LINE_BYTES = 8192  # one streamed line: a longer one is skipped
MAX_STREAM_MS = 120000  # a reply that streams longer is stopped (or twice the wait)
KEY_POLL_MS = 50  # q/Esc while a reply streams
MODULE_VERSION = "2027-01-01.1"
MAX_HISTORY_MESSAGES = 6
_HISTORY = []
_MEMORY_ENABLED = True
_FALLBACKS = [True]  # False once the API refused the beta
_STOP = [None]  # why the last reply ended (Claude's stop_reason)
_FELL_TO = [None]  # the model the safety fallback switched to, if it did
_SOURCES = []  # the pages the last reply cites
MAX_VIEW_RESPONSES = 5
VIEW_PREVIEW_CHARS = 180
_LAST_RESPONSES = []
PRESET_PROMPTS = {
    "brief": "Reply very concise. Max 4 short bullet points. Plain text.",
    "teacher": "Explain step by step in simple language. Keep each line short.",
    "code": "Focus on practical code help. Use short snippets and concise notes.",
}
_STOP_NOTES = {
    "max_tokens": "(cut: token limit)",
    "refusal": "(declined by the safety filter)",
    "pause_turn": "(it stopped to think: ask it to go on)",
}


def _render_response_summary(item, pos, total):
    print("[{}/{}] {}".format(pos + 1, total, _clip(item.get("model", "?"), 24)))
    print("ms:", item.get("elapsed_ms", 0))
    print("Q:")
    _preview_print(_clip(item.get("prompt", ""), MAX_PROMPT_CHARS), max_lines=3)
    print("---")
    print("A:")
    _preview_print(_clip(item.get("answer", ""), VIEW_PREVIEW_CHARS), max_lines=4)


def _response_lines(item):
    # A question and its answer, as screen lines
    lines = []
    mark = "> "
    for line in _wrap_text(item.get("prompt", ""), DISPLAY_WIDTH - 2):
        lines.append(_paint(mark + line, BCYAN))
        mark = "  "
    lines.append("")
    lines.extend(_wrap_text(item.get("answer", "")))
    for url in item.get("sources") or ():
        lines.append(_paint(_clip(url, DISPLAY_WIDTH), GREY))
    return lines


def _render_response_detail(item, pos, total):
    import reader

    lines = _response_lines(item)
    lines.append(_paint("{}, {} ms".format(_clip(item.get("model", "?"), 24), item.get("elapsed_ms", 0)), GREY))
    reader.show_lines("Answer {}/{}".format(pos + 1, total), lines)
    return True


def _load_config():
    data = load_json(CONFIG_FILE)
    if isinstance(data, dict):
        return data
    return {}


def _save_config(config):
    print("Saving config...")
    result = save_json(CONFIG_FILE, config)
    if result:
        print("Saved.")
    else:
        print("Save failed.")
    return result


def _set_config_value(key, value, empty_message, saved_message, show_value=False):
    text = str(value).strip()
    if text == "":
        print(empty_message)
        return False
    config = _load_config()
    config[key] = text
    if not _save_config(config):
        return False
    if show_value:
        print(saved_message, text)
    else:
        print(saved_message)
    return True


def set_api_key(api_key):
    """The Anthropic API key (console: platform.claude.com)."""
    value = str(api_key).strip()
    if value == "":
        print("Empty key.")
        return False
    if not value.startswith("sk-ant-"):
        print("Note: Anthropic keys start with sk-ant-")
    config = _load_config()
    config["key"] = value
    if not _save_config(config):
        return False
    print("API key saved.")
    return True


def set_model(model):
    """The Claude model, e.g. 'claude-opus-5-6' (default) or 'claude-sonnet-5-6'."""
    return _set_config_value("model", model, "Empty model.", "Model:", show_value=True)


def set_effort(level):
    """How hard Claude thinks: low (default), medium, high, xhigh, max. Higher
    is slower and dearer: thinking is billed as output, and the first word
    waits for it (5 s at high on a maths question, measured; q stops a reply
    only once words arrive)."""
    value = str(level).strip().lower()
    if value not in EFFORTS:
        print("Effort:", ", ".join(EFFORTS))
        return False
    return _set_config_value("effort", value, "Empty effort.", "Effort:", show_value=True)


def set_system_prompt(text):
    if len(str(text).strip()) > MAX_SYSTEM_CHARS:
        print("Note: only the first {} chars are sent.".format(MAX_SYSTEM_CHARS))
    return _set_config_value("system_prompt", text, "Empty prompt.", "System prompt saved.")


def set_endpoint(url=None, key=None, model=None):
    """An OpenAI-compatible chat URL instead of Claude, e.g. a local
    llama-server or LM Studio:
    set_endpoint('http://192.168.1.20:8080/v1/chat/completions').
    key: that server's own API key, if it wants one (the Anthropic key only
    ever goes to Anthropic); model: the name that server wants, if any.
    No argument: back to Claude."""
    config = _load_config()
    value = str(url).strip() if url else ""
    if value and not (value.startswith("http://") or value.startswith("https://")):
        print("Invalid URL.")
        return False
    # a key and a model name belong to the URL they came with
    config.pop("endpoint_key", None)
    config.pop("endpoint_model", None)
    if value:
        config["endpoint"] = value
        if key:
            config["endpoint_key"] = str(key).strip()
        if model:
            config["endpoint_model"] = str(model).strip()
    elif "endpoint" in config:
        del config["endpoint"]
    if not _save_config(config):
        return False
    print("Endpoint:", _clip(value or "Claude", 44))
    return True


def set_stream(on=True):
    """Stream replies as they are generated (default on)."""
    config = _load_config()
    config["stream"] = bool(on)
    if not _save_config(config):
        return False
    print("Stream:", "on" if on else "off")
    return True


def set_web(on=True):
    """Let Claude search the web when a question needs it (default off; Tab
    in the chat): ~10 s and a cent a search, plus the pages it reads (~10,000
    tokens). The tool alone adds ~2,500 tokens to every question."""
    config = _load_config()
    config["web"] = bool(on)
    if not save_json(CONFIG_FILE, config):
        return False
    print("Web search:", "on" if on else "off")
    return True


def clear_system_prompt():
    config = _load_config()
    if "system_prompt" in config:
        del config["system_prompt"]
        if not _save_config(config):
            return False
    print("System prompt cleared.")
    return True


def presets():
    names = sorted(PRESET_PROMPTS.keys())
    print("Presets:", ", ".join(names))
    return names


def preset(name):
    key = str(name).strip().lower()
    if key not in PRESET_PROMPTS:
        print("Unknown preset.")
        presets()
        return False
    return set_system_prompt(PRESET_PROMPTS[key])


def p(name):
    return preset(name)


def show_config():
    config = _load_config()
    endpoint = config.get("endpoint")
    if endpoint:
        model = config.get("endpoint_model") or "default"
        has_key = bool(config.get("endpoint_key"))
    else:
        model = config.get("model") or DEFAULT_MODEL
        has_key = bool(config.get("key"))
    effort = config.get("effort") or DEFAULT_EFFORT
    has_system = bool(config.get("system_prompt"))
    stream = config.get("stream", True)
    print("Model:", model)
    if not endpoint:
        print("Effort:", effort)
    print("Key:", has_key)
    print("System:", has_system)
    print("Endpoint:", _clip(endpoint or "Claude", 44))
    print("Stream:", stream)
    if not endpoint:
        print("Web search:", bool(config.get("web")))
    return {
        "model": model,
        "effort": effort,
        "has_key": has_key,
        "has_system": has_system,
        "endpoint": endpoint or ANTHROPIC_URL,
        "stream": stream,
    }


def _extract_text(response_json):
    if not isinstance(response_json, dict):
        return None

    content = response_json.get("content")
    if isinstance(content, list):  # Claude: blocks, the text ones are the reply
        stop = response_json.get("stop_reason")
        _STOP[0] = stop if isinstance(stop, str) else None
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts) if parts else None

    choices = response_json.get("choices")
    if not isinstance(choices, list) or not choices:
        return None

    first = choices[0]
    if not isinstance(first, dict):
        return None

    message = first.get("message")
    if not isinstance(message, dict):
        return None

    content = message.get("content")
    if content is None:
        return None

    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        if parts:
            return "\n".join(parts)

    return str(content)


def busy():
    """True with a conversation under way: the launcher unloads it last."""
    return bool(_HISTORY)


def _history_append(role, content):
    _HISTORY.append({"role": role, "content": content})
    while len(_HISTORY) > MAX_HISTORY_MESSAGES:
        del _HISTORY[0]


def _response_append(prompt_text, answer_text, model_name, elapsed_ms, sources=()):
    _LAST_RESPONSES.append(
        {
            "prompt": _clip(prompt_text, MAX_PROMPT_CHARS),
            "answer": _clip(answer_text, MAX_OUTPUT_CHARS),
            "model": str(model_name),
            "elapsed_ms": int(elapsed_ms),
            "sources": sources,
        }
    )
    while len(_LAST_RESPONSES) > MAX_VIEW_RESPONSES:
        del _LAST_RESPONSES[0]


def mem_clear():
    _HISTORY[:] = []
    print("Memory cleared.")
    return True


def mem_on():
    global _MEMORY_ENABLED
    _MEMORY_ENABLED = True
    print("Memory: on")
    return True


def mem_off():
    global _MEMORY_ENABLED
    _MEMORY_ENABLED = False
    print("Memory: off")
    return True


def mem_status():
    info = {"enabled": _MEMORY_ENABLED, "messages": len(_HISTORY), "max": MAX_HISTORY_MESSAGES}
    print("Mem:", info["enabled"], "msgs:", info["messages"], "/", info["max"])
    return info


def responses():
    if not _LAST_RESPONSES:
        print("No cached responses.")
        return []

    print("Responses:")
    total = len(_LAST_RESPONSES)
    lines = []
    for index, item in enumerate(_LAST_RESPONSES, start=1):
        lines.append("{}: {} ({}ms)".format(index, _clip(item.get("model", "?"), 24), item.get("elapsed_ms", 0)))
        lines.append("   Q: {}".format(_clip(item.get("prompt", ""), 44)))
        lines.append("   A: {}".format(_clip(item.get("answer", ""), 44)))
    lines.append("Cached: {} / {}".format(total, MAX_VIEW_RESPONSES))
    _paged_lines(lines)
    return _LAST_RESPONSES


def resp_clear():
    _LAST_RESPONSES[:] = []
    gc.collect()
    print("Responses cleared.")
    return True


def view(index=1):
    if not _LAST_RESPONSES:
        print("No cached responses. Run ask()/chat().")
        return None
    return _browse_items(
        "AI Responses",
        _LAST_RESPONSES,
        index,
        _render_response_summary,
        _render_response_detail,
    )


def _iter_lines(raw):
    # Lines from a response body read in small chunks (no whole-body buffer).
    # A line over MAX_LINE_BYTES is skipped as it comes: a web search's
    # results are one of ~19 KB, of no use here, and a body with no newline
    # grew until MemoryError. 64 bytes a read: a socket read waits for its
    # whole buffer. A read that ends no line yields b"", so the reader's
    # q/Esc and time checks run between reads, not only between lines.
    buf = bytearray(64)
    view = memoryview(buf)
    pending = bytearray()
    skipping = False
    while True:
        n = raw.readinto(buf)
        if not n:
            break
        start = 0
        if skipping:
            start = buf.find(b"\n", 0, n) + 1
            if not start:
                yield b""
                continue
            skipping = False
        pending.extend(view[start:n])
        start = 0
        while True:
            nl = pending.find(b"\n", start)
            if nl < 0:
                break
            yield bytes(pending[start:nl])
            start = nl + 1
        if start:
            pending = pending[start:]
        elif len(pending) > MAX_LINE_BYTES:
            pending = bytearray()
            skipping = True
        else:
            yield b""
    if pending:
        yield bytes(pending)


def _delta_text(event):
    # The text in one streamed event: Claude's text_delta, or an
    # OpenAI-compatible server's choices[0].delta.content
    delta = event.get("delta")
    if isinstance(delta, dict) and delta.get("type") == "text_delta":
        text = delta.get("text")
        return text if isinstance(text, str) else None
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    delta = first.get("delta")
    if isinstance(delta, dict) and isinstance(delta.get("content"), str):
        return delta["content"]
    return None


def _cite(citation):
    # One page a reply cites, for the line under it
    url = citation.get("url") if isinstance(citation, dict) else None
    if isinstance(url, str) and len(_SOURCES) < MAX_SOURCES:
        url = _clip(_clean(url), 160)
        if url not in _SOURCES:
            _SOURCES.append(url)


def _host(url):
    # "https://www.example.com/a/b" -> "example.com"
    host = url.split("://", 1)[-1].split("/", 1)[0]
    return host[4:] if host.startswith("www.") else host


def _note_event(event, kind, emit):
    # Claude's events around the text: True when the reply is over
    if kind == "message_stop":
        return True
    if kind == "content_block_delta":
        delta = event.get("delta")
        if isinstance(delta, dict) and delta.get("type") == "citations_delta":
            _cite(delta.get("citation"))
        return False
    if kind == "message_delta":
        delta = event.get("delta")
        if isinstance(delta, dict) and isinstance(delta.get("stop_reason"), str):
            _STOP[0] = delta["stop_reason"]
    elif kind == "content_block_start":
        block = event.get("content_block")
        if isinstance(block, dict) and block.get("type") == "server_tool_use":
            emit("\n")
            print(_paint("(searching the web ...)", GREY))
        elif isinstance(block, dict) and block.get("type") == "fallback":
            # the safety filter declined: another model goes on from here
            to = block.get("to")
            name = to.get("model") if isinstance(to, dict) else None
            _FELL_TO[0] = name if isinstance(name, str) else None
            emit("\n")
            print(_paint("(answered by " + _clip(_clean(str(name or "another model")), 30) + ")", GREY))
    return False


def _error_text(err):
    if isinstance(err, dict):
        err = err.get("message", str(err))
    return _clip(_clean(str(err)), 80)  # the server's words


class _StreamPrinter:
    # Prints streamed text with word wrap: a word is held until it ends.
    # Spaces that open a line are kept (code indentation, as wrap_text does
    # up to half the width); other runs of spaces print as one.
    def __init__(self, width=DISPLAY_WIDTH, out=None):
        self.width = width
        self.out = out or (lambda text: print(text, end=""))
        self.col = 0
        self.word = ""
        self.space = False
        self.lead = True  # nothing but spaces on this line yet

    def __call__(self, text):
        for ch in text:
            if ch == "\n":
                self._flush()
                self.out("\n")
                self.col = 0
                self.space = False
                self.lead = True
            elif ch == " ":
                if self.lead:
                    if self.col < self.width // 2:
                        self.out(" ")
                        self.col += 1
                else:
                    self._flush()
                    self.space = self.col > 0
            else:
                self.lead = False
                self.word += ch
                if len(self.word) >= self.width:
                    self._flush()

    def _flush(self):
        word = self.word
        if not word:
            return
        self.word = ""
        gap = 1 if self.space else 0
        if self.col + gap + len(word) > self.width:
            self.out("\n")
            self.col = 0
        elif gap:
            self.out(" ")
            self.col += 1
        self.out(word)
        self.col += len(word)
        self.space = False

    def close(self):
        self._flush()
        if self.col:
            self.out("\n")
            self.col = 0
            self.lead = True


def _sse_text(raw, emit, limit_ms=MAX_STREAM_MS):
    # Server-sent events -> reply text, emitted as it arrives: Claude's
    # (typed events, text in content_block_delta) or an OpenAI-compatible
    # server's (choices, then [DONE]). q/Esc stops it (the device keyboard's
    # Ctrl+C acts only while stdin is read), and so does a stream that goes
    # on too long (keep-alives).
    parts = []
    size = 0
    _STOP[0] = None
    _SOURCES[:] = []
    started = polled = _ticks_ms()
    try:
        for line in _iter_lines(raw):
            now = _ticks_ms()
            if _ticks_diff(now, polled) >= KEY_POLL_MS:
                polled = now
                if _poll_key() in ("q", "Q", "esc"):
                    emit("\n")
                    print(_paint("(stopped)", GREY))
                    break
                if _ticks_diff(now, started) > limit_ms:
                    emit("\n")
                    print(_paint("(too long: stopped)", GREY))
                    break
            line = line.strip()
            if not line.startswith(b"data:"):
                continue  # blank separators, "event:" lines, ": keep-alive" comments
            data = line[5:].strip()
            if data == b"[DONE]":
                break
            try:
                event = json.loads(data)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if "error" in event:
                emit("\n")
                print("Err:", _error_text(event["error"]))
                break
            delta = _delta_text(event)
            if delta is None:
                kind = event.get("type")
                if kind and _note_event(event, kind, emit):
                    break
                continue
            if delta:
                # an ESC in a reply would drive the terminal; and the printer
                # counts columns: … and € are drawn as three, a tab as a stop
                delta = _clean(delta).replace("\t", "    ").replace("…", "...").replace("€", "EUR")
                emit(delta)
                parts.append(delta)
                size += len(delta)
                if size >= MAX_OUTPUT_CHARS:
                    emit("\n")
                    print(_paint("(cut: too long)", GREY))
                    break
    except (OSError, ValueError) as error:
        emit("\n")
        print("Cut:", _net_error(error))
    return "".join(parts)


def _event_stream(response):
    # The reply streams only if the server said so: one that ignores
    # "stream": true answers plain JSON, whose text the stream reader threw
    # away ("No text in response"). No type given: as asked.
    headers = getattr(response, "headers", None) or {}
    for name in headers:
        if name.lower() == "content-type":
            return "event-stream" in str(headers[name]).lower()
    return True


def _error_body(response):
    try:
        body = response.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _about_fallbacks(body):
    # A 400 about the fallback beta: the API no longer takes it
    err = body.get("error") if isinstance(body, dict) else None
    message = str(err.get("message", "") if isinstance(err, dict) else err).lower()
    return "fallback" in message or "beta" in message


def _request(config, model, max_tokens, temperature, messages, system_prompt, stream):
    # (url, headers, payload, model name) for Claude or a custom endpoint
    endpoint = config.get("endpoint")
    if endpoint:
        # an OpenAI-compatible server: its own key, if any, never Anthropic's
        # (a LAN server gets it in clear over http)
        name = model or config.get("endpoint_model") or "default"
        if system_prompt:
            messages = [{"role": "system", "content": system_prompt}] + messages
        payload = {
            "model": name,
            "messages": messages,
            "max_tokens": int(max_tokens),
            "temperature": 0.2 if temperature is None else float(temperature),
        }
        headers = {"Content-Type": "application/json"}
        key = config.get("endpoint_key", "")
        if key:
            headers["Authorization"] = "Bearer " + key
    else:
        # Claude: no temperature (API 2026-10-21 refuses it); thinking is
        # always on, effort sets how much
        endpoint = ANTHROPIC_URL
        name = model or config.get("model") or DEFAULT_MODEL
        payload = {
            "model": name,
            "max_tokens": int(max_tokens),
            "messages": messages,
            "output_config": {"effort": config.get("effort") or DEFAULT_EFFORT},
        }
        web = stream and bool(config.get("web"))
        if web:
            payload["tools"] = [WEB_TOOL]
        if _clock_synced():
            t = _local_time()
            system_prompt += " Today is {}-{:02d}-{:02d}.".format(t[0], t[1], t[2])
        if web:
            system_prompt += WEB_PROMPT
        if system_prompt:
            payload["system"] = system_prompt
        headers = {
            "Content-Type": "application/json",
            "x-api-key": config.get("key", ""),
            "anthropic-version": ANTHROPIC_VERSION,
        }
        if _FALLBACKS[0]:
            payload["fallbacks"] = "default"
            headers["anthropic-beta"] = FALLBACK_BETA
    if stream:
        payload["stream"] = True
    return endpoint, headers, payload, name


def ask(prompt, model=None, max_tokens=None, temperature=None, use_memory=None):
    requests = _http_module()
    if requests is None:
        return None

    if not check_wifi():
        return None

    config = _load_config()
    if not config.get("endpoint") and not config.get("key"):
        print("No API key. Use set_api_key(...)")
        return None
    stream = bool(config.get("stream", True))
    system_prompt = _clip(config.get("system_prompt", DEFAULT_SYSTEM_PROMPT), MAX_SYSTEM_CHARS)

    prompt_text = _clip(str(prompt).strip(), MAX_PROMPT_CHARS)
    if prompt_text == "":
        print("Empty prompt.")
        return None

    use_mem = _MEMORY_ENABLED if use_memory is None else bool(use_memory)
    if config.get("endpoint"):
        limit, wait = MAX_TOKENS, AI_TIMEOUT
    else:
        limit, wait = EFFORT_LIMITS.get(config.get("effort") or DEFAULT_EFFORT, EFFORT_LIMITS[DEFAULT_EFFORT])
    if max_tokens is None:
        max_tokens = limit

    messages = []
    if use_mem and _HISTORY:
        for item in _HISTORY:
            messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": prompt_text})

    url, headers, payload, selected_model = _request(
        config, model, max_tokens, temperature, messages, system_prompt, stream
    )
    print(_paint(selected_model.split("/")[-1] + " ...", GREY))
    start_ms = _ticks_ms()
    _STOP[0] = _FELL_TO[0] = None
    _SOURCES[:] = []

    response = None
    text = None
    try:
        while True:
            # bytes: requests sends len(data) as Content-Length, and
            # MicroPython's json writes accents as raw UTF-8 (a str counts
            # them as one each)
            response = _http_request(
                requests,
                "POST",
                url,
                timeout=wait,
                headers=headers,
                data=json.dumps(payload).encode(),
            )
            status = response.status_code
            if status == 200:
                break
            body = _error_body(response)
            if status == 400 and "fallbacks" in payload and _about_fallbacks(body):
                # the beta is gone: once more without it, and from now on
                _FALLBACKS[0] = False
                del payload["fallbacks"]
                del headers["anthropic-beta"]
                response.close()
                response = None
                continue
            print("HTTP:", status)
            if isinstance(body, dict) and "error" in body:
                print("Err:", _error_text(body["error"]))
            else:
                print("Bad response")
            return None
        if stream and _event_stream(response):
            printer = _StreamPrinter()
            text = _sse_text(response.raw, printer, max(MAX_STREAM_MS, 2000 * wait))
            printer.close()
        else:
            try:
                body = response.json()
            except Exception:
                body = None
            if body is None:
                print("Invalid JSON response")
                return None
            text = _extract_text(body)
            del body
            if text is not None:
                text = _clip(_clean(text), MAX_OUTPUT_CHARS)
                _paged_print(text)
    except Exception as error:
        print("Err:", _net_error(error))
        return None
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    note = _STOP_NOTES.get(_STOP[0])
    if note:
        print(_paint(note, GREY))
    if _STOP[0] == "refusal":
        return None  # a declined reply is not an answer: not kept, not remembered

    if not text:
        print("No text in response")
        return None

    elapsed_ms = _ticks_diff(_ticks_ms(), start_ms)
    if _SOURCES:
        print(_paint(_clip("From " + ", ".join([_host(url) for url in _SOURCES]), DISPLAY_WIDTH), GREY))
    print(_paint("{} s".format((elapsed_ms + 500) // 1000), GREY))

    _response_append(prompt_text, text, _FELL_TO[0] or selected_model, elapsed_ms, list(_SOURCES))

    if use_mem:
        _history_append("user", prompt_text)
        _history_append("assistant", text)

    gc.collect()
    return text


def _model_name():
    config = _load_config()
    if config.get("endpoint"):
        return _clip(_clean(str(config.get("endpoint_model") or "server")), 18)
    name = str(config.get("model") or DEFAULT_MODEL)
    return _clip(name[7:] if name.startswith("claude-") else name, 18)


_CHAT_KEYS = (("Enter", "send"), ("\u2191", "read back"), ("Tab", "web"), ("Esc", "back"))


def _can_search(config):
    # Web search is Claude's, and only in a streamed answer
    return not config.get("endpoint") and bool(config.get("stream", True))


def _chat_screen():
    # The header, the keys and the end of the conversation so far
    config = _load_config()
    note = _model_name()
    if _can_search(config) and config.get("web"):
        note += " + web"
    _screen_header("AI chat", True, note)
    _footer(_CHAT_KEYS if _can_search(config) else _CHAT_KEYS[:2] + _CHAT_KEYS[3:])
    if not _LAST_RESPONSES:
        print(_paint("Type a question; q stops a reply. An empty line", GREY))
        print(_paint("or Esc goes back.", GREY))
        print("")
        return
    for line in _response_lines(_LAST_RESPONSES[-1])[-(PAGE_LINES - 4) :]:
        print(line)
    print("")


def _read_back():
    # The whole conversation, from the last question
    import reader

    lines = []
    last = 0
    for item in _LAST_RESPONSES:
        if lines:
            lines.append("")
        last = len(lines)
        lines.extend(_response_lines(item))
    reader.show_lines("AI chat", lines, (), last)


def chat(with_view=False):
    _chat_screen()
    text = ""
    try:
        while True:
            prompt = _read_line(_paint("> ", BCYAN), None, MAX_PROMPT_CHARS, text, ("up", "pgup", "tab"))
            if type(prompt) is tuple:
                key, text = prompt
                if key == "tab":
                    config = _load_config()
                    if _can_search(config):
                        config["web"] = not config.get("web")
                        save_json(CONFIG_FILE, config)
                elif _LAST_RESPONSES:
                    _read_back()
                _chat_screen()
                continue
            text = ""
            prompt = (prompt or "").strip()
            if prompt == "" or prompt in ("q", "quit", "exit"):
                break

            ask(prompt)
            if with_view and _LAST_RESPONSES:
                view(len(_LAST_RESPONSES))
    except KeyboardInterrupt:
        pass
    finally:
        _clear_screen()


def chat_view():
    return chat(with_view=True)


def ver():
    print("ai_chat:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- AI chat (Claude) --")
    print("ask(prompt)   Send a question")
    print("chat()        Interactive chat")
    print("chat_view()   Chat + viewer")
    print("view(#)/v(#)  Browse responses")
    print("responses()   List cached")
    print("resp_clear()  Clear cache")
    print("set_api_key() Anthropic key")
    print("set_model()   Claude model")
    print("set_effort(e) low ... max")
    print("set_system_prompt() Set prompt")
    print("clear_system_prompt() Reset")
    print("presets()     List presets")
    print("preset(name)  Apply preset")
    print("mem_on/off()  Toggle memory")
    print("mem_status()  Show memory info")
    print("mem_clear()   Clear memory")
    print("show_config() Show settings")
    print("set_endpoint(url,key,model) Local AI")
    print("set_stream(b) Stream replies")
    print("set_web(b)    Web search")
    print("tip: import ai_chat as ai")


def h():
    return help()


def v(index=1):
    return view(index)
