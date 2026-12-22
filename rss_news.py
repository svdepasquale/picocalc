import gc
import os
import time

from pico_utils import clean as _clean, clip as _clip
from pico_utils import paged_lines as _paged_lines
from pico_utils import preview_print as _preview_print
from pico_utils import browse_items as _browse_items
from pico_utils import load_json, save_json, http_module as _http_module, check_wifi
from pico_utils import http_request as _http_request, wrap_text as _wrap_text
from pico_utils import net_error as _net_error
from pico_utils import ticks_ms as _ticks_ms, ticks_diff as _ticks_diff
from pico_utils import poll_key as _poll_key
from pico_utils import screen_header as _screen_header
from pico_utils import pick as _pick, wait_key as _wait_key, wifi_connected as _wifi_connected
from pico_utils import clock_synced as _clock_synced
from pico_utils import DISPLAY_WIDTH
from pico_utils import drawn as _drawn, headline as _headline
from pico_utils import paint as _paint, BCYAN, BWHITE, BYELLOW, GREY

try:
    import ujson as json
except ImportError:
    import json


CONFIG_FILE = "rss_feeds.json"
MF_CONFIG_FILE = "miniflux_config.json"
MF_LIMIT = 3
MF_MAX_BYTES = 49152
MF_MIN_BYTES = 16384  # retry size when no 48 KB block is free
MF_CONTENT_CHARS = 6000  # of an entry's HTML, cleaned for its summary
MAX_XML_BYTES = 26000
MIN_XML_BYTES = 16384  # retry size when no 26 KB block is free
MAX_TITLE_CHARS = 140
MAX_SUMMARY_CHARS = 480
DEFAULT_PREVIEW_CHARS = 110
DEFAULT_ITEMS_PER_FEED = 2
MAX_FEEDS = 12
MODULE_VERSION = "2026-12-22.1"

