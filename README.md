# PicoCalc Toolkit

Wi-Fi + AI + RSS/Miniflux + Homelab + Home (Hue, Sonos) + Clock + Calendar + Notes + Weather + Scientific Calculator + Synthesizer + Music + Files + Reader + Wi-Fi file transfer + Apps + Games (Snake, Tetris, Space Raid) + Settings toolkit for the PicoCalc with a Pico 2W, built to be used standalone with the device's own keyboard and screen.

- a launcher menu that opens at power-on (2.4 s, Wi-Fi joins behind it):
  one key per app, `q` to the REPL
- power care: the screen dims and then goes off when idle (music keeps
  playing), the power button switches the screen off, Settings switches the
  PicoCalc off; brightness and keyboard light are kept
- a PIN lock, as on a phone, at power-on and after standby (off until you set
  a PIN)
- files from a computer's browser to the SD card over Wi-Fi (~270 KB/s)
- a file manager (view, edit with the firmware's editor, run, delete), a
  reader for texts of any size that keeps your place in a book, and an Apps
  list that runs any `.py` in `/sd/apps` and lets you write one right there
- your homelab (machines to switch on and off, cluster gauges, GitHub) and
  your home (Hue lights, the Sonos speaker) on one screen each
- 150 to 200 MHz on a dial, back to 150 by itself if a start goes wrong
- single-key navigation (no Enter) in menus, viewers and pagers; arrows work
- a drawn interface: icons, big digits, cards, gauges and eight colour themes
  (see "Look" below)
- on the official PicoCalc firmware accented text shows correctly (see
  "Screen" below)
- every module still works from the REPL with short aliases

<p>
<img src="docs/screens/launcher.png" width="24%" alt="The launcher">
<img src="docs/screens/homelab.png" width="24%" alt="Homelab, with made-up figures">
<img src="docs/screens/home.png" width="24%" alt="Home: the lights and the speaker">
<img src="docs/screens/weather.png" width="24%" alt="Weather">
<img src="docs/screens/clock.png" width="24%" alt="Clock">
<img src="docs/screens/calendar.png" width="24%" alt="Calendar">
<img src="docs/screens/music.png" width="24%" alt="Music">
<img src="docs/screens/piano.png" width="24%" alt="Synth piano">
<img src="docs/screens/reader.png" width="24%" alt="The reader">
<img src="docs/screens/settings.png" width="24%" alt="Settings">
<img src="docs/screens/lock.png" width="24%" alt="The PIN lock">
<img src="docs/screens/speed.png" width="24%" alt="The speed's dial">
<img src="docs/screens/games.png" width="24%" alt="Games">
<img src="docs/screens/tetris.png" width="24%" alt="Tetris">
<img src="docs/screens/space.png" width="24%" alt="Space Raid">
<img src="docs/screens/sunset.png" width="24%" alt="The Sunset theme">
<img src="docs/screens/paper.png" width="24%" alt="The Paper theme">
</p>

## Quick install
For a Pico 2W in the PicoCalc, with ClockworkPi's MicroPython firmware.

1. Flash `picocalc-micropython-pico2w-*.uf2` from the
   [latest release](../../releases/latest): hold BOOTSEL while plugging in
   the USB cable (or `machine.bootloader()` at the REPL), then copy the file
   to the RP2350 drive. It is ClockworkPi's official firmware, built on
   MicroPython v1.29.0 with the flash-write hang fixed (see "Firmware"
   below); the files on the Pico stay, and the official UF2 goes back on the
   same way. You can skip this step,
   but on the official firmware a flash write can hang the PicoCalc, copying
   the toolkit included.
2. Unzip `picocalc-toolkit-*.zip` from the same release and copy the files
   in its folder to the Pico's root with the PicoCalc switched on: Thonny's
   Files panel, or `mpremote resume cp *.mpy *.py :` inside the folder. If the
   toolkit is there as plain `.py` sources, delete those first: a `.py` wins
   over the `.mpy` of the same name, so the old version would keep running.
3. Switch the PicoCalc off and on: the launcher opens. `w`, then `c` joins
   a Wi-Fi network.

From the sources instead: "First-time setup" below, or `tools/deploy.sh`.

## Files
- `default_style.py` → opens the launcher at power-on on the official firmware (see "Launcher")
- `go.py` → `import go` opens the launcher
- `main.py` → opens the launcher at boot where the firmware has no frozen `main.py`
- `menu.py` → launcher: one key per app
- `gfx.py` → draws straight on the screen: the launcher, and a screen console for what apps print
- `gfx_native.py` → native-code (viper) helpers for text, icons and that console
- `fonts.py`, `digits.py`, `icons.py` → the fonts and icons, made by `tools/make_assets.py` (licences: [THIRD-PARTY.md](THIRD-PARTY.md))
- `themes.py` → the eight colour themes
- `files.py` → file manager for flash and the SD card
- `reader.py` → reads texts of any size, up and down, with search and the place kept
- `apps.py` → runs the `.py` files in `/sd/apps` (or `/apps` on flash), starts and edits them
- `homelab.py` → machines (switched on and off), Prometheus gauges, GitHub
- `lock.py` → the PIN lock
- `home.py` → Hue rooms and the Sonos speaker
- `router.py` → the line and its traffic, read from a FRITZ!Box
- `speed.py` → the processor's clock and the screen's refresh
- `batlog.py` → a line about the battery on the card every few minutes
- `games.py` → the Games list, best scores on the SD card, the keyboard read as a game pad
- `snake.py` → Snake
- `tetris.py` → Tetris
- `space.py` → Space Raid, a side-scrolling shooter after the Nokia's Space Impact
- `pico_utils.py` → shared display/keys/IO utilities (used by other modules)
- `wifi_manager.py` → connect logic + interactive setup
- `ai_chat.py` → Claude chat (Anthropic Messages API) or any OpenAI-compatible server, compact chat output
- `rss_news.py` → RSS reader with preview-first output + manual feed management
- `sys_status.py` → RAM, flash, uptime, IP, CPU diagnostics
- `clock_ntp.py` → NTP sync, local time, timer, countdown
- `notes.py` → persistent notes/todo with viewer
- `weather.py` → current weather + forecast via Open-Meteo (free, no API key)
- `scientific_calc.py` → scientific calculator with trig, log, conversions, history
- `music.py` → WAV player on the speakers and headphone jack (PWM + DMA)
- `synthesizer.py` → tone/note/sequence synthesizer with piano interactive mode
- `cal.py` → month calendar, ISO weeks, Italian holidays
- `transfer.py` → Wi-Fi file transfer between a browser and the SD card
- `settings.py` → lights, dimming and screen-off delays, Wi-Fi at start, the PIN lock, switching off
- `pico_net.py` → the toolkit's HTTP client (TLS checked where a key goes)

Firmware: the toolkit runs on ClockworkPi's MicroPython for the PicoCalc. On
that firmware a write to the Pico's flash (saving notes or settings) can hang
the device, because the screen refresh runs from the same flash. `tools/build_firmware.sh`
builds the same firmware on MicroPython v1.29.0 (newer TLS) with that fixed
(see CLAUDE.md, Build and deploy): flash it with `machine.bootloader()` and a
copy of the UF2 to the RP2350 drive; the files on the device stay. Each
release carries the UF2 built this way and tested on a PicoCalc.

Deploy with `tools/deploy.sh` (needs `mpremote` and `mpy-cross`: `brew install
micropython`): it compiles the modules to `.mpy` for the firmware's bytecode
(they load 5-11x faster than `.py`: the launcher is up 2.4 s after power-on
instead of 4.2), keeps `main.py`, `go.py` and `default_style.py` as source
(parsed first: one that does not compile stops the deploy, nothing sent),
copies with the panel refresh stopped and restarts the device;
`tools/deploy.sh --py` sends plain sources. `tests/` stays on the computer.
`sd/apps/hello.py` is a sample app: copy it to `/sd/apps/` on the card.

Data files created automatically:
- `/wifi_credentials.json` → saved Wi-Fi networks
- `/ai_config.json` → Anthropic key, model, effort, system prompt, a local server (with its own key)
- `/rss_feeds.json` → RSS feed list + display settings
- `/clock_config.json` → UTC offset
- `/notes_data.json` → saved notes/todo items
- `/weather_config.json` → location (lat, lon, name)
- `/miniflux_config.json` → Miniflux URL + API key, digest category (optional)
- `/sd/games.json` → the games' best scores and switches (on flash, `/games.json`, when there is no card, joined to the card's once one is in; an old `/snake.json` is read once)
- `/settings.json` → brightness, keyboard light, dim/screen-off delays, Wi-Fi at start, speed (Settings), the music's volume
- `/homelab_config.json` → what Homelab looks at, with its tokens (you write it, see "Homelab")
- `/home_config.json` → the Hue bridge with its key and the Sonos, as found
- `/sd/news/` → the digests kept to read offline; `/sd/reading.json` → the places in the books; `/sd/battery.csv` → the battery's log

