import gc

from pico_utils import clip as _clip
from pico_utils import wrap_text as _wrap_text
from pico_utils import paged_lines as _paged_lines
from pico_utils import preview_print as _preview_print
from pico_utils import browse_items as _browse_items
from pico_utils import load_json, save_json
from pico_utils import screen_header as _screen_header
from pico_utils import local_time as _local_time, clock_synced as _clock_synced
from pico_utils import DISPLAY_WIDTH
from pico_utils import confirm as _confirm, drawn as _drawn, footer as _footer
from pico_utils import headline as _headline, pick as _pick, read_key as _read_key
from pico_utils import wait_key as _wait_key
from pico_utils import paint as _paint, BGREEN, BYELLOW, BWHITE, GREY


DATA_FILE = "notes_data.json"
MAX_NOTES = 50
MAX_NOTE_CHARS = 800
MAX_TITLE_CHARS = 60
MODULE_VERSION = "2026-12-22.1"

_NOTES = None


def _load_notes():
    data = load_json(DATA_FILE)
    if isinstance(data, list):
        return data
    return []


def _save_notes(notes):
    return save_json(DATA_FILE, notes)


def _ensure():
    global _NOTES
    if _NOTES is None:
        _NOTES = _load_notes()
    return _NOTES


def _ts():
    # local time, and no stamp at all before the clock is set (it reads 2021-01-01)
    try:
        if not _clock_synced():
            return ""
        t = _local_time()
        return "{:02d}-{:02d} {:02d}:{:02d}".format(t[1], t[2], t[3], t[4])
    except Exception:
        return ""


def _body(text):
    # at most MAX_NOTE_CHARS, and says so when it cuts
    body = str(text).strip()
    if len(body) > MAX_NOTE_CHARS:
        print("Too long: kept {} of {} chars.".format(MAX_NOTE_CHARS, len(body)))
        body = body[:MAX_NOTE_CHARS]
    return body


def add(text, title=None):
    notes = _ensure()
    if len(notes) >= MAX_NOTES:
        print("Limit:", MAX_NOTES)
        return False

    body = _body(text)
    if body == "":
        print("Empty note.")
        return False

    if title:
        note_title = _clip(str(title).strip(), MAX_TITLE_CHARS)
    else:
        note_title = _clip(body.split("\n")[0], 30)

    note = {"t": note_title, "b": body, "ts": _ts(), "done": False}
    notes.append(note)
    gc.collect()
    if not _save_notes(notes):
        notes.pop()
        print("Save failed.")
        return False
    gc.collect()
    print("Added #{}:".format(len(notes)), _clip(note_title, 26))
    return True


def add_lines(title=None):
    print("Type note. Empty line=done")
    lines = []
    while True:
        try:
            line = input("> ")
        except Exception:
            break
        if line == "":
            break
        lines.append(line)
    if not lines:
        print("Cancelled.")
        return False
    return add("\n".join(lines), title=title)


def add_prompt():
    try:
        title = input("Title: ").strip()
    except Exception:
        title = ""
    try:
        body = input("Note: ").strip()
    except Exception:
        body = ""
    if body == "":
        print("Cancelled.")
        return False
    return add(body, title=title if title else None)


def _resolve_note(index):
    notes = _ensure()
    try:
        pos = int(index) - 1
    except Exception:
        print("Invalid index.")
        return notes, None
    if pos < 0 or pos >= len(notes):
        print("Out of range.")
        return notes, None
    return notes, pos


def _render_note_summary(note, pos, total):
    state = _paint("DONE", BGREEN) if note.get("done") else _paint("OPEN", BYELLOW)
    print(state + "  " + _paint(note.get("ts", ""), GREY))
    print("")
    _headline(_clip(note.get("t", "?"), MAX_TITLE_CHARS), 2)
    print("")
    _preview_print(_clip(note.get("b", ""), 180), max_lines=4)
    print("")
    print(_paint("x", BYELLOW) + " toggle done")