DEFAULT_FEEDS = [
    {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
    {"name": "ANSA", "url": "https://www.ansa.it/sito/notizie/topnews/topnews_rss.xml"},
    {"name": "Al Jazeera", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
]

_LAST_ITEMS = []
# Named entities decoded in feed text (others stay as written). Signs the
# screen font lacks are written in ASCII; letters it lacks fold on screen.
_ENTITIES = {
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
    "nbsp": " ",
    "hellip": "...",
    "lsquo": "'",
    "rsquo": "'",
    "ldquo": '"',
    "rdquo": '"',
    "ndash": "-",
    "mdash": "-",
    "laquo": "\xab",
    "raquo": "\xbb",
    "deg": "\xb0",
    "middot": "\xb7",
    "euro": "EUR",
    "copy": "(c)",
    "reg": "(R)",
    "times": "x",
    "agrave": "\xe0",
    "egrave": "\xe8",
    "eacute": "\xe9",
    "igrave": "\xec",
    "ograve": "\xf2",
    "ugrave": "\xf9",
    "Agrave": "\xc0",
    "Egrave": "\xc8",
    "Eacute": "\xc9",
    "Igrave": "\xcc",
    "Ograve": "\xd2",
    "Ugrave": "\xd9",
}


def _resolve_cached_item(index):
    try:
        pos = int(index) - 1
    except Exception:
        print("Invalid index.")
        return None, None
    if pos < 0 or pos >= len(_LAST_ITEMS):
        print("Out of range.")
        return None, None
    return _LAST_ITEMS[pos], pos


def _short_date(date):
    # Without the time zone, which the 30-column cut split ("08:15:00 +020"):
    # "Sat, 04 Oct 2026 08:15:00 +0200" -> "Sat, 04 Oct 2026 08:15:00";
    # Atom's "2026-10-04T08:15:00+02:00" -> "2026-10-04 08:15", as Miniflux.
    if date[10:11] == "T":
        return date[:16].replace("T", " ")
    parts = date.split(" ")
    if len(parts) > 2 and ":" in parts[-2]:
        return " ".join(parts[:-1])
    return date


def _render_news_summary(item, pos, total, preview_chars=DEFAULT_PREVIEW_CHARS):
    date = _short_date(item.get("date", ""))
    print(_paint(_clip(item.get("source", "?"), 18), BCYAN) + "  " + _paint(_clip(date, 30), GREY))
    print("")
    _headline(_clip(item.get("title") or "(no title)", MAX_TITLE_CHARS))
    print("")
    preview = _clip(item.get("summary", ""), preview_chars)
    if preview:
        _preview_print(preview, max_lines=4 if _drawn() is None else 10)
    else:
        print("(no preview)")


def _render_news_detail(item, pos, total):
    import reader

    lines = [_paint(_clip(item.get("source", "?"), 40), BCYAN)]
    if item.get("date"):
        lines.append(_paint(_clip(_short_date(item["date"]), 40), GREY))
    lines.append("")
    lines.extend([_paint(line, BWHITE) for line in _wrap_text(item.get("title") or "(no title)")])

    summary = item.get("summary", "")
    if summary:
        lines.append("")
        lines.extend(_wrap_text(summary))

    link = item.get("link", "")
    if link:
        lines.append("")
        lines.extend([_paint(line, GREY) for line in _wrap_text(link)])
    title = "Article {}/{}".format(pos + 1, total)
    keys = (("f", "full text"),) if item.get("mf_id") else ()
    at = 0
    while True:
        key, at = reader.show_lines(title, lines, keys, at)
        if key != "f":
            return True
        _screen_header(title)
        full = _mf_article(item["mf_id"])
        if full is None:
            _wait_key()
        else:
            reader.show_lines(_clip(item.get("title") or title, DISPLAY_WIDTH), full)
            del full


def _load_config():
    data = load_json(CONFIG_FILE)
    if isinstance(data, dict):
        return data
    return {}


def _save_config(config):
    return save_json(CONFIG_FILE, config)


def _decode_entities(text):
    # "&amp;" first, as before: escaped HTML writes its own entities as
    # "&amp;#39;". Then one pass over the pieces after each "&": the old
    # loop indexed the str per character, and on MicroPython every index
    # rescans a str from its start.
    parts = iter(text.replace("&amp;", "&").split("&"))
    out = [next(parts)]
    for part in parts:
        semi = part.find(";", 1, 10)
        rep = None
        if semi > 0:
            name = part[:semi]
            rep = _ENTITIES.get(name)
            if rep is None and name[0] == "#":
                try:
                    if name[1] in "xX":
                        code = int(name[2:], 16)
                    else:
                        code = int(name[1:])
                except (ValueError, IndexError):
                    code = 0
                if code <= 0:
                    pass  # not an entity (&#; &#abc; &#0;): kept as written
                elif code < 32 or 0x7F <= code <= 0x9F:
                    # a control character (&#27; is ESC): never on screen
                    rep = " " if code in (9, 10, 13) else ""
                elif code < 0x110000:
                    rep = chr(code)
        if rep is None:
            out.append("&")
            out.append(part)
        else:
            out.append(rep)
            out.append(part[semi + 1 :])
    return "".join(out)


def _strip_tags(text):
    # Each tag becomes a space ("</p><p>", "<br/>" end words; _clean_text
    # collapses the doubles). Works on the pieces between "<"s: a find()
    # from a position in a long str rescans it from its start on MicroPython.
    if "<" not in text:
        return text
    parts = iter(text.split("<"))
    out = [next(parts)]
    tag = None  # pieces of a tag with a "<" inside (an attribute), to its ">"
    for part in parts:
        if tag is None:
            nxt = part[:1]
            if not (nxt.isalpha() or nxt in ("/", "!", "?")):
                # a bare "<" in text (e.g. "a < b") is not a tag
                out.append("<")
                out.append(part)
                continue
            tag = []
        gt = part.find(">")
        if gt < 0:
            tag.append(part)
            continue
        tag = None
        out.append(" ")
        out.append(part[gt + 1 :])
    if tag:
        out.append("<" + "<".join(tag))  # unterminated: text, not a tag
    return "".join(out)


def _clean_text(text, limit=MAX_SUMMARY_CHARS, html=True):
    # html=False for titles, which are plain text: entities decoded, angle
    # brackets kept (the strips took "<T>" from "Option&lt;T&gt;" and "<u8>"
    # from a CDATA "Vec<u8>")
    value = text if isinstance(text, str) else str(text)  # str() copies a str

    if "<![CDATA[" in value:
        value = value.replace("<![CDATA[", "")
        value = value.replace("]]>", "")

    if html:
        value = _strip_tags(value)
    if "&" in value:
        value = _decode_entities(value)
        if html and "<" in value:
            # entity-escaped HTML (Atom type="html", many RSS descriptions)
            value = _strip_tags(value)
    value = " ".join(value.split())  # newlines and tabs too
    # every title and summary passes here: a control character from the feed
    # (an ESC) would drive the screen terminal
    value = _clean(value)
    # one character each that the screen draws as three: wrap_text and the
    # limits must count three
    value = value.replace("…", "...").replace("€", "EUR")

    if limit and len(value) > limit:
        return value[:limit]
    return value


def _extract_first_tag(block, tag_names, block_lower=None):
    if isinstance(tag_names, str):
        tag_names = [tag_names]

    lower = block_lower if block_lower is not None else block.lower()
    for name in tag_names:
        tag = name.lower()

        open_tag = "<" + tag + ">"
        close_tag = "</" + tag + ">"
        start = lower.find(open_tag)
        if start >= 0:
            start += len(open_tag)
            end = lower.find(close_tag, start)
            if end > start:
                return block[start:end]

        open_prefix = "<" + tag + " "
        start = lower.find(open_prefix)
        if start >= 0:
            gt_pos = lower.find(">", start)
            if gt_pos >= 0:
                end = lower.find(close_tag, gt_pos + 1)
                if end > gt_pos:
                    return block[gt_pos + 1 : end]

    return ""


def _find_blocks(xml, tag_name, max_items):
    # Searches the feed text itself: item and entry tags are lowercase in any
    # valid feed, and a lower() copy of it cost 26 KB.
    blocks = []
    open_token = "<" + tag_name
    close_token = "</" + tag_name + ">"
    pos = 0

    while len(blocks) < max_items:
        start = xml.find(open_token, pos)
        if start < 0:
            break

        pos = start + len(open_token)
        after = xml[pos : pos + 1]
        if after != ">" and not after.isspace():
            continue  # "<items>" (RSS 1.0's list of links) is not an "<item>"

        gt_pos = xml.find(">", pos)
        if gt_pos < 0:
            break

        end = xml.find(close_token, gt_pos + 1)
        if end < 0:
            break

        blocks.append(xml[gt_pos + 1 : end])
        pos = end + len(close_token)

    return blocks


def _parse_feed(xml_text, max_items):
    items = []
    gc.collect()
    item_blocks = _find_blocks(xml_text, "item", max_items)
    mode = "rss"

    if not item_blocks:
        item_blocks = _find_blocks(xml_text, "entry", max_items)
        mode = "atom"

    for block in item_blocks:
        block_lower = block.lower()
        if mode == "rss":
            title = _extract_first_tag(block, ["title"], block_lower)
            summary = _extract_first_tag(block, ["description", "content:encoded", "summary"], block_lower)
            link = _extract_first_tag(block, ["link"], block_lower)
            date = _extract_first_tag(block, ["pubdate", "updated", "dc:date"], block_lower)
        else:
            title = _extract_first_tag(block, ["title"], block_lower)
            summary = _extract_first_tag(block, ["summary", "content"], block_lower)
            date = _extract_first_tag(block, ["updated", "published"], block_lower)
            link = _extract_first_tag(block, ["link"], block_lower)

            if link == "":
                link = _atom_link(block, block_lower)

        clean_title = _clean_text(title, MAX_TITLE_CHARS, html=False)
        clean_summary = _clean_text(summary, MAX_SUMMARY_CHARS)
        clean_link = _clean_text(link, 220)
        clean_date = _clean_text(date, 80)

        if clean_title == "" and clean_summary == "":
            continue

        items.append(
            {
                "title": clean_title,
                "summary": clean_summary,
                "link": clean_link,
                "date": clean_date,
            }
        )

    return items


def _normalize_url(url):
    value = str(url).strip()
    if value.startswith("http://") or value.startswith("https://"):
        return value
    return ""


def _normalize_name(name):
    return _clean_text(str(name), 28)


def _default_config():
    return {
        "feeds": [{"name": item["name"], "url": item["url"]} for item in DEFAULT_FEEDS],
        "preview_chars": DEFAULT_PREVIEW_CHARS,
        "items_per_feed": DEFAULT_ITEMS_PER_FEED,
    }


def _ensure_config():
    # the config with its values checked: in memory only (the callers save)
    config = _load_config()

    if not isinstance(config.get("feeds"), list) or not config.get("feeds"):
        config["feeds"] = [{"name": item["name"], "url": item["url"]} for item in DEFAULT_FEEDS]
    else:
        normalized = []
        seen_urls = set()
        for item in config["feeds"]:
            if not isinstance(item, dict):
                continue

            name = _normalize_name(item.get("name", ""))
            url = _normalize_url(item.get("url", ""))
            if name == "" or url == "":
                continue
            if url in seen_urls:
                continue

            seen_urls.add(url)
            normalized.append({"name": name, "url": url})
            if len(normalized) >= MAX_FEEDS:
                break

        if not normalized:
            normalized = [{"name": item["name"], "url": item["url"]} for item in DEFAULT_FEEDS]

        config["feeds"] = normalized

    if not isinstance(config.get("preview_chars"), int):
        config["preview_chars"] = DEFAULT_PREVIEW_CHARS

    if not isinstance(config.get("items_per_feed"), int):
        config["items_per_feed"] = DEFAULT_ITEMS_PER_FEED

    preview_value = max(48, min(320, int(config["preview_chars"])))
    items_value = max(1, min(4, int(config["items_per_feed"])))
    config["preview_chars"] = preview_value
    config["items_per_feed"] = items_value

    return config


def reset_feeds():
    config = _default_config()
    if not _save_config(config):
        return False  # save_json() said why
    print("Feeds reset.")
    return True


def feeds():
    config = _ensure_config()
    feed_list = config.get("feeds", [])

    if not feed_list:
        print("No feeds configured.")
        return []

    print("Feeds:")
    lines = []
    for index, item in enumerate(feed_list, start=1):
        name = _clean_text(item.get("name", "?"), 28)
        url = _clean_text(item.get("url", ""), 120)
        lines.append("{}: {}".format(index, name))
        lines.append("   {}".format(_clip(url, DISPLAY_WIDTH - 3)))

    _paged_lines(lines)
    return feed_list


def add_feed(name, url):
    feed_name = _normalize_name(name)
    feed_url = _normalize_url(url)

    if feed_name == "":
        print("Empty name.")
        return False
    if feed_url == "":
        print("Invalid URL.")
        return False

    config = _ensure_config()
    feed_list = config.get("feeds", [])

    for item in feed_list:
        if item.get("url", "") == feed_url:
            print("Feed URL already exists.")
            return False

    if len(feed_list) >= MAX_FEEDS:
        print("Feed limit:", MAX_FEEDS)
        return False

    feed_list.append({"name": feed_name, "url": feed_url})
    config["feeds"] = feed_list
    if not _save_config(config):
        return False
    print("Added:", feed_name)
    return True


def rm_feed(index_or_name):
    config = _ensure_config()
    feed_list = config.get("feeds", [])
    if not feed_list:
        print("No feeds.")
        return False

    removed = None

    try:
        idx = int(index_or_name) - 1
    except Exception:
        idx = None

    if idx is not None and 0 <= idx < len(feed_list):
        removed = feed_list.pop(idx)
    else:
        key = str(index_or_name).strip().lower()
        for pos, item in enumerate(feed_list):
            if str(item.get("name", "")).lower() == key:
                removed = feed_list.pop(pos)
                break

    if removed is None:
        print("Feed not found.")
        return False

    config["feeds"] = feed_list
    if not _save_config(config):
        return False
    print("Removed:", removed.get("name", "?"))
    return True


def set_preview(chars):
    try:
        value = int(chars)
    except Exception:
        print("Invalid number.")
        return False

    value = max(48, min(320, value))
    config = _ensure_config()
    config["preview_chars"] = value
    if not _save_config(config):
        return False
    print("Preview chars:", value)
    return value


def set_items_per_feed(count):
    try:
        value = int(count)
    except Exception:
        print("Invalid number.")
        return False

    value = max(1, min(4, value))
    config = _ensure_config()
    config["items_per_feed"] = value
    if not _save_config(config):
        return False
    print("Items/feed:", value)
    return value


def _buffer(limit):
    # Allocated before the request: on a fragmented heap the MemoryError then
    # costs nothing, where after it the request (a TLS handshake) was wasted.
    gc.collect()  # one contiguous block: compact the heap first
    return bytearray(limit)


def _read_capped(response, buf):
    # At most len(buf) bytes straight from the socket: response.text would
    # buffer the whole body (130 KB for some feeds) before truncating.
    limit = len(buf)
    view = memoryview(buf)
    got = 0
    while got < limit:
        n = response.raw.readinto(view[got:])
        if not n:
            break
        got += n
    return buf, got


def _keep_utf8(buf, got):
    # A body that does not decode as a whole: keep every well-formed UTF-8
    # sequence (RFC 3629) and turn every other byte into '?', so one stray
    # Windows-1252 byte does not cost the whole feed its accents. A sequence
    # cut by the cap is not kept, its bytes are checked again one by one.
    i = 0
    while i < got:
        b = buf[i]
        if b < 0x80:
            i += 1
            continue
        if 0xC2 <= b <= 0xDF:
            n, lo, hi = 1, 0x80, 0xBF
        elif 0xE0 <= b <= 0xEF:
            n = 2
            if b == 0xE0:  # overlong forms
                lo, hi = 0xA0, 0xBF
            elif b == 0xED:  # surrogates
                lo, hi = 0x80, 0x9F
            else:
                lo, hi = 0x80, 0xBF
        elif b == 0xF0:
            n, lo, hi = 3, 0x90, 0xBF
        elif 0xF1 <= b <= 0xF4:
            n, lo, hi = 3, 0x80, (0x8F if b == 0xF4 else 0xBF)  # past U+10FFFF
        else:  # 0x80-0xC1, 0xF5-0xFF: no sequence starts here
            buf[i] = 63
            i += 1
            continue
        end = i + 1 + n
        if end > got:
            buf[i] = 63
            i += 1
            continue
        j = i + 1
        while j < end and (lo <= buf[j] <= hi if j == i + 1 else 0x80 <= buf[j] <= 0xBF):
            j += 1
        if j < end:
            buf[i] = 63  # the bytes after it may still start a valid sequence
            i += 1
        else:
            i = end


def _decode_text(buf, got):
    view = memoryview(buf)
    for cut in range(4):  # the cap can split a UTF-8 sequence
        try:
            return str(view[: max(0, got - cut)], "utf-8")
        except UnicodeError:  # a MemoryError is no reason to drop the accents
            pass
    _keep_utf8(buf, got)  # mixed encodings: keep the UTF-8 part of the body
    try:
        return str(view[:got], "utf-8")
    except UnicodeError:
        for i in range(got):  # not UTF-8 at all: keep the ASCII part
            if buf[i] > 127:
                buf[i] = 63
        return str(view[:got], "utf-8")


def _attr(tag, lower, name):
    # The value of attribute `name` in a tag, quoted with " or ' ("" if none).
    at = lower.find(name + "=")
    while at > 0 and lower[at - 1] not in " \t\r\n":
        at = lower.find(name + "=", at + 1)  # hreflang= is not href=
    if at <= 0:
        return ""
    start = at + len(name) + 1
    quote = tag[start : start + 1]
    if quote not in ("'", '"'):
        return ""
    end = tag.find(quote, start + 1)
    return tag[start + 1 : end] if end > start else ""


def _atom_link(block, block_lower):
    # An Atom entry's page: the link with rel="alternate", or with no rel.
    # The first <link> was taken, double quotes only: Blogger quotes with '
    # (no link at all) and puts rel='replies' (the comments) first.
    first = ""
    at = block_lower.find("<link")
    while at >= 0:
        end = block_lower.find(">", at)
        if end < 0:
            break
        tag, lower = block[at:end], block_lower[at:end]
        href = _attr(tag, lower, "href")
        if href:
            if _attr(tag, lower, "rel").lower() in ("", "alternate"):
                return href
            first = first or href
        at = block_lower.find("<link", end)
    return first


def _fetch_feed(name, url, per_feed, requests):
    print("RSS>", _clip(name, 24))
    response = None
    start = _ticks_ms()

    try:
        try:
            buf = _buffer(MAX_XML_BYTES)
        except MemoryError:
            # fragmented heap: the head of the feed holds the newest items,
            # and no request has gone out yet
            print("Low memory, reading", MIN_XML_BYTES // 1024, "KB")
            buf = _buffer(MIN_XML_BYTES)
        response = _http_request(requests, "GET", url)
        status = response.status_code
        if status != 200:
            print("HTTP:", status)
            return []
        buf, got = _read_capped(response, buf)
    except Exception as error:
        print("Fetch err:", _net_error(error))
        return []
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass
    # decoded once the response, and its TLS buffers, are gone: the text is
    # a second copy of the body
    try:
        xml_text = _decode_text(buf, got)
    except MemoryError:  # this feed only: the ones before it stay
        print("Out of memory.")
        return []
    del buf

    if not xml_text:
        print("Empty feed.")
        return []

    try:
        parsed = _parse_feed(xml_text, per_feed)
    except MemoryError:  # this feed only: the ones before it stay
        print("Out of memory.")
        return []
    elapsed = _ticks_diff(_ticks_ms(), start)
    print("ok", len(parsed), "items", elapsed, "ms")

    for item in parsed:
        item["source"] = name

    return parsed


def latest(feed=None, per_feed=None, show=True):
    global _LAST_ITEMS

    config = _ensure_config()
    feed_list = config.get("feeds", [])
    preview_chars = int(config.get("preview_chars", DEFAULT_PREVIEW_CHARS))
    items_per_feed = int(config.get("items_per_feed", DEFAULT_ITEMS_PER_FEED))

    if per_feed is not None:
        try:
            items_per_feed = int(per_feed)
        except Exception:
            pass
    items_per_feed = max(1, min(4, items_per_feed))

    selected = []
    if feed is None:
        selected = feed_list
    else:
        try:
            idx = int(feed) - 1
            if 0 <= idx < len(feed_list):
                selected = [feed_list[idx]]
        except Exception:
            key = str(feed).strip().lower()
            for item in feed_list:
                if str(item.get("name", "")).lower() == key:
                    selected = [item]
                    break

    if not selected:
        print("No feed selected.")
        return 0

    if not check_wifi():
        return 0

    requests = _http_module()
    if requests is None:
        return 0

    collected = []
    # the cache from the start: the old list no longer holds memory while
    # the buffers are allocated, and a stop (q, Ctrl+C) keeps what came
    _LAST_ITEMS = collected
    for item in selected:
        if _poll_key() in ("q", "Q", "esc"):
            print("Stopped.")
            break
        source_name = _clean_text(item.get("name", "feed"), 28)
        source_url = item.get("url", "")
        if _normalize_url(source_url) == "":
            print("Bad URL for", source_name)
            continue

        feed_items = _fetch_feed(source_name, source_url, items_per_feed, requests)
        if feed_items:
            collected.extend(feed_items)

    if not collected:
        print("No news.")
        return 0
    if not show:
        return len(collected)

    # one paged list: per-item paging let the first items scroll off screen
    lines = []
    for index, item in enumerate(collected, start=1):
        title = _clip(item.get("title") or "(no title)", MAX_TITLE_CHARS)
        summary = _clip(item.get("summary", ""), preview_chars)
        source = _clip(item.get("source", "?"), 18)
        lines.append("[{}] {}".format(index, source))
        lines.extend(_wrap_text(title))
        if summary:
            lines.extend(_wrap_text("- " + summary))
        else:
            lines.append("- (no preview)")
        lines.append("")
    lines.append("Tip: view(1) browse / read(1)")

    print("---")
    _paged_lines(lines)
    return len(collected)


def read(index):
    if not _LAST_ITEMS:
        print("No cached news. Run latest().")
        return None

    item, pos = _resolve_cached_item(index)
    if item is None:
        return None

    _render_news_detail(item, pos, len(_LAST_ITEMS))
    return None


def view(index=1):
    if not _LAST_ITEMS:
        print("No cached news. Run latest().")
        return None

    config = _ensure_config()
    preview_chars = int(config.get("preview_chars", DEFAULT_PREVIEW_CHARS))
    return _browse_items(
        "RSS News",
        _LAST_ITEMS,
        index,
        lambda item, pos, total: _render_news_summary(item, pos, total, preview_chars),
        _render_news_detail,
    )


# ── Miniflux ────────────────────────────────────
# Unread entries from a Miniflux server, shown in the same viewer, and the
# day's digests from one of its categories (below).


def mf_setup(url, token, digest=None):
    """mf_setup('https://feed.example.com', 'API-KEY'): use a dedicated key.
    digest: the title of a category of daily digests (one entry per topic,
    e.g. 'Digests'): News then opens on them. Left out, a new key for the same
    server keeps the one there was; '' takes it off."""
    base = _normalize_url(url).rstrip("/")
    key = str(token).strip()
    if base == "" or key == "":
        print("Need http(s) URL and API key.")
        return False
    config = {"url": base, "token": key}
    old = load_json(MF_CONFIG_FILE)
    if isinstance(old, dict):
        if "topics" in old:  # a new key keeps mf_topics()
            config["topics"] = old["topics"]
        if digest is None and old.get("url") == base:
            digest = old.get("digest")
    if digest:
        config["digest"] = str(digest).strip()
    if not save_json(MF_CONFIG_FILE, config):
        return False
    print("Miniflux:", _clip(base, 40))
    if config.get("digest"):
        print("Digests from:", _clip(_clean(config["digest"]), 30))
    else:
        print("No digest category.")
    return True


def _mf_config(quiet=False):
    data = load_json(MF_CONFIG_FILE)
    if isinstance(data, dict) and data.get("url") and data.get("token"):
        return data
    if not quiet:
        print("No Miniflux. Use mf_setup(url, key)")
    return None


def mf_topics(*names):
    """mf_topics('News', 'Tech'): News lists only the digests of these topics (a
    digest's title starts with its topic: 'Tech · 11 dicembre'). mf_topics('')
    lists every digest again; mf_topics() shows the setting."""
    config = _mf_config()
    if config is None:
        return None
    if names:
        topics = []
        for n in names:
            text = str(n).strip()
            if text and text.lower() not in [t.lower() for t in topics]:
                topics.append(text)
        if topics:
            config["topics"] = topics
        else:
            config.pop("topics", None)
        if not save_json(MF_CONFIG_FILE, config):
            return None
    topics = config.get("topics") if isinstance(config.get("topics"), list) else []
    print("Digests:", _clip(_clean(", ".join(str(t) for t in topics)), 40) if topics else "all")
    return topics


def _mf_items(data):
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    items = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        feed = entry.get("feed")
        source = feed.get("title", "") if isinstance(feed, dict) else ""
        content = entry.get("content")  # up to ~45 KB: str() would copy it
        if isinstance(content, str):
            content = content[:MF_CONTENT_CHARS]
            lt = content.rfind("<")
            if lt > content.rfind(">"):
                # a tag cut in two: '<img srcset="...' is not text
                content = content[:lt]
        else:
            content = ""
        items.append(
            {
                # "or": a null title or URL is JSON's null, not a missing key
                "title": _clean_text(entry.get("title") or "", MAX_TITLE_CHARS, html=False),
                "summary": _clean_text(content, MAX_SUMMARY_CHARS),
                "link": _clean_text(str(entry.get("url") or ""), 220, html=False),
                "date": _clean(str(entry.get("published_at") or ""))[:16].replace("T", " "),
                "source": _clean_text(source or "Miniflux", 28),
                "mf_id": entry.get("id"),
            }
        )
    return items


def _close(response):
    if response is not None:
        try:
            response.close()
        except Exception:
            pass


def _mf_get(config, requests, path, cap=MF_MAX_BYTES):
    # (status, parsed JSON) of a GET; data None when the body exceeded `cap`
    response = None
    buf = _buffer(cap)  # a MemoryError here comes before any request
    try:
        response = _http_request(
            requests, "GET", config["url"] + path, headers={"X-Auth-Token": config["token"]}
        )
        status = response.status_code
        if status != 200:
            return status, None
        buf, got = _read_capped(response, buf)
    finally:
        _close(response)
    if got >= cap:
        return status, None
    view = memoryview(buf)[:got]
    try:
        data = json.loads(view)
    except TypeError:  # CPython wants bytes
        data = json.loads(bytes(view))
    del view, buf
    gc.collect()
    return status, data


def _mf_fetch(config, requests, limit, cap=MF_MAX_BYTES):
    return _mf_get(
        config, requests, "/v1/entries?status=unread&order=published_at&direction=desc&limit={}".format(limit), cap
    )


def mf(limit=MF_LIMIT):
    """Fetch unread Miniflux entries (newest first), then view()/read()."""
    global _LAST_ITEMS
    config = _mf_config()
    if config is None:
        return 0
    if not check_wifi():
        return 0
    requests = _http_module()
    if requests is None:
        return 0
    try:
        limit = max(1, min(10, int(limit)))
    except Exception:
        limit = MF_LIMIT

    print("Miniflux> unread")
    _LAST_ITEMS = []  # a failed fetch must not leave older RSS items behind
    cap = MF_MAX_BYTES
    while True:
        try:
            status, data = _mf_fetch(config, requests, limit, cap)
        except MemoryError:
            if cap > MF_MIN_BYTES:
                # fragmented heap: one entry in a smaller buffer
                cap = MF_MIN_BYTES
                limit = 1
                gc.collect()
                print("Low memory, fetching 1")
                continue
            print("Out of memory.")
            return 0
        except Exception as error:
            print("Fetch err:", _net_error(error))
            return 0
        if status == 401:
            print("Miniflux: bad API key (not retrying).")
            return 0
        if status != 200:
            print("HTTP:", status)
            return 0
        if data is None and limit > 1:
            limit = 1  # long articles: one entry fits where three did not
            print("Large entries, fetching 1")
            continue
        break
    if data is None:
        print("Entry too large.")
        return 0

    try:
        items = _mf_items(data)
    except MemoryError:
        print("Out of memory.")
        return 0
    total = data.get("total", 0) if isinstance(data, dict) else 0
    total = total if isinstance(total, int) else 0
    del data
    gc.collect()
    if not items:
        print("No unread entries.")
        _LAST_ITEMS = []
        return 0
    _LAST_ITEMS = items
    print("Unread: {} (showing {})".format(total, len(items)))
    print("Tip: view(1), then mf_done()")
    return len(items)


def _mf_mark(config, ids):
    # PUT the entries `ids` as read: True when the server took it
    if not check_wifi():
        return False
    requests = _http_module()
    if requests is None:
        return False
    response = None
    try:
        response = _http_request(
            requests,
            "PUT",
            config["url"] + "/v1/entries",
            headers={"X-Auth-Token": config["token"], "Content-Type": "application/json"},
            data=json.dumps({"entry_ids": ids, "status": "read"}),
        )
        status = response.status_code
    except Exception as error:
        print("Err:", _net_error(error))
        return False
    finally:
        _close(response)
    if status not in (200, 204):
        print("HTTP:", status)
        return False
    return True


def mf_done():
    """Mark the entries fetched by mf() as read on the server."""
    ids = [item["mf_id"] for item in _LAST_ITEMS if item.get("mf_id") and not item.get("done")]
    if not ids:
        print("No Miniflux entries loaded.")
        return False
    config = _mf_config()
    if config is None or not _mf_mark(config, ids):
        return False
    for item in _LAST_ITEMS:
        item["done"] = True
    print("Marked read:", len(ids))
    return True


def _json_text(buf, got, name):
    # The string value of `name` in the JSON in buf[:got], alone: the rest is
    # not parsed. One cut by the cap ends at its last whole word.
    mark = ('"' + name + '":').encode()
    start = buf.find(mark, 0, got)
    if start < 0:
        return None
    start += len(mark)
    while start < got and buf[start] == 32:
        start += 1
    if start >= got or buf[start] != 34:  # null
        return None
    start += 1
    end = start
    while True:
        end = buf.find(b'"', end, got)
        if end < 0:
            end = buf.rfind(b" ", start, got)  # no escape has a space in it
            if end < 0:
                return None
            break
        k = end
        while buf[k - 1] == 92:
            k -= 1
        if not (end - k) & 1:
            break
        end += 1
    buf[end] = 34
    view = memoryview(buf)[start - 1 : end + 1]
    try:
        return json.loads(view)
    except TypeError:  # CPython wants bytes
        return json.loads(bytes(view))


def _mf_article(entry_id):
    # The whole article, as screen lines: Miniflux reads it on the site. None
    # (said why) when it can't. Nothing is changed on the server.
    config = _mf_config()
    if config is None or not check_wifi():
        return None
    requests = _http_module()
    if requests is None:
        return None
    print("Miniflux> full text")
    response = None
    try:
        try:
            buf = _buffer(MF_MAX_BYTES)
        except MemoryError:
            buf = _buffer(MF_MIN_BYTES)
        response = _http_request(
            requests,
            "GET",
            "{}/v1/entries/{}/fetch-content".format(config["url"], entry_id),
            headers={"X-Auth-Token": config["token"]},
        )
        status = response.status_code
        if status != 200:
            print("The site gave no text (HTTP {}).".format(status))
            return None
        buf, got = _read_capped(response, buf)
        _close(response)
        response = None
        text = _json_text(buf, got, "content")
        cut = got >= len(buf)
        del buf
        gc.collect()
        blocks = _digest_text(text.split("<")) if text else None
        del text
        if not blocks:
            print("The site gave no text.")
            return None
        if cut or sum([len(block) for block in blocks]) > MF_DIGEST_CHARS:
            blocks.append("m(It goes on: the rest is on the site.)")
        return _digest_lines(blocks)
    except MemoryError:
        print("Out of memory.")
    except Exception as error:
        print("Fetch err:", _net_error(error))
    finally:
        _close(response)
    return None


# ── Miniflux: digests ───────────────────────────
# A category of daily digests (one entry per topic, e.g. "News · 11
# dicembre"), named by mf_setup's digest: News opens on them. They are kept
# as text files, on the card or a few on the flash, with an index: the list
# opens at once, also with no Wi-Fi, and only the new ones are asked for
# (after_entry_id). The answer is cut into entries as the JSON arrives
# (_mf_split): nine digests were ~97 KB of JSON, one ~14 KB (2026-12-11).

MF_DIR = "/sd/news"
MF_DIR_FLASH = "/news"  # no card
MF_KEEP = 120  # digests kept on the card
MF_KEEP_FLASH = 9
MF_FIRST = 40  # fetched the first time, newest first
MF_LOOK = 100  # new ones asked for at a time
MF_FRESH_S = 3 * 3600  # older than this, the list looks for new ones by itself
MF_ENTRY_BYTES = 24576  # one entry's JSON at most: a bigger one is left out
MF_READ_BYTES = 1024  # a socket read
MF_CATEGORY_BYTES = 16384  # the category list
MF_DIGEST_CHARS = 12000  # of one digest's text
_BACK = ("q", "Q", "esc", "eof", "left")
_DIGEST_KEYS = (
    (("Enter", "read"), ("d", "mark read"), ("D", "all read"), ("q", "back")),
    (("t", "topic"), ("r", "look for new"), ("f", "feeds")),
)


def has_digests():
    """True when mf_setup named a digest category."""
    config = _mf_config(quiet=True)
    return bool(config and config.get("digest"))


def _mf_split(raw, buf, on_entry):
    # Calls on_entry(memoryview) with each object of the body's "entries"
    # array as soon as it is whole, so the list never sits in memory at once;
    # a true answer from on_entry stops the reading there.
    # Strings are skipped with find() (a quote after an odd run of
    # backslashes is escaped); only the bytes between them are looked at one
    # by one. An entry that outgrows buf is left out. Returns how many there
    # were, that one too.
    view = memoryview(buf)
    size = len(buf)
    length = i = 0  # bytes in buf; the next one to look at
    depth = 0
    in_str = False
    carry = 0  # backslashes that ended the buffer last dropped, in a string
    start = -1  # the open entry's first byte, -1 when none is kept
    count = 0
    while True:
        if start < 0 or length == size:
            if start > 0:  # keep the open entry, drop what came before it
                keep = length - start
                buf[:keep] = view[start:length]
                length = i = keep
                start = 0
            else:  # nothing open, or an entry as big as buf: drop it all
                if in_str:
                    k = length
                    while k > 0 and buf[k - 1] == 92:
                        k -= 1
                    carry = length - k + (carry if k == 0 else 0)
                start = -1
                length = i = 0
        n = raw.readinto(view[length : min(size, length + MF_READ_BYTES)])
        if not n:
            if depth > 0:  # the server closed half way: not all of them
                raise ValueError("the answer is cut short")
            return count
        length += n
        while i < length:
            if in_str:
                j = buf.find(b'"', i, length)
                if j < 0:
                    i = length
                    break
                k = j
                while k > 0 and buf[k - 1] == 92:
                    k -= 1
                run = j - k + (carry if k == 0 else 0)
                carry = 0
                i = j + 1
                if not run & 1:
                    in_str = False
                continue
            c = buf[i]
            if c == 34:  # "
                in_str = True
            elif c == 123 or c == 91:  # { [
                depth += 1
                if depth == 3 and c == 123:
                    start = i
            elif c == 125 or c == 93:  # } ]
                depth -= 1
                if depth == 2 and c == 125:
                    count += 1
                    if start >= 0 and on_entry(view[start : i + 1]):
                        return count  # it has what it wants: the rest is not read
                    start = -1
            i += 1


# Pictographs (emoji, flags) and what joins them: the font has none, and
# each drew as "?" ("? Europa"). (first, last) code points.
_SYMBOLS = ((0x200D, 0x200D), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0xFE00, 0xFE0F), (0x1F000, 0x10FFFF))
# block tags: the kind of block they open (o overview, s section, h
# headline, p paragraph; "" a break)
_BLOCK_TAGS = {
    "blockquote": "o",
    "h1": "s",
    "h2": "s",
    "h3": "h",
    "h4": "h",
    "p": "p",
    "li": "p",
    "div": "p",
    "br": "",
    "hr": "",
    "ul": "",
    "ol": "",
    "tr": "",
}
_HIDDEN_TAGS = ("figure", "script", "style")


def _no_symbols(text):
    if len(text) == len(text.encode()):
        return text
    for ch in set(text):
        code = ord(ch)
        for low, high in _SYMBOLS:
            if low <= code <= high:
                text = text.replace(ch, "")
                break
    return text


def _digest_text(parts):
    # A digest's HTML, split on "<" (as _strip_tags does), as a list of
    # short text blocks, each opened by its kind: o overview (the
    # blockquote), s section (h2), h headline (h3), m small print (source
    # and date), p paragraph. Images, figures and the links' addresses are
    # left out. Each piece is let go once read, and the blocks stay a list
    # (no join): no second copy of the digest at any point.
    out = []
    words = [parts[0]]
    kind = "p"
    quote = False
    hidden = 0
    size = 0
    for index in range(1, len(parts)):
        part = parts[index]
        parts[index] = None
        gt = part.find(">")
        if gt < 0:
            if not hidden:
                words.append("<" + part)  # a bare "<" is text
            continue
        tag = part[:gt].split(None, 1)
        name = tag[0].lower().rstrip("/") if tag else ""
        closing = name[:1] == "/"
        if closing:
            name = name[1:]
        if name in _HIDDEN_TAGS:
            hidden = max(0, hidden - 1) if closing else hidden + 1
        elif name in _BLOCK_TAGS:
            if words:
                size += _digest_block(out, kind, words)
                words = []
                if size > MF_DIGEST_CHARS:
                    return out
            if name == "blockquote":
                quote = not closing
            block = _BLOCK_TAGS[name]
            if closing or not block or block == "o":
                kind = "o" if quote else "p"
            else:
                kind = "o" if quote and block == "p" else block
            if name == "li" and not closing:
                words.append("- ")
        elif name == "small" and not closing and not "".join(words).strip():
            kind = "m"
        if not hidden:
            words.append(part[gt + 1 :])
    if words:
        _digest_block(out, kind, words)
    return out


def _digest_block(out, kind, words):
    # _clean_text's work, but whitespace runs are squeezed without split():
    # a str per word took ~85 KB of heap for one digest (measured on the
    # unix port, 64-bit). Returns the length added.
    text = "".join(words)
    if "&" in text:
        text = _decode_entities(text)
    text = _no_symbols(_clean(text).replace("…", "...").replace("€", "EUR"))
    for ch in "\n\t":
        if ch in text:
            text = text.replace(ch, " ")
    while "  " in text:
        text = text.replace("  ", " ")
    text = text.strip()
    if not text:
        return 0
    out.append(kind + text)
    return len(text)


def _digest_lines(blocks):
    # The screen lines of a digest: wrapped first, painted after
    lines = []
    last = ""
    for block in blocks:
        kind = block[:1]
        wrapped = _wrap_text(block[1:])
        if kind in ("s", "h") and lines:
            lines.append("")
        elif kind == "m" and last not in ("h", "s"):
            lines.append("")
        if kind == "s":
            wrapped = [_paint(line, BCYAN) for line in wrapped]
        elif kind == "h":
            wrapped = [_paint(line, BWHITE) for line in wrapped]
        elif kind == "m":
            wrapped = [_paint(line, GREY) for line in wrapped]
        lines.extend(wrapped)
        last = kind
    return lines


def _digest_item(view):
    # A digest from one entry's JSON: (id, title, unread, its text blocks)
    try:
        try:
            entry = json.loads(view)
        except TypeError:  # CPython wants bytes
            entry = json.loads(bytes(view))
    except ValueError:
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), int):
        return None
    title = _clean_text(str(entry.get("title") or "(no title)"), MAX_TITLE_CHARS, html=False)
    number = entry["id"]
    unread = entry.get("status") == "unread"
    content = entry.get("content")
    del entry  # the rest of it (the feed's settings) before the text is made
    parts = content.split("<") if isinstance(content, str) else [""]
    del content
    return number, title, unread, _digest_text(parts)