## Launcher (standalone use)
It opens by itself when the PicoCalc is switched on; from the REPL,
`import go` opens it again:

```
1 Homelab   2 AI chat   3 News   4 Weather   5 Notes   6 Calculator
7 Synth piano   8 Clock   9 System   0 Files   m Music   a Apps   g Games
c Calendar   h Home   o Settings
```

Two keys have no tile: `w` is Wi-Fi (also the first row of Settings) and `t`
Transfer (also `t` in Files).

- the apps are a grid of icons under a big clock: an app's key opens it, the
  arrows and Enter work too
- under the grid a panel says what the highlighted app does, with a hint for
  some (AI model, weather city, open notes, the track playing)
- beside the clock: the date, Wi-Fi, battery, and a line with a countdown
  left running, else the track that plays, else the weather if read in the
  last hour, else the free memory
- each app shows its keys at the bottom of the screen; `q`/Esc goes back
- at start it asks the radio to join a saved network (the last one used
  first, no scan) and is drawn at once; the Wi-Fi icon shows when the
  link is up, and the clock is set from NTP behind it (Settings can turn
  this off)
- `q` leaves to the REPL; `import go` reopens it
- `mpremote` or Thonny connecting over USB also leaves to the REPL, so
  they get it at once (the screen says `REPL (USB host)`)
- it draws straight into the screen's memory (`gfx.py`) instead of printing
  through the terminal: the whole screen in ~70 ms (~90
  when it counts the free memory), a move in ~17 ms

