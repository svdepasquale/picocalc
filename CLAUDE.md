# CLAUDE.md — PicoCalc Toolkit

## What this project is

A modular MicroPython toolkit for the **PicoCalc** hardware (Raspberry Pi Pico 2W), meant to be used standalone with the device's keyboard and screen: a launcher (`menu.py`, opened at power-on by the `default_style.py` hook) plus Wi-Fi management, AI chat (Claude, or a server on the network), RSS/Miniflux news and digests, a homelab screen (machines, Prometheus, GitHub), the home (Hue, Sonos), clock/NTP, calendar, notes/todo, weather, scientific calculator, WAV player, synthesizer, file manager, Wi-Fi file transfer, apps from the SD card, games (Snake, Tetris, Space Raid), system status and settings. `pico_utils` also carries an OS layer: settings, flash-safe writes, dimming and screen-off, the power button, background services in key waits.

## Target hardware

- **Board:** Raspberry Pi Pico 2W (RP2350, wireless). The kit ships with a Pico H (RP2040); this toolkit targets the 2W.
- **Enclosure:** PicoCalc v2.0 mainboard (keyboard MCU, SD slot, 2 speakers + 3.5 mm jack, 8 MB PSRAM). The PSRAM sits on GP2-GP5 (data), GP21 (clock) and GP20 (CS), outside the RP2350's QMI bus (CS1 only on GPIO 0/8/19/47, data and clock only on the QSPI pads): no firmware, C or MicroPython, can map it as RAM; only PIO reaches it
- **Display:** 4" IPS 320x320 (ILI9488, SPI1). `pico_utils` reads the terminal size: 52 usable columns on the official firmware and 20-line pages, sized for gfx's console (26 rows of 12 pixels; rows 3-24 between an app's header and its keys), a 32x8 fallback elsewhere (host tests)
- **Audio:** Built-in speakers on PWM GP26 (L) + GP27 (R), the pins the official `boot.py` uses (other ClockworkPi sources put L on GP28). GP22 is the SD card-detect line, not audio. An external I2S DAC would go on the pins given to `synthesizer.set_i2s(sck, sd)` (WS = SCK + 1, none by default), which refuses every GPIO the mainboard wires: all but GP28 (v2.0 schematic, `clockwork_Mainboard_V2.0_Schematic.pdf` in clockworkpi/PicoCalc, read 2026-12-11: GP0/GP1, UART0, go through a WAS7227 switch to the CH340C USB-C serial bridge; GP8/GP9, UART1, to the keyboard MCU's UART3; GP28 to the J703 header with the PSRAM's GP2-5 and GP21). A DAC needs three, so a PicoCalc has none for it. The old fixed SCK=GP16/WS=GP17 were the SD card's (SPI0 GP16-19).
- **RAM:** RP2350 has 520 KB SRAM; the MicroPython heap is what `gc.mem_free()` reports, minus the official driver's ~50 KB framebuffer (320x320 at 4 bpp). Memory is still a hard constraint

## Official firmware facts

Target the patched MicroPython v1.29.0 rebuild and keep compatibility with the stock ClockworkPi firmware. Before changing boot, USB, display, keyboard, DMA, SD, TLS or firmware patches, read the relevant section of the [firmware reference](docs/firmware-reference.md).