def _mf_category(config, requests, fresh=False):
    # The digest category's id, kept in the config after the first lookup.
    cat = config.get("digest_id")
    if isinstance(cat, int) and not fresh:
        return cat
    status, data = _mf_get(config, requests, "/v1/categories", MF_CATEGORY_BYTES)
    if status == 401:
        print("Miniflux: bad API key (not retrying).")
        return None
    if status != 200 or not isinstance(data, list):
        print("HTTP:", status)
        return None
    name = str(config["digest"]).lower()
    for item in data:
        if isinstance(item, dict) and str(item.get("title", "")).lower() == name:
            cat = item.get("id")
            if isinstance(cat, int):
                config["digest_id"] = cat
                save_json(MF_CONFIG_FILE, config)
                return cat
    print("No category:", _clip(_clean(config["digest"]), 30))
    return None


def _topics(config):
    # mf_topics()' list, lower case: [] for every digest
    topics = config.get("topics")
    if not isinstance(topics, list):
        return []
    return [str(topic).strip().lower() for topic in topics]


def _about(title, topics):
    # Whether it starts with one of them, and not with a longer word
    title = title.lower()
    return any([title.startswith(topic) and not title[len(topic) : len(topic) + 1].isalpha() for topic in topics])


def _topic(title):
    # "Tech · 11 dicembre" -> "Tech"
    return title.split("\xb7", 1)[0].strip()