### How it opens at power-on
The official ClockworkPi firmware freezes its own `boot.py` and `main.py`
inside the firmware, and MicroPython runs a frozen `main.py` before any
`main.py` on flash, so the toolkit's `main.py` never runs there. But the
frozen `boot.py` imports `default_style` (the editor's colours), and a file
on flash wins over a frozen module of the same name. The toolkit's
`default_style.py` passes the colours through and, on a cold start (the
first 5 seconds after power-on or reset) with `go.py` installed, puts
`import go` + Enter in the keyboard buffer: the REPL runs it as if typed.
Soft resets (Ctrl+D, `mpremote`) leave the REPL alone.

To go back to the stock REPL at power-on, delete the hook:
`mpremote resume rm :default_style.py`.

On a firmware without a frozen `main.py` the toolkit's `main.py` should
open the launcher instead (that follows from MicroPython's `pyexec.c`;
not tried).

## Screen
On the official PicoCalc firmware `pico_utils` reads the terminal size
(53x40) and uses 52 columns and 20-line pages, sized for the screen
console below; elsewhere it falls back to 32x8.

The firmware's terminal draws each character as a CP437 glyph, and its
`write()` reports characters instead of bytes: the first accented
character printed (an ANSA headline, an Italian AI answer) made MicroPython
detach the screen and keyboard until reset. `pico_utils` replaces that
writer with one that reports bytes and maps accented letters to their
CP437 glyphs (letters CP437 lacks, like `È`, become plain ASCII). This
covers everything printed, the REPL included.

Two more firmware bugs it works around once loaded (the launcher loads it
at power-on):
- scrolling the terminal could write past the end of the screen's memory,
  into the SD card driver's buffer: SD errors (`EIO`, "timeout waiting for
  response", then "no SD card" until the PicoCalc is switched off and on).
  The toolkit keeps the last screen row out of the scroll region, so the
  REPL scrolls 39 rows instead of 40.
- Ctrl+U, the firmware's screenshot key, crashed whatever was reading keys
  (at the REPL it detached the screen). It now saves the screen to
  `/sd/screen_<number>.bmp`.

The terminal draws about 9,500 characters a second (its driver hands them
to C one at a time from a Python loop). While the launcher runs, nothing
goes through it: the launcher draws into the screen's memory with C calls
(`gfx.py`), and what the apps print is drawn the same way by gfx's screen
console, a run of text at a time. Measured: a screen of 20 accented
headlines in 93 ms instead of 307; a streamed AI answer took 65 ms instead of
164 (measured with the 6x8 font, before the 6x12 one). An app's screen is
a 24-pixel header, 22 rows of text and the keys at the bottom, which stay put
while the text scrolls. From the REPL (`q` in the launcher) the firmware
terminal is back, and the same apps print plain text.

gfx brings its own fonts: the firmware's 6x8 one is small, and everything from
code 0x8E on (`ò`, `ù`, `·`) is drawn one to three rows up, because three of
its glyphs have seven rows instead of eight.

## Look
The launcher and the apps are drawn, not printed: 24x24 icons, Spleen's
fonts from 6x12 to 32x64, cards, gauges, sliders and switches. Weather shows
the sky, the next 24 hours as a curve and five days; Clock has the stopwatch
on the same screen; Music is a player with a timeline; the piano shows which
key plays what.

Eight themes change every colour at once, games included: Ink (the default),
Nord, Sunset, Forest, Amber, Phosphor, Paper (dark on light) and Classic (the
terminal's own colours). Settings → Colours, ←/→ to try them. A theme is 16
colours in `themes.py`: the screen shows 16 at a time, and all of them follow
the palette. System → `c` shows it.

At the REPL the same functions print text: `m.report()`, `s.info()`,
`c.live()`...

## Keys
Menus, viewers and pagers react to single keys, no Enter:
- viewers (`ai.view()`, `n.view()`, `t.view()`):
  `n`/→/space next, `p`/← prev, `d`/↑/Enter detail, `q`/↓/Esc quit,
  digits + Enter jump to an item
- pagers ("-- more --"): any key continues, `q`/Esc stops
- long-running loops (countdown, melodies, playback) stop with `q`/Esc:
  Ctrl+C from the PicoCalc keyboard only acts while the program reads input
- free text (chat questions, notes, calculator) still uses a normal input
  line ending with Enter; prompts that need it say "Enter"
- System → `k` (or `s.keys()`) shows the raw bytes and name of each key and
  logs them to `/keylog.txt`: use it if a key does nothing

## PicoCalc commands
- `import wifi_manager as w`
- `w.acs()` → saved-only connect
- `w.ac()` → interactive setup: joins a saved network in range, else lets you
  pick one with one key; the password is masked with `*`
- `w.st()` → print current Wi-Fi status
- `w.saved()` → list saved networks
- `w.forget(2)` / `w.forget('MyWifi')` → remove a saved network
- `w.join('MyWifi')` → leave this network for a saved one
- after connecting, the clock is set from NTP if it was not set yet
- `w.ver()` → print module version
- `w.help()` / `w.h()` → short command list

On the screen (`w` in the launcher, or Settings → Wi-Fi): the network, its
signal and addresses; `c`, when not connected, does what `w.ac()` does, `s`
lists the saved ones, where Enter switches to a network (and back to the old
one if it does not answer) and `d` forgets it.

`r` there opens **Router**: is the internet up and since when, what the line
allows, what goes through it now and a graph of the last minutes. It reads a
FRITZ!Box, which tells this to its own network without a password (UPnP,
read only); the public address it also offers is neither asked for nor shown.

## Homelab
`1` in the launcher, or `import homelab; homelab.show()`. It shows what
`/homelab_config.json` names, each part left out when it is not there:

```json
{
  "boxes": [
    {"name": "server", "host": "192.168.1.20", "port": 22, "mac": "00:11:22:33:44:55",
     "off": {"port": 8765, "key": "..."}},
    {"name": "nas", "host": "192.168.1.30", "port": 445}
  ],
  "metrics": {"url": "https://prometheus.example.com", "user": "", "token": ""},
  "github": {"token": "github_pat_..."}
}
```

- **boxes** (two at most): on when something answers on `port` (22 if you
  leave it out). A machine's card shows the key it takes, so a key is always
  for the machine it is written on:
  - with a `mac`, while it does not answer, `w` switches it on (Wake-on-LAN,
    on the network the PicoCalc is on) and the card counts the seconds until
    it answers. From another network the packet does not get there, and the
    card says so instead;
  - with `off`, while it is on, `o` switches it off, after a `y`. The card
    also says why it is in use, or how long it has been on when it is idle; a
    machine in use takes two `y`. This needs a listener of yours on the
    machine (below).
- **metrics**: any Prometheus-compatible address, asked once for everything:
  processor, memory and disk as gauges, then alerts, pods down and unhealthy
  apps. For Grafana Cloud use your stack's `.../api/prom` address, the
  numeric user and an access policy token that can only read metrics
  (`metrics:read`). Your own queries go in `"gauges"` and `"counts"`: three
  `["name", "PromQL"]` each, gauges in percent, counts good at 0. When a
  count is not 0, `d` lists what it counted; for a count of your own, add the
  query of that list as a third text (the labels it leaves are shown).
- **github**: your open pull requests with their checks, and the repositories
  whose main branch fails. Use a fine-grained token with an expiry, for the
  repositories you want to see only, with read-only access to pull requests,
  commit statuses and contents (without contents, a private repository shows
  no checks). Public repositories need no permission.
- `r` asks again, `p` reads the pull requests' whole titles. Left open it asks
  again by itself every 2 minutes, while the screen is on and Wi-Fi is up: the
  old figures stay until each answer comes, and the header has the time of the
  last look.

But for `w` and `o` it only reads. The tokens are in plain text on flash like
every key here: make them for the PicoCalc alone, read-only, and revoke them
if it is lost. To a server on the internet they only go over verified TLS
(one at a home address is not checked).

**The listener for `off`.** The PicoCalc has no SSH client, so the machine runs
a small program of yours that takes one request per connection (on Linux a
systemd socket with `Accept=yes` starts it), in lines of text:

```
machine    box 1 NONCE            a random number in hex, new each time
PicoCalc   COMMAND MAC            HMAC-SHA256(key, "NONCE COMMAND") in hex
machine    on SECONDS             status: up for so long, then a line
           - a reason             "- ..." per reason it is in use
           busy / - a reason      off: in use, not done
           off                    off, force: shutting down
           failed                 off, force: it could not
           refused                the MAC is wrong
```

`off` must look again whether the machine is in use and say `busy`; `force`
comes after a second question. The key never travels, and a request heard on
the network cannot be used again. Use a long random key made for this alone
(`openssl rand -hex 32`): whoever has the PicoCalc and a USB cable has it, and
can switch that machine off with it, nothing more. Wake-on-LAN often works
only after an orderly shutdown, so let the listener ask the system for one.

## Home
`h` in the launcher, or `import home; home.show()`: the Sonos speaker on top,
the Hue rooms (then zones) under it. Arrows choose; Enter plays or pauses, or
switches a room; `-` and `+` are the volume or the light; ←/→ on the speaker
change track; `0` switches every light off, after a `y`.

The first time it looks for both by itself: the speaker by asking the network
(SSDP), the bridge by asking Philips' discovery page, which knows the bridges
behind your connection. Press the round button on the bridge when it says so:
the key it gives is kept in `/home_config.json`. `r` looks for what does not
answer (the key stays when the bridge only changed its address), pairs the
bridge when it is not, and with the speaker chosen looks for another one:
with several you pick from a list. After that everything stays in the house. The bridge is spoken to over plain HTTP, its
key included, as its old interface allows: whoever can read your Wi-Fi's
traffic could switch your lights.

## AI chat (Claude)
Order of use:
- Connect Wi-Fi first, then use AI commands.

1. Make sure Wi-Fi is connected (`w.st()`).
2. Import AI module:
	- `import ai_chat as ai`
3. Save your Anthropic API key (platform.claude.com → Settings → API keys;
   make one just for the PicoCalc, so it can be revoked alone):
	- `ai.set_api_key('sk-ant-...')`
4. (Optional) choose a model or how hard it thinks:
	- `ai.set_model('claude-sonnet-5-6')`, `ai.set_effort('medium')`
5. Ask a question:
	- `ai.ask('Explain DNS in simple words')`

Default model: Claude Opus 5.6 (`claude-opus-5-6`, $4 / $20 per million
input / output tokens) at `low` effort: a short answer measured about 100
input and 200-350 output tokens, thinking included, under a cent.
Anthropic serves Opus 5.6 only with 30-day data retention: an organization
under zero data retention gets a 400, and can set `claude-opus-5-5` instead.
Effort (`low`, `medium`, `high`, `xhigh`, `max`) sets how long Claude
thinks: higher is slower and dearer (thinking is billed as output), and the
token limit and the wait for the first word grow with it (measured from a
Mac on Opus 5.5: under a second at `low`, 5 s at `high` on a two-part maths question;
on the PicoCalc a short reply at `low` took about 4 s, connection included).
In the chat Tab lets Claude search the web (off until you do; it stays as you
leave it): for news, results, prices. The sources are named under the answer.
A searched answer took about 10 s and 12,000-14,000 input tokens on the
PicoCalc, plus what Anthropic charges for each search, against about 100 without;
the searches are run by Anthropic, the PicoCalc visits no page. ↑ or PgUp
reads the conversation back, Esc leaves.

Replies stream in as they are generated, word-wrapped to the screen; q or
Esc stops one while it streams (not during the wait for its first word).
When Claude's safety filter would decline a question, another Claude model
can answer it on the same stream, shown as `(answered by ...)`: the API's
server-side fallback, a beta the module stops asking for if the API retires
it. A reply the filter declines anyway shows
`(declined by the safety filter)` and is not kept.
Prompt and response size limits reduce memory pressure.

### AI commands
- `import ai_chat as ai`
- `ai.ask('your question')` → one request
- `ai.chat()` → prompt loop (`>`; empty line exits)
- `ai.chat_view()` → prompt loop + open viewer after each answer
- `ai.responses()` → list cached recent responses
- `ai.resp_clear()` → clear cached responses to free RAM
- `ai.view(1)` / `ai.v(1)` → continuous response browser
- `ai.set_api_key('sk-ant-...')` → save the Anthropic API key
- `ai.set_model('claude-sonnet-5-6')` → set the Claude model
- `ai.set_effort('medium')` → how hard Claude thinks (`low` by default)
- `ai.set_system_prompt('...')` → save custom response style/rules
- `ai.clear_system_prompt()` → remove custom system prompt
- `ai.presets()` → list quick style presets
- `ai.preset('brief')` / `ai.p('teacher')` → apply preset quickly
- `ai.mem_on()` / `ai.mem_off()` → enable/disable short rolling memory
- `ai.mem_status()` → show memory state and usage
- `ai.mem_clear()` → clear memory buffer
- `ai.show_config()` → show model, effort, key presence, endpoint, streaming
- `ai.set_endpoint('http://192.168.1.20:8080/v1/chat/completions')` → any
  OpenAI-compatible server instead of Claude (llama-server, LM Studio, or
  OpenRouter); no key needed on your network, and the Anthropic key is
  only ever sent to api.anthropic.com;
  `ai.set_endpoint(url, 'key', 'model')` if that server wants its own key
  and a model name (kept with the URL, dropped when it changes);
  `ai.set_endpoint()` → back to Claude
- `ai.set_stream(False)` → wait for whole replies (for servers that don't stream)
- `ai.ver()` / `ai.help()` / `ai.h()`

System prompt behavior:
- default system prompt is optimized for concise, small-screen output
- custom system prompt is saved in `ai_config.json`
- used on every request before memory/user messages

Preset names:
- `brief` → very short bullet-style replies
- `teacher` → step-by-step simple explanations
- `code` → practical coding-focused responses

Memory behavior (Pico-safe):
- default: enabled
- keeps only last 6 messages (rolling window)
- uses little RAM while giving short multi-turn context

## RSS news setup
Recommended UX on PicoCalc:
- preview-first (faster, less memory, readable on the small screen)
- open one item in detail only when needed (`read(...)`)
- browse multiple items in sequence with viewer mode (`view(...)`)

Order of use:
- Connect Wi-Fi first, then use RSS commands.

1. Import RSS module:
	- `import rss_news as n`
2. Show current feed list:
	- `n.feeds()`
3. Read latest previews:
	- `n.latest()`
4. Open one item in detail:
	- `n.read(1)`

Manual feed management from PicoCalc:
- `n.add_feed('Tech', 'https://feeds.bbci.co.uk/news/technology/rss.xml')`
- `n.add_feed_prompt()`
- `n.rm_feed(2)` or `n.rm_feed('Tech')`
- `n.reset_feeds()`

RSS config safety/performance notes:
- feed config is sanitized automatically at load (invalid/duplicate entries removed)
- max configured feeds: 12
- HTTP client is initialized once per `n.latest()` run (less overhead across many feeds)
- read-only commands (`n.feeds()`, `n.latest()`, `n.view()`, `n.setup()`) avoid config writes

Display/throughput tuning:
- `n.set_preview(110)` → preview chars per item (range: 48..320)
- `n.set_items_per_feed(2)` → items per feed fetch (range: 1..4)

Default feeds in this version:
- BBC World
- ANSA
- Al Jazeera

The old CNN default no longer works (its HTTPS endpoint refuses the
connection, the HTTP one has not been updated since 2023). Saved configs
keep it: run `n.rm_feed('CNN')` or `n.reset_feeds()`.

Each feed download stops after 26 KB, enough for the first items.

RSS command list:
- `import rss_news as n`
- `n.latest()` / `n.l()` → fetch and show previews from all feeds
- `n.latest(1)` / `n.latest('ANSA')` → fetch one feed only
- `n.view(1)` / `n.v(1)` → continuous news browser
- `n.read(1)` / `n.r(1)` → show selected cached item details
- `n.feeds()` / `n.f()` → list configured feeds
- `n.add_feed(name, url)` / `n.add_feed_prompt()`
- `n.rm_feed(index_or_name)` / `n.reset_feeds()`
- `n.set_preview(chars)` / `n.set_items_per_feed(count)`
- `n.setup()` / `n.ver()` / `n.help()` / `n.h()`

### Miniflux
Read the unread entries of your own Miniflux in the same viewer:
- `n.mf_setup('https://feed.example.com', 'API-KEY')` → save server + key (run again with a new key, `mf_topics()` and the digest category stay)
- `n.mf()` → fetch the 3 newest unread entries, then `n.view(1)`
- `n.mf_done()` → mark the fetched entries as read on the server

Create a dedicated API key for the PicoCalc (Miniflux: Settings → API Keys):
it is stored in plain text on flash. It goes only over verified TLS to a
server on the internet (pico_net's roots; a server on the LAN is not
checked). Revoke it if the device is lost. A 401 stops at
once without retrying. Long articles are fetched one at a time.

#### Digests
If a Miniflux category collects digests (one long entry per topic, written
by a summarizer: an overview, sections, headlines with their source and a
paragraph each), News opens on them:
- `n.mf_setup('https://feed.example.com', 'API-KEY', 'Digests')` → the
  category's title (any case); its id is looked up once and kept. `''` in its
  place takes it off
- `n.digests()` → the digests kept on the card, the newest first: ↑/↓
  choose, Enter reads one (`n` in it goes to the next), `d` marks it read on
  the server, `D` all of them, `t` shows one topic only, `r` looks for new
  ones, `f` goes on to the feeds and the unread list
- they are kept as text files, 120 on the card (9 on flash without one): the
  list opens at once and everything in it can be read with no network. News
  looks for new ones by itself after three hours and downloads only what came
  since. Measured on the PicoCalc: the first 40 digests took 57 s, a look
  with nothing new 5 s, opening one half a second
- `n.mf_topics('News', 'Tech')` → only the digests of these topics (a
  digest's title starts with its topic, as in `Tech · 11 dicembre`).
  `n.mf_topics('')` lists every digest again, `n.mf_topics()` shows the
  setting
- a digest reads as the summarizer wrote it, sections and headlines in
  colour, sources and times in grey; images, links and emoji are left out

In an article of a feed `f` asks your Miniflux for the page's full text.

## System status
- `import sys_status as s`
- `s.info()` / `s.a()` → full system overview (RAM, flash, uptime, IP, CPU)
- sizes are shown in compact B/KB/MB form
- `s.ram()` → free/used RAM after gc.collect
- `s.flash()` / `s.df()` → flash storage usage
- `s.uptime()` → time since boot
- `s.ip()` → current IP, gateway, DNS
- `s.bat()` → battery percent and charging state (PicoCalc keyboard MCU)
- `s.info()` → dashboard with bars (RAM, flash, battery), uptime, IP, CPU
- `s.keys()` → key test, logs to `/keylog.txt`
- `s.colors()` → the 16 colours of the palette
- `s.freq()` → CPU frequency
- `s.ls()` / `s.ls('/lib')` → list files with sizes
- `s.gc_run()` → force garbage collect and show freed bytes
- `s.ver()` / `s.help()` / `s.h()`

## Clock + NTP
Order of use: connect Wi-Fi first, then sync time.

1. `import clock_ntp as c`
2. `c.sync()` → sync from NTP (requires Wi-Fi)
3. `c.now()` / `c.n()` → show local time
4. `c.date()` / `c.d()` → show day + date + time
5. `c.utc()` → show UTC time
6. `c.epoch()` → raw epoch seconds

After power-on the clock reads 2021-01-01 until `c.sync()`; `c.now()` and
`c.date()` say so.

Timezone:
- `c.set_utc_offset(1); c.set_dst(True)` → Italy/Central Europe, summer time
  switches by itself (EU rule: last Sunday of March and October, 01:00 UTC)
- `c.set_utc_offset(1)` → CET (Central European Time)
- `c.set_utc_offset(2)` → CEST (summer) or EET
- `c.set_utc_offset(-5)` → US Eastern, winter time
- `c.set_dst(False)` → no automatic summer time: the only rule it knows is the EU's
- Saved to `clock_config.json`

Timer/Stopwatch:
- `c.timer_start()` / `c.ts()` → start
- `c.timer_stop()` / `c.tp()` → stop and show elapsed
- `c.timer_check()` / `c.tc()` → check without stopping
- `c.timer_toggle()` → start or stop

Countdown:
- `c.countdown(120)` / `c.cd(120)` → wait 120s with progress updates, then
  print TIME! and beep three times
- `q`/Esc cancels; on the launcher's screen `b` leaves it running while you
  use other apps: it rings there, in a game too (the music stops for it; in
  the text editor once you leave it), and the launcher says how long is left

Live clock:
- `c.live()` → big clock updating every second; any key returns

In the launcher Clock is one screen: the time in big digits, the date, UTC,
and the stopwatch. `t` starts and stops it (it goes on while you use other
apps), `c` is the countdown (seconds, or `1:30`), `s` sets the clock from the
internet, `z` the zone: `1` Italy/CET (UTC+1 with EU summer time), `2` UK,
`3` UTC, `4` any other offset.

Full command list:
- `c.ver()` / `c.help()` / `c.h()`

## Notes / Todo
Persistent notes stored in `notes_data.json` on flash. Max 50 notes, of 800
characters each. What is longer is cut and says so, except in the editor: the
note then stays as it was and the text is left in `note_edit.txt`. Shorten it
from Files, then `t.edit(1, open('note_edit.txt').read())` puts it in note 1.
Timestamps use local time (the `c.set_utc_offset()` value) and stay blank
until the clock is set with `c.sync()`.

In the launcher Notes opens on the list: Enter reads one, `a` adds, `x` ticks
it off, `e` changes it in the editor (Ctrl+S then Enter saves, Esc leaves),
`d` deletes it (after a `y`), `c` clears the ones that are done. From
the REPL (in the `t.view()` viewer `x` toggles done too):

- `import notes as t`
- `t.add('Buy milk')` → quick add (title auto-generated)
- `t.add('details here', title='Shopping')` → with explicit title
- `t.add_lines()` → multi-line input (empty line = done)
- `t.add_prompt()` → interactive title + note prompt
- `t.ls()` / `t.l()` → list all notes with [x]/[ ] status
- `t.show(1)` / `t.s(1)` → show full note
- `t.view(1)` / `t.v(1)` → continuous viewer (n/p/d/q/arrows)
- `t.edit(1, 'new text')` → replace note body
- `t.done(1)` → mark as done [x]
- `t.undone(1)` → unmark
- `t.rm(1)` → delete note
- `t.clear_done()` → remove all done notes at once
- `t.count()` → total / done / open summary
- `t.ver()` / `t.help()` / `t.h()`

## Weather
Uses Open-Meteo API (free, no API key required). Requires Wi-Fi.

Default location: Rome (41.9, 12.5). Change with:
- `m.set_city('Paris')` / `m.sc('Paris')` → geocode city name
- `m.set_location(48.85, 2.35, 'Paris')`
- `m.set_location(40.71, -74.01, 'New York')`
- Saved to `weather_config.json`

Commands:
- `import weather as m`
- `m.report()` / `m.r()` → current weather and the 3-day forecast from one
  request (the launcher's Weather screen draws the same, with the next 24
  hours and five days: `m.show()`)
- `m.now()` / `m.w()` → current temperature, wind, conditions
- `m.forecast()` / `m.fc()` → 3-day forecast (min/max temp + conditions)
- `m.forecast(7)` / `m.fc(7)` → up to 7 days
- `m.set_city('Rome')` / `m.sc('Rome')` → lookup city and save coords
- `m.set_location(lat, lon, 'name')` → save precise coords
- `m.show_location()` → show current lat/lon/name
- `m.ver()` / `m.help()` / `m.h()`

Weather output fits the PicoCalc screen without wrapping.

## Scientific Calculator
Pure math module with no network or hardware dependencies. Works offline.

- `import scientific_calc as sc`
- `sc.sin(1.57)` → sine (radians by default)
- `sc.cos(0)` / `sc.tan(1)` → cosine / tangent
- `sc.asin(1)` / `sc.acos(0)` / `sc.atan(1)` → inverse trig
- `sc.sqrt(16)` → square root
- `sc.log(10)` → natural log (ln)
- `sc.log10(100)` / `sc.log2(8)` → base-10 / base-2 log
- `sc.exp(1)` → e^x
- `sc.power(2, 10)` → 2^10
- `sc.factorial(5)` → 5! = 120
- `sc.abs_val(-5)` / `sc.ceil(1.2)` / `sc.floor(1.8)`
- `sc.hypot(3, 4)` → hypotenuse = 5
- `sc.pi()` / `sc.e()` → constants

Angle mode:
- `sc.deg()` → switch to degrees
- `sc.rad()` → switch to radians (default)
- `sc.mode()` → show current mode

Conversions:
- `sc.d2r(180)` / `sc.r2d(3.14)` → degrees ↔ radians
- `sc.c2f(0)` / `sc.f2c(32)` → Celsius ↔ Fahrenheit
- `sc.km2mi(10)` / `sc.mi2km(6)` → km ↔ miles

Variables and history:
- `sc.store('x', 42)` → save variable
- `sc.store('y')` → save last result as y
- `sc.recall('x')` → retrieve variable
- `sc.variables()` → list all stored variables
- `sc.clear_vars()` → clear all variables
- `sc.last()` → show last result
- `sc.history()` → show calculation history
- `sc.clear_history()` → clear history

Interactive mode:
- `sc.calc()` → expression prompt (uses `ans` for last result, stored variables available)
- Type math expressions directly: `sqrt(2) + pi`
- Start with `+`, `*`, `/` or `%` to continue from the last result
  (`*2` means `ans*2`); a leading `-` is still a negative number
- Results too long for the screen switch to scientific notation
- Type `q` or empty line to exit

Full command list:
- `sc.ver()` / `sc.help()` / `sc.h()`

## Music
`m` in the launcher, or `import music; music.player()`: plays WAV files from
`/sd/music` (and the card's root) on the speakers or the headphone jack.

- the list shows every `.wav`; Enter plays from there to the end of the list
- Space pauses, `+`/`-` (or ↑/↓) set the volume (0-16; kept for the next time
  once the music stops), ←/→ previous/next track, `q` stops
- `b` keeps it playing **in the background**: back to the launcher, the
  playlist goes on while you use the other apps (the header shows a ► and
  Music's line the track). It is fed from every key wait, so an app that
  blocks for a while (a network request) pauses it for that long. Open
  Music again for the controls; `q` there stops it, and so does leaving the
  launcher to the REPL
- formats: PCM WAV, 8 or 16-bit, mono or stereo, 4000-48000 Hz.
  **16-bit stereo at 22,050 Hz** is the sweet spot (88 KB/s from the card)

**MP3**: MicroPython on the PicoCalc has no MP3 decoder (PicoMite and
ClockworkPi's MP3Player firmware decode in C, as separate firmwares), so
convert on the computer first:

```
tools/to_wav.sh song.mp3 other.m4a     # -> song.wav, other.wav
```

It uses macOS `afconvert` (or `ffmpeg` elsewhere) and writes 16-bit stereo
22,050 Hz files; copy them to `music/` on the card with Transfer (`t`, over
Wi-Fi) or a card reader (USB serial manages only ~8 KB/s, minutes per song).

How it plays: PWM slice 5 drives GP26 (left) and GP27 (right) with a
146 kHz carrier and 10-bit levels; a PWM slice with no pins ticks at the
sample rate and paces two chained DMA channels that write each sample into
the PWM, while Python refills the idle buffer from the SD card a step at a
time (read at 8 MHz during playback, then the driver's 1.3 MHz again). A
channel chains to the other only once that buffer is full, so if the card
falls behind the sound stops for a moment (the screen counts these "gaps")
instead of replaying old samples, and the end of a track always plays.

Commands:
- `music.player()` / `music.m()` → the track list
- `music.play('/sd/music/song.wav')` / `music.p()` → one file
- `music.volume(12)` → 0-16
- `music.ls()` → list the tracks found
- `music.playing()` → the track playing in the background, `music.background_stop()`

## First-time setup
1. Upload the `.py` files of the repo root to the Pico root (not `tests/`) with
   `tools/deploy.sh`, or flash the release UF2 first (Quick install step 1),
   after which a plain copy is safe. On the official firmware a flash write can
   hang the PicoCalc, so a copy by hand first stops the panel refresh, then
   copies, then resets: `mpremote resume run tools/stop_refresh.py` (it waits
   for the refresh to be mid-frame; when it cannot, it says so and stops
   nothing: copy nothing then), `mpremote resume cp *.py :`, and
   `mpremote resume exec "import machine; machine.reset()"`. Keep the PicoCalc
   switched on: on USB power alone its keyboard controller is off and answers
   I2C errors.
2. Switch the PicoCalc off and on: the launcher opens (or type `import go`).
   Press `w`, then `c` to pick a Wi-Fi network; the clock is set from NTP
   once connected, and at later starts the launcher joins it by itself.
3. `8` (Clock) → `z` → `1` (Italy: UTC+1 with EU summer time).

## Synthesizer
Software tone/note synthesizer, played through PWM on the built-in PicoCalc speakers. Its I2S output, for an external DAC, finds no free pins on a PicoCalc (below).

Audio output modes:
- **PWM mode** (default): drives the PicoCalc speakers on GP26 (L) and GP27 (R); produces square waves
- **I2S mode**: an external DAC on the pins given to `sy.set_i2s(sck, sd)` (WS is always SCK + 1), for sine/square/saw/triangle waveforms, enabled with `sy.use_pwm(False)`. The PicoCalc v2.0 mainboard wires every GPIO but GP28 (on its J703 header): GP0/GP1 carry UART0 to the USB-C serial bridge, GP8/GP9 UART1 to the keyboard controller, the others the PSRAM, keyboard, display, SD card, radio and speakers. A DAC needs three pins, so `set_i2s` refuses every choice on a PicoCalc (the old fixed GP16/GP17 were the SD card's, and `/sd` stopped until a reset).

Quick start (PicoCalc built-in speakers):
1. `import synthesizer as sy`
2. `sy.tone(440, 500)` → play 440 Hz for 500 ms
3. `sy.piano()` → interactive keyboard mode

Commands:
- `import synthesizer as sy`
- `sy.piano()` → interactive keyboard: each key plays at once (↑/↓ volume, +/- octave, t tunes, r=redraw, q/Esc=exit)
- `sy.tone(hz, ms)` → play frequency in Hz for ms milliseconds
- `sy.note('C4', ms)` → play note by name (C4, A#5, Db3, -)
- `sy.seq('C D E F G A B')` → play space-separated note sequence (- or r = rest)
- `sy.demo('scale')` → play a demo melody (scale, twinkle, ode, nokia, elise)
- `sy.rtttl('name:d=4,o=5,b=120:8e6,8d6,4c#6')` → play an RTTTL ringtone
- `sy.beep(3)` → short beeps (used by the countdown)
- melodies stop with `q`/Esc
- `sy.wave('sine')` → set waveform: sine, square, saw, triangle (I2S only)
- `sy.octave(4)` → set octave (0..8)
- `sy.volume(70)` → set volume (0..100)
- `sy.bpm(120)` → set tempo
- `sy.duration(200)` → set note duration in ms
- `sy.use_pwm(True)` → use PWM output (built-in speakers, default)
- `sy.use_pwm(False)` → use I2S output (external DAC)
- `sy.set_pwm_pin(26, 27)` → change PWM output pin(s)
- `sy.set_i2s(sck, sd)` → I2S pins: SCK (WS = SCK + 1) and SD (none free on a PicoCalc)
- `sy.close()` → release audio hardware
- `sy.ver()` / `sy.help()` / `sy.h()`

Piano keyboard layout:
```
  C# D#    F# G# A#
  s  d     g  h  j
[z][x][c][v][b][n][m]
 C  D  E  F  G  A  B
```
Controls: +/- octave, 1-4 waveform, r redraw, q/Esc quit

Troubleshooting:
- No sound from PicoCalc speakers: run `sy.use_pwm(True)` then `sy.tone(440, 300)`
- If wrong pin: run `sy.set_pwm_pin(n)` with the correct pin number(s)
- PWM produces square waves only; the other waveforms need an I2S DAC, for which a PicoCalc has no free pins
- `q`/Esc exits piano mode and clears the screen

## File manager
`0` in the launcher, or `import files; files.browse()`. It starts on the SD
card; one level up is the PicoCalc's own flash, with the toolkit and its
settings behind one row, "System files".

- ↑/↓ choose, Enter (or →) opens a folder, shows a text file or plays a
  `.wav`, ← (or Backspace) goes up, `q` back to the launcher
- `e` edits the file in the firmware's editor (pye): Ctrl+S then Enter
  saves, Esc or Ctrl+Q quits. Files over 32 KB are refused: the editor
  keeps the whole file in RAM
- `r` runs a `.py` file the way the Apps list does
- `d` deletes a file or an empty folder (asks `y`; a file in the flash
  root, where the toolkit, its settings and the power-on hook live, asks
  for the word `yes`)
- `n` makes a new file (opens the editor), `m` a new folder
- `t` opens Transfer, to exchange files with a computer
- other binary files only show their size

It never asks the SD card for its free space: on a 32 GB card the first
`os.statvfs('/sd')` scans the whole FAT and takes over a minute.

Commands:
- `files.browse('/sd')` / `files.b()` → browser
- `files.view('/notes_data.json')` / `files.v()` → viewer
- `files.edit('/sd/apps/new.py')` / `files.e()` → editor

### Reader
Text files, the news and the AI's answers open in the same reader
(`reader.py`): ↑/↓ a line, Space and `b` a page, `0`-`9` tenths of the text,
Home/End, `/` finds a word (in a file), `q` closes. A file is read a piece at a time, so
its size does not matter (a 1 MB book opens like a note), and for files of
8 KB or more on the card the place is kept.

Books: `tools/to_text.py book.epub` on the computer makes a `book.txt` (EPUB
without copy protection, or HTML); put it on the card with Transfer.

## Apps from the SD card
`a` in the launcher lists every `.py` file in `/sd/apps` (and `/apps` on
flash); Enter or the row's number runs it as `__main__`. When it ends (or
on `sys.exit()`, Ctrl+C or an error, whose traceback stays on screen) a
key brings the list back, and the modules it imported are unloaded. `n`
starts a new app from a few lines and opens it in the editor, `e` edits one:
write, Ctrl+S, Esc, Enter to try it.

A header in the first five lines names the app:

```python
# picocalc-app: Name | what it does
```

The three-field form `Name | Category | what it does` works too. Without a
header the file name is used. An app can import the toolkit
(`pico_utils`, `synthesizer`...) and files next to it in its folder.
`sd/apps/hello.py` in this repo is a starting point.

Commands:
- `apps.launcher()` / `apps.l()` → the list
- `apps.run_app('/sd/apps/hello.py')` / `apps.r()` → run one file
- `apps.ls()` → print what was found

## Games
`g` in the launcher, or `import games; games.show()`: Snake, Tetris and
Space Raid, each also on its own (`import tetris; tetris.play()`). In every
game `p`, Esc or `q` pause (then Enter plays on, `q` quits), `m` turns the
sound off and on (it stays off while music plays in the background), and
the score box after a game takes Enter for another one, `q` to go back.
The best scores live in `/sd/games.json`: a game never writes the Pico's
flash while it runs (with the panel refresh on, a flash write can hang the
PicoCalc; without a card the file is written to flash once, when you leave
a game). While a game runs it reads the keyboard controller itself, so it
knows which keys are held: the ship flies and Tetris pieces slide while you
hold an arrow.

- **Snake**: arrows or WASD steer; each food speeds it up.
- **Tetris**: left/right move (held, they slide), up or `x` turns, `z`
  turns back, down drops faster, Space drops, `c` holds a piece for later.
  A level every 10 lines; the next three pieces and a ghost of where the
  piece lands are shown.
- **Space Raid**, after the Nokia 3310's Space Impact: arrows fly the
  ship, Space (or `x`, `z`) fires while held, `c` fires the special weapon
  the pods give (`M` missiles, `B` a beam across the screen; `+` is a life).
  Waves of six kinds of ships, a boss at the end of each level, then the
  levels again, tougher. `n` switches the screen to the 3310's two greens.

## Calendar
`c` in the launcher, or `import cal; cal.show()`. A month at a time,
Monday first, with ISO week numbers; today is highlighted, Sundays and the
Italian public holidays are red (Easter and Easter Monday computed), and
the month's holidays are listed under the grid. ←/→ month, ↑/↓ year, `t`
today, `q` back. `cal.easter(2027)`, `cal.holidays(2027)` and
`cal.iso_week(2027, 1, 1)` work from the REPL.

## Transfer (files over Wi-Fi)
`t` in the launcher, or `import transfer; transfer.serve()`. While its
screen is up the PicoCalc serves the SD card on the local network: open
the address it shows (`http://<its IP>/`) in a browser on the same Wi-Fi,
type the PIN shown on the PicoCalc, pick a folder, then download, upload
(several files, with a progress bar) or delete; what failed is listed at the
end, with the reason. The first time a computer
asks, the PicoCalc asks you: `y` allows that computer until the server
closes, another key refuses it. Every upload of code (`.py`, `.mpy`: the
files Apps and Files can run) asks again, with its name. `q` closes it, also in
the middle of a transfer. Measured:
~270 KB/s up and ~200 KB/s down (USB serial manages ~8 KB/s), so a
26 MB WAV goes over in about a minute and a half.

From a terminal:
```
curl -T song.wav -H "X-PIN: 123456" "http://192.168.1.50/api/put?dir=music&name=song.wav"
curl -H "X-PIN: 123456" "http://192.168.1.50/api/ls?dir=music"
curl -o song.wav "http://192.168.1.50/api/get?dir=music&name=song.wav&pin=123456"
curl -X DELETE -H "X-PIN: 123456" "http://192.168.1.50/api/rm?dir=music&name=song.wav"
```

It is the only thing in the toolkit that listens on the network, so it is
kept small: it runs only while its screen is open; a new 6-digit PIN each
time, needed by every request but the page itself, and 10 wrong ones lock
that computer out (the others go on). The PIN travels in clear (plain
HTTP: whoever can read the network's traffic sees it), so it is not
enough alone: what it unlocks for a new computer, and any code upload,
waits for a `y` on the PicoCalc, pressed after half a second without a
key: one typed before the question, or held down through two, answers
nothing. The SD card only (the card's root and the
folders directly in it), plain file names; uploads up to 64 MB land in a `.part` file that is
renamed only once complete and removed if anything goes wrong; a client
has 10 seconds for a request (3 for the rest of one that is refused) and
may not stall a transfer for longer.

## Settings, power and the screen
`o` in the launcher, or `import settings; settings.show()`. ↑/↓ choose,
←/→ (or Enter) change, `q` back. Everything is kept in `/settings.json`.

- **Wi-Fi**: the same screen as `w` in the launcher.
- **Speed**: the processor from 150 MHz (standard) to 200; Enter opens it as
  a dial. 200 makes everything a quarter to a third quicker. Measured on one
  PicoCalc at the stock voltage: flash, SD card, keyboard, memory and Wi-Fi
  without an error; yours may differ, so a speed whose start does not reach
  the menu twice in a row is given up for 150. `f` on the dial also refreshes
  the screen at twice the pace (23 pictures a second for 12), with the
  panel's bus above its nominal speed: it asks whether the picture is clean
  and goes back by itself without a `y`.
- **Colours**: the theme (see "Look"), changed while you look at it.
- **Screen brightness** (1-15) and **keyboard light** (off, 1-7): the
  keyboard controller forgets them when the PicoCalc is switched off, so
  the launcher sets them again at start. Alt+, and Alt+. (screen) and
  Alt+Space (keys) still change them for the moment.
- **Dim after** (default 1 min) and **screen off after** (default 5 min)
  without a key. Screen off means a black picture, the backlight at the
  controller's minimum and the keyboard light off; what was on screen
  comes back with the next key, which does nothing else. Music keeps
  playing with the screen off.
- **Power button**, a short press: the screen goes off at once (if the
  keyboard controller's firmware sends that key: check with System → `k`).
- **Wi-Fi off in standby**: after a minute of screen off in a key wait,
  Wi-Fi goes off too and joins again in the background on wake: the network
  it left first, then the other saved ones.
- **Wi-Fi at start**: the launcher joins a saved network by itself; so does
  the wake from such a standby when there was no link before it.
- **PIN lock**: off until you set a PIN of 4 to 8 digits. It is asked for at
  power-on and each time the screen comes back from off; the last digit is
  the Enter. Music and the countdown go on under it, and what was on the
  screen comes back as it was (short of memory, the app draws it again at
  the next key). Five wrong PINs make it wait 30 seconds, then longer each
  time (until it is switched off and on). It goes off again after 30 seconds
  without a key. In the file editor the screen never goes off, so it does not
  lock there either.
  It stops whoever picks the PicoCalc up, **not someone with a USB cable**:
  the REPL and the files on flash, keys and the PIN's hash included, stay
  open there. So use a PIN that opens nothing else. Forgotten: from a computer,
  `mpremote resume exec "import pico_utils as u; u.set_setting('pin', '')"`,
  then switch it off and on.
- **Switch off**: the keyboard controller switches the PicoCalc off after
  6 seconds. On USB power the Pico itself stays on: it waits for the
  PicoCalc to be switched on again and then restarts.

## Security
- Requests that carry a key (the Anthropic key, a Miniflux token, a custom
  AI endpoint's key) to a server on the internet check its TLS certificate
  against five roots built into `pico_net.py` (Google Trust Services R1/R4,
  ISRG X1/X2/YE: api.anthropic.com, OpenRouter and Let's Encrypt sites).
  GitHub and Grafana Cloud's metrics each have their one root (USERTrust ECC,
  DigiCert G2), trusted for those hosts only.
  That costs 1.4-3.7 s per
  request and needs the clock set (the launcher sets it from NTP; the
  check tries once more itself). A server signed by another authority is
  refused with `certificate check failed` (until its root is added to
  `pico_net.py`): never sent the key anyway. A key is never sent over
  plain http to a server on the internet. Feeds and weather carry no key
  and are not checked (faster).
- Redirects keep the timeout, stop after three and never carry a key to
  another server; one that would carry a request's body (a question to the
  AI) to another server is refused.
- The TLS key exchange is classical (ECDHE): the firmware's mbedTLS 3.6 has
  no post-quantum key exchange (ML-KEM), so recorded traffic could one day
  be read by a quantum computer. Give the device keys of its own, scoped
  and revocable.
- Text from outside (feed titles, AI replies, place names, Wi-Fi names, file
  names) loses its control characters before it reaches the screen: an
  escape sequence could otherwise drive the firmware terminal past the
  end of the screen memory and corrupt the SD card.
- Keys and passwords live in JSON files on flash, readable by anyone with
  the device and a USB cable (as anything on it), with the PIN lock on too.
  Transfer serves the SD card only, never them.
- Homelab's key to switch a machine off never travels: each request is signed
  with it over a number the machine sends once.
- The Hue bridge's key is only ever sent to an address of a home network.

## Startup files on PicoCalc
`boot.py` starts the screen, keyboard, SD card (`/sd`) and speakers. The
official ClockworkPi firmware (2025-10-30 build) keeps it frozen inside the
firmware; older driver builds keep it on flash. If yours is on flash, do
**not** delete it: without it the device only has a REPL over USB.

## Troubleshooting
- If disconnected after startup: run `w.acs()`, then `w.st()`.
- If still disconnected: run `w.ac()` and re-enter password.
- Reset credentials: delete `/wifi_credentials.json` and run setup again.
- If version mismatch after upload: reset or reconnect REPL, then `w.ver()`.
- If AI says `certificate check failed`: the server's certificate is not signed by a root in `pico_net.py` (the provider changed CA): add its root there.
- If AI says `clock not set: can't check the certificate`: Wi-Fi is up but NTP failed: Clock → `s`, then try again.
- If AI says `No API key.`: run `ai.set_api_key('sk-ant-...')`.
- If AI says `HTTP: 401`: the key is wrong or revoked; `HTTP: 429` or `529`: rate limit or overload, try again later; other errors print the API's message (`Err: ...`).
- If a network app says `Missing pico_net`: the toolkit's HTTP client is missing on the Pico: deploy again (`tools/deploy.sh pico_net.py`).
- If RSS returns no items: try `n.latest(1)` to test one source only.
- If feed fails repeatedly: remove and re-add URL (`n.rm_feed(...)`, `n.add_feed(...)`).
- If NTP sync fails: check Wi-Fi connection, retry `c.sync()`.
- If ntptime missing: run `import mip; mip.install('ntptime')`.
- If weather shows wrong location: run `m.set_city('Rome')` or `m.set_location(lat, lon, 'name')`.
- If synthesizer makes no sound: run `sy.use_pwm(True)` then `sy.tone(440, 300)` (built-in speakers).
- If the speakers stay silent: try `sy.set_pwm_pin(28, 27)` (some official ClockworkPi sources put the left channel on GP28).
- If screen and keyboard stop responding after Thonny or `mpremote` connected (or with the PicoCalc switched off): the firmware's terminal detached itself. `import go` from USB, or a reset, brings it back; once the toolkit is loaded it no longer happens.
- If the launcher does not open at power-on: check that `default_style.py` and `go.py` are on the Pico (`import os; os.listdir()`). It only opens on a cold start, not after Ctrl+D or an `mpremote` soft reset.
- After `mpremote`/Thonny took over, the PicoCalc is at the REPL: `import go`, or switch it off and on.

## Known limitations
- **Uptime**: `s.uptime()` resets after ~12-25 days (MicroPython `ticks_ms` overflow).
- **WAV format**: Only standard PCM WAV files are fully supported. Files with extra metadata chunks (LIST, INFO) are now handled, but exotic formats may still fail.
- **Cancelling**: Ctrl+C from the PicoCalc keyboard only acts while the program reads input; long loops poll for `q`/Esc instead, and a request already sent (AI, news, weather) runs until it answers or times out.
- **MP3 playback**: no MP3 decoder in MicroPython here; `tools/to_wav.sh` converts on the computer.
- **Volume**: Software-scaled on 16-bit WAV. Very low volumes may reduce audio quality.
- **RAM**: Large RSS feeds or long AI responses may cause memory pressure. Use `s.gc_run()` to free RAM.

## Quick reference
```
import menu                # menu.run()
import files               # files.b() files.v(path) files.e(path)
import reader              # reader.show_file(path, title)
import apps                # apps.l() apps.r(path) apps.ls() apps.new(name)
import homelab             # homelab.s() homelab.wake(mac) homelab.ask_box(box, 'status')
import lock                # lock.c()
import home                # home.s()
import router              # router.s()
import speed               # speed.apply(200)
import batlog              # batlog.left()
import games               # games.s() games.play('tetris')
import snake               # snake.p()
import tetris              # tetris.p()
import space               # space.p()
import wifi_manager as w   # w.ac() w.acs() w.st() w.saved()
import ai_chat as ai       # ai.ask() ai.chat() ai.v()
import rss_news as n       # n.l() n.r(1) n.v(1) n.f() n.mf() n.digests()
import sys_status as s     # s.a() s.ram() s.df() s.ls() s.bat()
import clock_ntp as c      # c.n() c.d() c.ts() c.tp() c.live()
import notes as t          # t.l() t.s(1) t.v(1)
import weather as m        # m.r() m.w() m.fc() m.sc('Rome')
import scientific_calc as sc # sc.sin() sc.sqrt() sc.calc()
import music               # music.m() music.p(path) music.volume(n)
import synthesizer as sy   # sy.piano() sy.tone() sy.use_pwm()
import cal                 # cal.s() cal.easter(y) cal.holidays(y)
import transfer            # transfer.s()
import settings            # settings.s() settings.switch_off()
import pico_utils as pu    # pu.backlight(n) pu.keyboard_light(n) pu.screen_off()
```

## Current version
Check on the device with `<module>.ver()`: each app module carries its own
version, `YYYY-MM-DD.N`, bumped whenever that module changes.