- Preserve the frozen boot path and the launcher hook in `default_style.py`. Never remove a flash `boot.py` on older devices.
- Stock firmware can hang on flash writes during display refresh. Deploy with `tools/deploy.sh`. Keep in-game writes off flash and never call `os.statvfs('/sd')` from the UI.
- Respect the board wiring and `synthesizer._BUSY_PINS` when choosing GPIOs. Use the existing screen and keyboard wrappers. Long loops must poll for quit or Esc.
- After a reset use `mpremote resume` for the stock terminal. Follow the USB handover and device checks under [Testing](#testing).

## MicroPython constraints

This is **not** standard CPython. Key differences:

- Use `ujson` (falls back to `json` via try/except pattern)
- No `pip` — dependencies are installed via `mip` on the device (`import mip; mip.install('name')`); the toolkit needs none
- HTTP goes through `pico_net` (the toolkit's client: `pico_utils.http_module()` returns it); micropython-lib `requests` 0.10.2 is frozen in the firmware but wraps TLS with CERT_NONE and re-sends every header (keys included) to redirect targets with no timeout. `ntptime` is frozen too
- No threading, no async/await in most modules
- `gc.collect()` is called explicitly to manage memory pressure
- `input()` has no hidden mode (passwords are visible)
- `ticks_ms` overflows after ~12-25 days
- `socket` has no `setdefaulttimeout()`: pass the timeout with each request (`pico_utils.http_request`)
- `requests` reads `.text`/`.json()` bodies whole: stream big ones from `response.raw` (see `rss_news._read_capped`)
- Miniflux's entry list (2.3.6) has no field selection: nine digests are ~97 KB of JSON, one ~11-14 KB. `rss_news._mf_split` hands `json.loads` one entry at a time from a 24 KB buffer, and each digest goes to its own file (`_Shelf`: `/sd/news`, or `/news` on flash): only what came after the newest kept one is asked for (`after_entry_id`, ascending). Measured 2026-12-16: 40 digests in 57 s, a look with nothing new 5 s, the index 88 ms, a digest's file 122 ms plus 322 ms to lay it out
- rp2 floats are single precision; ints are arbitrary precision
- `list.sort(key=...)` and `sorted()` call the key at every comparison and pivot on the last item: a list already in order is the worst case, n²/2 key calls (300 sorted names: 45,149 key calls, 8.1 s on the device against 83 ms with `sort_by()`, measured 2026-10-12; littlefs lists names sorted, FAT in copy order). Sort lists of names with `pico_utils.sort_by()` (keys made once, shuffled, plain tuples sorted)
- The clock reads 2021-01-01 after power-on until NTP sets it (`pico_utils.clock_synced()`)

## File structure

All `.py` files **must** stay in the root directory — MicroPython on the Pico imports from root only. Do not create subdirectories for modules.

| File | Purpose | Network? | Hardware? |
|------|---------|----------|-----------|
| `pico_utils.py` | Shared display/navigation/IO utilities | No | No |
| `gfx.py` | Draws straight into the screen's framebuffer: the launcher, and the screen console that draws what apps print | No | Yes (display) |
| `gfx_native.py` | Viper helpers: glyphs of any size, the console's 6x12 rows, scan, UTF-8 to CP437, scroll copy; Python fallbacks in `gfx` | No | No |
| `fonts.py`, `digits.py`, `icons.py` | Fonts and icons as bytes, made by `tools/make_assets.py` (never edit them by hand); licences and upstream commits in `THIRD-PARTY.md`, which goes in the release zip | No | No |
| `themes.py` | The eight colour themes (16 RGB888 values each, loaded with `setLUT()`) | No | Yes (palette) |
| `wifi_manager.py` | Wi-Fi connect + interactive setup | Yes | No |
| `ai_chat.py` | Claude chat (Anthropic Messages API, streamed), or an OpenAI-compatible server | Yes | No |
| `rss_news.py` | RSS reader with preview-first UX, Miniflux unread entries, full texts and digests kept on the card | Yes | No |
| `reader.py` | Reads lines or a file of any size up and down (2 KB pieces, nothing kept whole), search, places in `/sd/reading.json`; Files, News and AI chat open texts with it | No | No |
| `homelab.py` | Machines (a TCP connect, Wake-on-LAN), a cluster's figures in one Prometheus request (each query labelled `p`), GitHub in one GraphQL request; read only | Yes | No |
| `home.py` | Hue (the bridge's v1 API over HTTP, key only to a private address) and Sonos (UPnP on port 1400, SSDP to find it) | Yes | No |
| `router.py` | A FRITZ!Box's line and traffic over UPnP without a password; its figures move every 3 s; the public address is never asked for | Yes | No |
| `speed.py` | CPU clock 150-200 MHz and the panel's SPI (fast: `machine.freq(f, f)`, a quarter of it); gives a saved speed up after two starts that never settled (`/sd/speed_try`, on flash without a card); unloads itself once settled | No | Yes |
| `batlog.py` | Service: `/sd/battery.csv`, a line at a change or every 5 min (percent, speed, light, free memory, app); `left()` | No | Yes (keyboard MCU, SD) |
| `clock_ntp.py` | NTP sync, local time, timer, countdown | Yes | No |
| `notes.py` | Persistent notes/todo (JSON on flash) | No | No |
| `weather.py` | Open-Meteo weather + forecast | Yes | No |
| `scientific_calc.py` | Trig, log, conversions, history | No | No |
| `music.py` | WAV player: PWM slice 5 + DMA paced by pin-less slice 11; plays on in the background (pumped from key waits) | No | Yes (speakers/jack) |
| `synthesizer.py` | Tone/note synthesizer (PWM or I2S) | No | Yes (speaker/DAC) |
| `sys_status.py` | RAM, flash, uptime, IP, CPU, battery | No | Yes (keyboard MCU) |
| `menu.py` | Launcher, one key per app | No | No |
| `go.py` | `import go` opens the launcher | No | No |
| `main.py` | Opens the launcher at boot (firmwares without a frozen `main.py`) | No | No |
| `default_style.py` | Boot hook: opens the launcher at power-on on the official firmware | No | No |
| `files.py` | File manager: view, edit (firmware's pye), run, delete | No | No |
| `apps.py` | Lists, runs, starts and edits `.py` apps in `/sd/apps` (or `/apps`) | No | No |
| `games.py` | The Games list; best scores in `/sd/games.json`; `Pad` (the keyboard MCU's FIFO: held keys), `Sound`, `Screen`, pause and score boxes | No | Yes (keyboard MCU, speakers) |
| `snake.py` | Snake | No | Yes (display) |
| `tetris.py` | Tetris: SRS turns and kicks, 7-bag, hold, ghost, lock delay | No | Yes (display) |
| `space.py` | Space Raid, a side-scrolling shooter after the Nokia's Space Impact | No | Yes (display, palette) |
| `settings.py` | Settings: Wi-Fi, colours, lights, the speed's dial, dim/screen-off delays, Wi-Fi at start and in standby, switching off | No | Yes (keyboard MCU) |
| `cal.py` | Month calendar, ISO weeks, Italian holidays | No | No |
| `transfer.py` | Wi-Fi file transfer between a browser and the SD card (the only network listener): a PIN, then a `y` on the PicoCalc for each new computer and each code upload, counted only after 0.5 s without a key (a held key comes again every 100 ms after 300: one held `y` answered two questions in a row); the PIN goes in clear: plain HTTP, and a page on plain HTTP has no WebCrypto to hash it | Yes | Yes (SD) |
| `pico_net.py` | HTTP/1.0 client: TLS verified where a credential goes (some hosts against one root of their own, `_HOST_ROOTS`), safe redirects, capped bodies, chunked ones read too (a Sonos sends them anyway); `soap()` for UPnP | Yes | No |

`sd/apps/hello.py` is SD card content (a sample app), not a module: it goes to `/sd/apps/` on the card.

## Coding conventions

- **Naming:** `snake_case` for all public functions. Internal/private functions prefixed with `_underscore`.
- **Short aliases:** Every module exposes short aliases for REPL use (e.g., `view()` → `v()`, `latest()` → `l()`). Always define both.
- **Module version:** Each file has a `MODULE_VERSION` constant (or variant like `WIFI_MANAGER_VERSION`). Format: `"YYYY-MM-DD.N"` (e.g., `"2026-03-28.2"`).
- **Standard methods:** Every module must implement `ver()`, `help()`, and `h()` (short alias for help).
- **Display constants:** import `DISPLAY_WIDTH` and `PAGE_LINES` from `pico_utils` (detected at import); never redefine them locally. Output must fit `DISPLAY_WIDTH`.
- **Keys:** navigation uses `pico_utils.read_key()` / `poll_key()` / `wait_key()` (single keys, arrows as `"up"`...); `input()` only for free text; `read_line(mask="*")` for secrets; any `read_line` prompt says "Enter". Lists use `pick()` (returns `(key, index)`) or `select_list()`.
- **USB host takeover:** with the PicoCalc terminal present, keys come only from its keyboard; input on USB serial raises `pico_utils.HostTakeover` (a `BaseException`) so mpremote/Thonny get the REPL at once. Never catch `BaseException` or use bare `except:` in app code: it would swallow the handover.
- **Look, two renderings:** an app's data comes from one function; its screen is drawn when `pico_utils.drawn()` returns gfx (the launcher's session) and printed otherwise (REPL, host tests). Keep both: the text one is what `m.report()`, `s.info()` and the tests use. A screen starts with `screen_header(title, note=...)` and ends with `footer(row, ...)` (rows of `(key, label)`: drawn at the bottom, or printed); lists are `pick()` (hints: text, `("bar", 0-1, text)`, `("switch", on, text)`; `marks`: small icons), questions `confirm()`, something to say until a key `notice()`, titles in a text `headline()`. Never a separator and `key_bar()` by hand.
- **Colours are roles**, so that every theme works: 0 background, 4 cards and header, 7 text, 8 secondary text and tracks, 15 titles and big digits, 14 the accent (selection, always with `BLACK` text on it), 11 keys and warnings, 10 fine, 9 errors and holidays, 12 and 13 two more accents, 1-6 the darker shades of 9-14 (games). `test_gfx.py` checks each theme's contrast for these pairs; a new theme is a row in `themes.THEMES`. The palette is one for the whole screen: Space Raid's Nokia look and the screen-off black swap it and put back what was there (`getLUTview()`), never a fixed one.
- **Printed text:** decoration through `pico_utils.paint()` / `bar()` (`38;5;n`, every span resets). Never colour text that `wrap_text` measures or that tests compare: wrap first, paint after (`preview_print(fg=...)`). Box/block/arrow glyphs map to CP437 in the screen writer.
- **Drawing (`gfx`):** works between `begin()` and `end()` only, in pixels: `text()` 6x12, `title()` 8x16, `digits()` 16x32 or 32x64, `icon()` 24x24, `small_icon()` 12x12, `card()`, `frame()`, `meter()`, `switch()`, `box()`. Every repaint fills its whole area first; text drawn more than once goes in as bytes made once with `gfx.cp()`. Content lives between y 24 (`HEADER_H`) and y 300 (one row of keys; 283 with two). A new drawn screen gets a case in `tests/test_screens.py`: the longest and oddest values, nothing off the screen.
- **Screen ownership:** the launcher calls `gfx.begin()` and, whatever happens, `gfx.end()`. In between, `pico_utils._ScreenTerm.write()` hands everything printed to `gfx.CON` (the screen console) instead of the firmware terminal: apps keep printing, and the console draws a run of text per native call. It understands SGR colours (0, 1, 7, 22, 27, 30-37, 39, 40-47, 49, 90-97, 100-107, 38;5;n, 48;5;n), cursor position and moves (H f A B C D G d, ESC 7/8, s u), erase in line and display (K J), `?25l/h` (its own cursor, never the terminal's), CR, LF (as CR LF), BS, TAB and MicroPython readline's sequences; others are dropped. 26 rows of 12 pixels from y 4, 52 columns from x 4. Under an app's header printing starts on row 3 and scrolls down to the keys only; on a plain screen row 1 never scrolls. A coloured run out to `DISPLAY_WIDTH` paints to the screen's edges; `─` is drawn as a line, `█ ░ ▒ ▓` as 8-pixel rectangles (bars stay apart), `pico_utils.block_rows()` for stacked █ rows that must join. An exception in the console falls back to the terminal for that write (raising would detach the screen). A program that writes to the firmware terminal itself (the pye editor) runs between `pico_utils.console_suspend()` and `console_resume()`.
- **Terminal lookup:** `pico_utils._terminal()` reads `picocalc.terminal` at each use (boot.py rebuilds it); `ensure_screen()` re-attaches the writer.
- **Text from outside** (feeds, AI replies, network and file names, error messages built from a server's words, anything a server or another person chose) goes through `pico_utils.clean()` before it is printed: an ESC in it drives the firmware terminal (cursor to row 40 or margins reset, then a line feed: the framebuffer overflow that corrupts the SD; a row or column of 0 makes vtterminal.c write outside the framebuffer, found with ASan on its source). The terminal path (`_safe_csi`) is a second line of defence: it keeps only whole CSI sequences, drops margins (CSI r), every other escape (ESC c resets the margins to 40 rows) and any CSI with more than 7 separators (vtterminal.c keeps 10 parameters), and clamps cursor rows to 1-39 and columns to 1-53. Keys read by `input()` and the REPL count as activity (`_ScreenTerm.readinto`); under the launcher an `input()` wait also runs the tick and the services (it never goes through `_key_byte()`: in the calculator or AI chat the screen never went off and the music in the background stopped), and the key that wakes the screen does nothing else there too. Nothing in that path may read stdin: a `HostTakeover` raised inside `readinto()` would make dupterm detach the screen (the toolkit's services and the music's tick don't, checked 2026-10-12; `_input_idle()` swallows one from an app's).
- **Settings** live in `/settings.json` through `pico_utils.settings()` / `set_setting()` (typed defaults in `SETTINGS_DEFAULTS`; unknown keys kept for other apps).
- **Memory:** `menu._load()` unloads the idle apps when less than `LOW_MEMORY` is free. A module that may hold something of the user's has `busy()` (a running stopwatch, a conversation): it goes last. What must never go runs a service, a tick or an alarm.
- **Idle and power:** every key wait goes through `_key_byte()`, which dims the backlight after `dim_s`, switches the screen off after `sleep_s` (black palette, backlight minimum, keyboard light off; the refresh goes on: apps go on, music keeps playing), turns Wi-Fi off after a minute of screen off in a real wait, and treats the power key (0x91) as screen off; the key that wakes the screen does nothing else. One thing at a set moment (the countdown left running) is `pico_utils.set_alarm(due, fn)`: checked there and in a game's frames, which run no services. Work that cannot wait 250 ms uses `pico_utils.set_tick(fn)` instead: called on every pass of a key wait (~10 ms), on every poll and on every frame of a game (`games.Pad.poll()`): the music in the background; one that raises is dropped, like a service. Background work registers with `pico_utils.add_service(fn)`: `fn(now, waiting)` runs about four times a second in key waits (`waiting` False on polls); keep it short, return False to stop. The background Wi-Fi join and the quiet NTP sync after it are such services. When the heap is low the launcher unloads idle app modules before opening another (`LOW_MEMORY`), and News before it loads the digests (`DIGEST_MEMORY`), but never one holding a registered service or the tick (`pico_utils.background_work()`): the work keeps its globals, and a new import made a second copy its own `stop_join()` could not reach.
- **Section headers in code:** Use `# ──` divider comments to separate logical sections.
- **Import pattern for utils:** `from pico_utils import func as _func` (underscore prefix to keep module namespace clean).
- **ujson fallback:** Always use `try: import ujson as json / except: import json`.

## What NOT to do

- Do not use libraries from PyPI — only MicroPython builtins and `mip`-installable packages
- Do not use `async`/`await` unless the module is specifically designed for it
- Do not create output strings longer than ~1400 chars without paging (`_paged_print`)
- Do not allocate large buffers (>4 KB) without calling `gc.collect()` first
- Do not add `__init__.py` or package directories — flat root structure only
- Do not use f-strings (not all MicroPython builds support them reliably)
- Do not hardcode Wi-Fi credentials, API keys, or locations in source code — use JSON config files on flash

## Config files (created at runtime on device)

These files are stored on the Pico's flash filesystem, not in the repo:

- `/wifi_credentials.json` — saved Wi-Fi networks
- `/ai_config.json` — Anthropic key, model, effort, system prompt, endpoint (with its own key and model, if any), stream flag
- `/rss_feeds.json` — RSS feed list + display settings
- `/clock_config.json` — UTC offset, EU DST flag
- `/notes_data.json` — saved notes/todo items
- `/weather_config.json` — location (lat, lon, name)
- `/miniflux_config.json` — Miniflux URL + API key (optional); `digest` (a category title: News opens on its entries), `digest_id` (looked up once), `topics` (`mf_topics()`: the list shows only the digests whose title starts with one of them; `mf_setup()` with a new key keeps it)
- `/homelab_config.json` — written by hand: `boxes`, `metrics` (url, user, token, own `gauges`/`counts`), `github` (token); see the README
- `/home_config.json` — `hue` (host, user: the bridge's key), `sonos` (host, name)
- `/sd/news/` (or `/news`) — digests as text, `index.json`; `/sd/reading.json` — places in the texts; `/sd/battery.csv` — the battery's log; `/sd/speed_try` (or `/speed_try`) — starts at a saved speed that have not settled yet
- `/sd/games.json` — the games' best scores, `sound` and `nokia` switches (`/games.json` on flash when there is no card, written only when a game is left, and merged into the card's file once a card is in; Snake's old `/snake.json` is read once, never written)
- `/settings.json` — `theme`, `mhz`, `fast_screen`, brightness, keyboard light, `dim_s`, `sleep_s`, `wifi_sleep`, `autoconnect`, `wifi_last` (the network joined last, tried first)

## Testing

To verify changes:

1. Host checks for the pure logic (parsers, formatters, helpers, the console on a recording fake display), one file per area over a shared `tests/harness.py`: `test_core.py` (pico_utils, menu, go, main and the boot hook), `test_gfx.py` (gfx and its console, the launcher's drawing, fonts, icons, themes), `test_screens.py` (the apps' drawn screens: nothing off the screen, the keys), `test_net.py` (wifi_manager, weather, pico_utils' network helpers), `test_ai.py` (ai_chat), `test_news.py` (rss_news's feeds, notes), `test_miniflux.py` (rss_news's Miniflux side: unread entries and digests), `test_tools.py` (files, apps, scientific_calc), `test_reader.py` (reader), `test_home.py` (home, homelab, router against made-up answers), `test_speed.py` (speed, batlog), `test_hw.py` (synthesizer, clock_ntp, sys_status, and `tools/stop_refresh.py` on a model of the DMA registers), `test_games.py` (the games' scores, the pad on a fake keyboard FIFO, the sound, Snake, Tetris and Space Raid's logic, and each game played through on a recording display), `test_music.py` (music: WAV, conversion, playback on a model of the DMA and PWM, the background), `test_os.py` (pico_utils' OS layer and the Settings app), `test_http.py` (pico_net), `test_transfer.py` (the transfer server), `test_cal.py` (the calendar). Run one with both interpreters, `python3 tests/test_core.py` and `micropython tests/test_core.py` (MicroPython unix port: `brew install micropython`), or all of them with `python3 tests/run_all.py` (`micropython tests/run_all.py` too). A new test goes in the file of its area; a fake that two files use goes in `harness.py` under a name with no leading underscore (the area files take it with `import *`, which skips those). Keep each file under 30 KB (see the device, below). Builtin modules can't be monkeypatched on MicroPython: stub through module attributes instead. GitHub Actions runs every file with both interpreters on every push to `main` and every pull request (`.github/workflows/tests.yml`, MicroPython v1.29.0 built once and cached: the device's version since 2026-12-11). The same files run on the device with `tools/test_device.sh [tests/test_core.py ...]`, one file at a time with `tools/stop_refresh.py` and `harness.py` put in front of it (`mpremote resume run`; the panel refresh stops once, mid-frame, because three device test runs hung the device on 2026-10-11/12; each run names its tests, so a hang shows where; the traceback lines count from `tools/stop_refresh.py` and the tool prints the offsets, and the tests import the modules on the device's flash, so deploy first with `tools/deploy.sh`): the device compiles a script completely in RAM, and the single 110 KB test file failed there with `MemoryError`. There gfx uses viper: a test checks it against the Python fallbacks. Never `sys.exit()` from code run on the device: in the raw REPL it soft-resets MicroPython, the stock terminal comes back, and the next `mpremote` connection stalled until a power cycle (2026-10-07, twice); `harness.run()` exits only on the host.
2. Verify output fits the screen width by visual inspection
3. On-device testing is the primary validation method. Keys can be injected without touching the device: `picocalc.keyboard.hardwarekeyBuf.extend(b"...")` (the deque holds 30; arrows as `b"\x1b[B"`). To drive the menu after `mpremote` disconnects, arm a `machine.Timer` that injects them (the alarm pool fits about a dozen timers next to Wi-Fi and the display; use one periodic timer for longer scripts), and start the launcher from that timer by injecting `b"import go\r"` at the REPL: `mpremote run --no-follow` sends bytes on its way out, which make a launcher started by the script itself hand over at once. After a reset the launcher first rejoins Wi-Fi and reads only `q` meanwhile: inject app keys ~8 s after `import go`. Screens: `tools/grab_screen.py out.png` saves the live screen as a PNG in about a second (the framebuffer as base64 over USB); copying a screenshot BMP off the flash with `mpremote cp` takes over a minute. Taking the REPL stops a running launcher, so to catch it, copy the framebuffer from the timer into bytearrays allocated beforehand (`snaps[0][:] = memoryview(picocalc.display)`, 51,200 bytes each: reset first, a long session fragments the heap) and grab them afterwards with `--source "snaps[0]"`. Draw the screen from the same script (`menu._draw(0, menu._hints())`) instead of driving the launcher when possible.
4. Connecting `mpremote` while the launcher runs makes it hand over (`REPL (USB host)` on screen); `machine.reset()` at the end of a session brings the launcher back. Its Ctrl-C can land in the middle of an SD card read (the frozen `sdcard` driver is Python): the card then fails the next operations with `OSError(5)` or "timeout waiting for response", a few to more than a dozen, and answers again by itself (measured 2026-12-11: after 5 of 6 such interrupts; 300 listings and three SHA-256 of a 2 MB file with nothing connecting had no error). A launcher caught listing the card that way showed empty Music and Apps hints.

## Build and deploy

Firmware: `tools/build_firmware.sh [WORKDIR]` (default `~/projects/picocalc-firmware`) builds the official firmware's sources on MicroPython v1.29.0 (ClockworkPi's base was `4efc5e12b9`; at that commit the script reproduced the official file, see the firmware facts) with the three patches in `tools/firmware/` (ClockworkPi's keyboard change, the core1 lockout in the driver, the lockout condition in MicroPython's `rp2_flash.c`), with the ARM GCC 13.2.1 the official build used (downloaded on macOS arm64 and checked by its SHA-256), and prints the UF2's path. To flash: `machine.bootloader()` at the REPL (or BOOTSEL held while plugging in), then copy the UF2 to the RP2350 drive; the device restarts by itself and the files on the flash stay (same filesystem place). Back to the official firmware the same way, with ClockworkPi's `Bin/MicroPython/micropython_pico2w.uf2`. The toolkit's `.mpy` files need no new deploy (same bytecode version, mpy 6.3 on v1.29.0 too). `os.uname().version` tells them apart: the rebuild says `v1.29.0-dirty on <build date>` (the October one said `...g4efc5e12b9.dirty on 2026-10-14`).

Deploy with `tools/deploy.sh` (all root `.py` files, or the ones named; set `PICOCALC_PORT=/dev/cu.usbmodem21101` when other boards are plugged in: mpremote picks the first port, an ESP32 board on 2026-10-11): it compiles the modules to `.mpy` with `mpy-cross` for the version and architecture the device reports (or sends sources with `--py`, or when they don't match), keeps `main.py`, `go.py` and `default_style.py` as source (parsed first with `mpy-cross` or `python3`: one that does not compile stops the deploy before anything is sent), stops the panel refresh, copies with `mpremote resume cp` to `name.part` files and renames them on the device once every copy is through (a truncated `.mpy` makes the import spin forever in C, unlike a truncated `.py`: a cut copy now leaves the old module whole), removes the device's copy of the other kind (a `.py` beside a `.mpy` wins on import), then resets the device (see the flash-write fact above; a plain copy hung the device once). After a firmware update with another bytecode version, `go.py` says the toolkit doesn't load: deploy again. Copying by hand works the same way: `mpremote resume run tools/stop_refresh.py` (the file deploy.sh runs: it waits for the panel's DMA to be busy, so core1 is stopped mid-frame and never in its sleep between frames; when no DMA channel feeds the panel, or it never gets busy, it raises and stops nothing, and deploy.sh sends nothing), `mpremote resume cp *.py :`, then a reset; keep the PicoCalc switched on. A copy cut short leaves a truncated file on flash (mpremote writes in place): after a hang, compare sizes before anything else. A powered-off PicoCalc does not reset the Pico while the USB cable powers it: unplug the cable too. With the PicoCalc off, `mpremote`'s default soft reset re-runs `boot.py`, whose terminal then raises `EIO` into the raw-REPL handshake: switch it on, or skip the reset with `mpremote resume ...`. The tests also run on the device: `tools/test_device.sh` (one area file at a time; see Testing).