class _Shelf:
    # The digests kept, newest first: [id, title, unread] each, the text of
    # one in <id>.txt, a block a line.

    def __init__(self, config):
        card = _is_dir("/sd")
        self.folder = MF_DIR if card else MF_DIR_FLASH
        self.most = MF_KEEP if card else MF_KEEP_FLASH
        self.of = "{} {}".format(config["url"], config["digest"])
        self.items = []
        self.synced = 0
        self.changed = False
        self.whole = True  # False: the first look was stopped half way
        data = load_json(self.folder + "/index.json")
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            items = [item for item in data["items"] if isinstance(item, list) and len(item) == 3 and isinstance(item[0], int)]
            for item in items:
                item[1] = _clean(str(item[1]))  # a file on the card: anyone's
            if data.get("of") == self.of:
                self.items = items
                self.whole = data.get("whole") is not False
                self.synced = data.get("synced") if isinstance(data.get("synced"), int) else 0
            else:  # another server's or category's
                self.items = items
                self._drop(0)

    def _path(self, number):
        return "{}/{}.txt".format(self.folder, number)

    def _drop(self, keep):
        for item in self.items[keep:]:
            try:
                os.remove(self._path(item[0]))
            except (OSError, TypeError, IndexError):
                pass
        del self.items[keep:]

    def save(self):
        if not self.changed:
            return
        self._drop(self.most)
        if not _is_dir(self.folder):
            os.mkdir(self.folder)
        index = {"of": self.of, "synced": self.synced, "whole": self.whole, "items": self.items}
        self.changed = not save_json(self.folder + "/index.json", index)

    def write(self, number, blocks):
        if not _is_dir(self.folder):
            os.mkdir(self.folder)
        with open(self._path(number), "w") as f:
            for block in blocks:
                f.write(block)
                f.write("\n")

    def add(self, digest, newest):
        # its text first: what the index names is whole
        number, title, unread, blocks = digest
        for item in self.items:
            if item[0] == number:
                return
        self.write(number, blocks)
        item = [number, title, unread]
        if newest:
            self.items.insert(0, item)
        else:
            self.items.append(item)
        self.changed = True

    def read(self, number):
        # The blocks of one, None when its file is gone
        try:
            with open(self._path(number)) as f:
                return [_clean(block) for block in f.read().rstrip("\n").split("\n")]
        except (OSError, ValueError):
            return None