def _render_note_detail(note, pos, total):
    # one list, one pager: the body paged on its own count, so a long note
    # scrolled the lines above it off the screen before the first prompt
    _screen_header("Note", True, "{}/{}".format(pos + 1, total))
    state = _paint("done", BGREEN) if note.get("done") else _paint("open", BYELLOW)
    lines = [state + "  " + _paint(note.get("ts", ""), GREY), ""]
    title = note.get("t", "")
    body = note.get("b", "")
    if not body.startswith(title):  # a title of its own, not the first words
        lines.extend([_paint(line, BWHITE) for line in _wrap_text(title)])
        lines.append("")
    lines.extend(_wrap_text(body))
    _paged_lines(lines)


def ls():
    notes = _ensure()
    if not notes:
        print("No notes.")
        return 0

    print("Notes ({}):" .format(len(notes)))
    lines = []
    for i, note in enumerate(notes, 1):
        mark = "[x]" if note.get("done") else "[ ]"
        title = _clip(note.get("t", "?"), DISPLAY_WIDTH - 10)
        lines.append("{} {} {}".format(i, mark, title))
    _paged_lines(lines)
    return len(notes)


def show(index):
    notes, pos = _resolve_note(index)
    if pos is None:
        return None
    note = notes[pos]
    _render_note_detail(note, pos, len(notes))
    return None


def done(index):
    notes, pos = _resolve_note(index)
    if pos is None:
        return False
    notes[pos]["done"] = True
    if not _save_notes(notes):
        notes[pos]["done"] = False
        print("Save failed.")
        return False
    print("Done:", _clip(notes[pos].get("t", "?"), 26))
    return True


def undone(index):
    notes, pos = _resolve_note(index)
    if pos is None:
        return False
    notes[pos]["done"] = False
    if not _save_notes(notes):
        notes[pos]["done"] = True
        print("Save failed.")
        return False
    print("Undone:", _clip(notes[pos].get("t", "?"), 26))
    return True


def rm(index):
    notes, pos = _resolve_note(index)
    if pos is None:
        return False
    removed = notes.pop(pos)
    if not _save_notes(notes):
        notes.insert(pos, removed)
        print("Save failed.")
        return False
    print("Removed:", _clip(removed.get("t", "?"), 26))
    return True


def clear_done():
    notes = _ensure()
    remaining = [n for n in notes if not n.get("done")]
    removed = len(notes) - len(remaining)
    if removed > 0:
        if not _save_notes(remaining):
            print("Save failed.")
            return 0
        notes[:] = remaining
    print("Cleared:", removed, "done notes")
    return removed


def edit(index, text):
    notes, pos = _resolve_note(index)
    if pos is None:
        return False
    body = _body(text)
    if body == "":
        print("Empty text.")
        return False
    old_body = notes[pos]["b"]
    old_ts = notes[pos].get("ts", "")
    old_title = notes[pos].get("t", "")
    if old_title == _clip(old_body.split("\n")[0], 30):  # the note's own first words
        notes[pos]["t"] = _clip(body.split("\n")[0], 30)
    notes[pos]["b"] = body
    notes[pos]["ts"] = _ts()
    if not _save_notes(notes):
        notes[pos]["t"] = old_title
        notes[pos]["b"] = old_body
        notes[pos]["ts"] = old_ts
        print("Save failed.")
        return False
    print("Updated #{}".format(pos + 1))
    return True


def count():
    notes = _ensure()
    total = len(notes)
    done_count = sum(1 for n in notes if n.get("done"))
    print("Total:", total, "| Done:", done_count, "| Open:", total - done_count)
    return {"total": total, "done": done_count, "open": total - done_count}


def view(index=1):
    notes = _ensure()
    if not notes:
        print("No notes.")
        return None
    return _browse_items(
        "Notes", notes, index, _render_note_summary, _render_note_detail, _note_key
    )


def _note_key(key, note, pos):
    if key == "x":
        (undone if note.get("done") else done)(pos + 1)


_KEYS = (
    (("Enter", "read"), ("a", "add"), ("e", "edit"), ("x", "done"), ("q", "back")),
    (("d", "delete"), ("c", "clear done")),
)
def _there(path):
    import os

    try:
        os.stat(path)
        return True
    except OSError:
        return False