def _is_dir(path):
    try:
        return (os.stat(path)[0] & 0x4000) != 0
    except OSError:
        return False


def _digests_fetch(config, requests, cat, shelf):
    # The new digests, each on the shelf as it comes: (status, how many the
    # answer had, stopped with q)
    path = "/v1/entries?category_id={}&order=id".format(cat)
    # The first time newest first; one stopped half way goes on from its oldest.
    grow = bool(shelf.items) and shelf.whole
    if grow:
        # oldest first: stopped half way, the next time goes on from there
        path += "&direction=asc&limit={}&after_entry_id={}".format(MF_LOOK, shelf.items[0][0])
    else:
        path += "&direction=desc&limit={}".format(max(1, min(MF_FIRST, shelf.most) - len(shelf.items)))
        if shelf.items:
            path += "&before_entry_id={}".format(shelf.items[-1][0])
        shelf.whole = False
    seen = 0
    stopped = []
    buf = _buffer(MF_ENTRY_BYTES)  # a MemoryError here comes before any request
    response = None

    def keep(view):
        # garbage out first: the entry's strings then grow in place, where
        # on a heap left with holes a 10 KB one failed with 247 KB free
        # (unix port, 2026-12-11)
        gc.collect()
        digest = _digest_item(view)
        if digest is not None:
            shelf.add(digest, grow)
            print(_clip(digest[1], DISPLAY_WIDTH))
        if _poll_key() in ("q", "Q", "esc"):
            print("Stopped.")
            stopped.append(True)
            return True
        return False

    try:
        response = _http_request(
            requests, "GET", config["url"] + path, headers={"X-Auth-Token": config["token"]}
        )
        status = response.status_code
        if status == 200:
            seen = _mf_split(response.raw, buf, keep)
            if not stopped:
                shelf.whole = True
    finally:
        _close(response)
    return status, seen, bool(stopped)


def _digests_sync(config, shelf):
    # Looks for new digests: how many came, None (said why) when it could not
    if not check_wifi():
        return None
    requests = _http_module()
    if requests is None:
        return None
    print("Looking for new digests (q stops) ...")
    came = 0
    try:
        fresh = False
        while True:
            cat = _mf_category(config, requests, fresh)
            if cat is None:
                return None
            rest = bool(shelf.items) and not shelf.whole
            had = len(shelf.items)
            newest = shelf.items[0][0] if had else 0
            status, seen, stopped = _digests_fetch(config, requests, cat, shelf)
            came += len(shelf.items) - had
            if status == 401:
                print("Miniflux: bad API key (not retrying).")
                return None
            if status in (400, 404) and not fresh:
                fresh = True  # "invalid category ID": made again, under a new one
                continue
            if status != 200:
                print("HTTP:", status)
                return None
            if rest and shelf.whole:
                continue  # the older ones are in: now the new ones
            full = had and seen >= MF_LOOK  # there may be more
            if full and not stopped and shelf.items[0][0] > newest:
                shelf.save()  # lets the oldest go: the flash has room for a few
                continue
            if seen or fresh or shelf.items or not config.get("digest_id"):
                break
            fresh = True  # nothing under the kept id: the category may be new
        if _clock_synced() and shelf.whole and not full and not stopped:
            shelf.synced = int(time.time())
            shelf.changed = True
        return came
    except MemoryError:
        print("Out of memory.")
    except Exception as error:
        print("Fetch err:", _net_error(error))
    finally:
        gc.collect()
        try:
            shelf.save()
        except OSError as error:
            print("Can't keep them:", error)
    return None