_EDIT_FILE = "note_edit.txt"  # the note while the editor has it


def _edit_screen(pos):
    # In the firmware's editor, through a file: True once changed. A text too
    # long for a note stays in the file.
    import os

    import files

    body = _NOTES[pos].get("b", "")
    path = _EDIT_FILE
    while _there(path):  # someone's, or left by a power cut: not ours to overwrite
        path = path[:-4] + "_" + path[-4:]
    size = 0
    try:
        with open(path, "w") as f:
            f.write(body)
        files.edit(path)
        with open(path) as f:
            text = f.read(4 * MAX_NOTE_CHARS).replace("\r", "").strip()
            more = f.read(512)
            if text != body.strip() or more:
                size = len(text)
            while more:
                size += len(more)
                more = f.read(512)
    except (OSError, ValueError) as error:  # ValueError: not UTF-8
        print("Not changed:", error)
        return False
    finally:
        if size <= MAX_NOTE_CHARS:
            try:
                os.remove(path)
            except OSError:
                pass
    if size > MAX_NOTE_CHARS:
        print("Too long: {} characters, a note holds {}.".format(size, MAX_NOTE_CHARS))
        print("Not changed: the text is in", path)
        return False
    return True if text == body.strip() else edit(pos + 1, text)


def _read(pos):
    # One note, with its keys under it; True to stay on the list's row
    _render_note_detail(_NOTES[pos], pos, len(_NOTES))
    done_key = ("x", "undo" if _NOTES[pos].get("done") else "done")
    _footer((done_key, ("e", "edit"), ("d", "delete"), ("any key", "back")))
    try:
        return _read_key()
    except KeyboardInterrupt:
        return "esc"


def _act(key, pos):
    # x, e and d, on the list or on an open note; a failure waits for a key, as
    # the list is drawn over it
    note = _NOTES[pos]
    ok = True
    if key == "x":
        ok = (undone if note.get("done") else done)(pos + 1)
    elif key == "e":
        ok = _edit_screen(pos)
    elif key == "d" and _confirm("Delete this note?", _clip(note.get("t", "?"), 40)):
        ok = rm(pos + 1)
    if not ok:
        _wait_key()


def screen():
    """The notes as a list: Enter reads one, a adds, x ticks it off, d deletes
    it, c clears the done ones."""
    notes = _ensure()
    pos = 0
    while True:
        marks = None
        if _drawn() is not None:
            import icons

            marks = [(icons.S_DONE, BGREEN) if n.get("done") else (icons.S_BOX, BYELLOW) for n in notes]
        labels = [_clip(n.get("t", "?"), 38) for n in notes]
        hints = ["done" if n.get("done") and marks is None else n.get("ts", "")[:5] for n in notes]
        key, pos = _pick("Notes", labels, hints, _KEYS, pos or 0, marks)
        if key in ("q", "Q", "esc", "eof", "left"):
            return
        if key == "a":
            _screen_header("New note")
            print("")
            # what went wrong, or that a long note was cut, stays to be read
            if not add_lines() or len(notes[-1]["b"]) >= MAX_NOTE_CHARS:
                _wait_key()
            pos = len(notes) - 1
        elif key == "c":
            if _confirm("Clear the notes that are done?") and not clear_done():
                _wait_key()
        elif pos is not None:
            if key in ("enter", "right"):
                key = _read(pos)
            _act(key, pos)


def ver():
    print("notes:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Notes --")
    print("screen()      The list, with its keys")
    print("add(text)     Add a note")
    print("add_lines()   Multi-line note")
    print("add_prompt()  Guided add")
    print("ls()/l()      List all notes")
    print("show(#)/s(#)  Show full note")
    print("view(#)/v(#)  Browse notes")
    print("edit(#,text)  Edit note body")
    print("rm(#)         Delete note")
    print("done(#)       Mark as done")
    print("undone(#)     Mark as open")
    print("clear_done()  Remove done notes")
    print("count()       Show stats")
    print("tip: import notes as t")


def h():
    return help()


def l():
    return ls()


def s(index):
    return show(index)


def v(index=1):
    return view(index)