def _digest_fetch(number):
    # One digest's text blocks, fetched alone: its file is gone. None (said
    # why) when it could not.
    config = _mf_config()
    if config is None or not check_wifi():
        return None
    requests = _http_module()
    if requests is None:
        return None
    print("Miniflux> digest")
    gc.collect()
    try:
        status, data = _mf_get(config, requests, "/v1/entries/{}".format(number), MF_ENTRY_BYTES)
    except Exception as error:
        print("Fetch err:", _net_error(error))
        return None
    if status == 200 and data is None:
        print("Entry too large.")
        return None
    if status != 200 or not isinstance(data, dict):
        print("HTTP:", status)
        return None
    content = data.get("content")
    del data
    return _digest_text(content.split("<") if isinstance(content, str) else [""])


def _digest_read(shelf, item, more):
    # Shows one: the key that left it, "n" for the next (more: there is one)
    import reader

    gc.collect()
    try:
        blocks = shelf.read(item[0])
        if blocks is None:
            _screen_header("Digest")
            blocks = _digest_fetch(item[0])
            if blocks is None:
                _wait_key()
                return "q"
            shelf.write(item[0], blocks)
        lines = _digest_lines(blocks)
        del blocks
    except (MemoryError, OSError) as error:
        print("Can't read it:", _net_error(error))
        _wait_key()
        return "q"
    if item[2]:
        item[2] = False  # here; d tells the server
        shelf.changed = True
    return reader.show_lines(item[1], lines, (("n", "next"),) if more else ())[0]


def _digest_marks(items):
    # a page for an unread one, a tick for a read one
    if _drawn() is None:
        return None
    import icons

    return [(icons.S_FILE, BYELLOW) if item[2] else (icons.S_CHECK, GREY) for item in items]


def _digests_done(config, shelf, items):
    # Marks them read on the server too
    _screen_header("Digests")
    if _mf_mark(config, [item[0] for item in items]):
        for item in items:
            item[2] = False
        shelf.changed = True
    else:
        _wait_key()


def digests(show=True):
    """The digests of mf_setup's digest category, newest first: a list to
    read them (Enter), mark one or all read on the server (d, D), see one
    topic (t), look for new ones (r) or go to the RSS feeds (f). Returns the
    key that left it ("q" or "f"), the count with show=False, None when
    there is none to show (said why)."""
    config = _mf_config()
    if config is None:
        return None
    if not config.get("digest"):
        print("No digest category: mf_setup(url, key, category)")
        return None
    shelf = _Shelf(config)
    chosen = _topics(config)
    look = not shelf.items or (_clock_synced() and abs(time.time() - shelf.synced) > MF_FRESH_S and _wifi_connected())
    topic = None  # t: this one only
    pos = 0
    try:
        while True:
            if look:
                look = False
                _screen_header("Digests")
                if _digests_sync(config, shelf) is None:
                    if not shelf.items:
                        return None
                    _wait_key()
                pos = 0
            items = [item for item in shelf.items if not chosen or _about(item[1], chosen)]
            topics = []
            for item in items:
                if _topic(item[1]) not in topics:
                    topics.append(_topic(item[1]))
            if topic in topics:
                items = [item for item in items if _topic(item[1]) == topic]
            else:
                topic = None
            if not items:
                print("No digests yet.")
                return None
            if not show:
                return len(items)
            labels = [item[1] for item in items]
            hints = ["new" if item[2] else "" for item in items]
            key, pos = _pick("Digests" if topic is None else topic, labels, hints, _DIGEST_KEYS, pos, _digest_marks(items))
            if key in ("enter", "right"):
                while _digest_read(shelf, items[pos], pos + 1 < len(items)) == "n":
                    pos += 1
            elif key == "d":
                _digests_done(config, shelf, [items[pos]])
            elif key == "D":
                _digests_done(config, shelf, items)  # read here is not read on the server
            elif key == "t":
                at = topics.index(topic) + 1 if topic else 0
                topic = topics[at] if at < len(topics) else None
                pos = 0
            elif key == "r":
                look = True
            elif key == "f":
                return "f"
            elif key in _BACK:
                return "q"
    finally:
        try:
            shelf.save()
        except OSError:
            pass
        gc.collect()


def add_feed_prompt():
    try:
        name = input("Feed name: ").strip()
    except Exception:
        name = ""
    try:
        url = input("Feed URL: ").strip()
    except Exception:
        url = ""

    if name == "" or url == "":
        print("Cancelled.")
        return False
    return add_feed(name, url)


def setup():
    config = _ensure_config()
    print("RSS setup")
    print("Preview:", config.get("preview_chars"))
    print("Items/feed:", config.get("items_per_feed"))
    feeds()


def ver():
    print("rss_news:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- RSS News --")
    print("latest()/l()  Fetch news")
    print("view(#)/v(#)  Browse articles")
    print("read(#)/r(#)  Read full article")
    print("feeds()/f()   List feeds")
    print("add_feed(n,u) Add feed by url")
    print("add_feed_prompt()  Add guided")
    print("rm_feed(#)    Remove feed")
    print("reset_feeds() Restore defaults")
    print("set_preview(n)  Preview chars")
    print("set_items_per_feed(n)  Per feed")
    print("setup()       Show settings")
    print("mf()          Miniflux unread")
    print("mf_done()     Mark them read")
    print("digests()     Miniflux digests")
    print("mf_setup(u,k[,cat]) Miniflux server")
    print("mf_topics(..) Digests listed")
    print("tip: import rss_news as n")


def h():
    return help()


def l(feed=None):
    return latest(feed=feed)


def r(index):
    return read(index)


def v(index=1):
    return view(index)


def f():
    return feeds()


if __name__ == "__main__":
    latest()
