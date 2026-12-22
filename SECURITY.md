# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in this toolkit, please **do not** open a public GitHub issue.

Instead, report it privately via one of:

- GitHub Security Advisories: [create a private advisory](https://github.com/svdepasquale/picocalc/security/advisories/new)
- Email: `silvio@depasquale.dev`

Please include:

- A description of the vulnerability and its potential impact
- Steps to reproduce on a PicoCalc + Pico 2W
- Affected files or modules
- Any suggested mitigation

You will receive an acknowledgement within **72 hours** and a status update within **7 days**.

## Scope

In scope:

- Credential handling in `wifi_manager.py`, `ai_chat.py` and `rss_news.py` (the Miniflux key)
- JSON config files created on the Pico flash (`/wifi_credentials.json`, `/ai_config.json`, `/miniflux_config.json`, etc.)
- Input validation in any module that performs HTTP requests or parses external data (`rss_news.py`, `weather.py`, `ai_chat.py`)
- The network listener `transfer.py` (the PIN, the approval of a new computer and of code uploads on the device, the paths it accepts, the upload limits)
- The TLS client `pico_net.py` (certificate checks, redirects, how keys are carried)
- Memory safety / crash-inducing inputs exploitable remotely (e.g. crafted RSS feeds or AI responses)

Out of scope:

- Physical access attacks (the device runs MicroPython on unauthenticated flash). The PIN lock (`lock.py`) is for whoever picks the device up; a USB cable goes past it by design. A way past it with the device's own keys is in scope
- Issues in upstream MicroPython or in packages frozen in the firmware (`ntptime`, `requests`) — report to the respective projects
- Wi-Fi credentials stored in plaintext on flash — this is a known limitation of the target hardware and documented behavior

## Secrets

API keys (Anthropic, Miniflux, a local AI server's) and Wi-Fi credentials are stored in JSON files on the device's flash, readable by anyone with the device and a USB cable. Do not commit these files. Before sharing a device image or giving the device away, wipe `/wifi_credentials.json`, `/ai_config.json`, `/miniflux_config.json`, `/homelab_config.json` and `/home_config.json` (keys and passwords), and the files that say something about you: `/notes_data.json`, `/weather_config.json` (your place), `/rss_feeds.json`, `/settings.json` (the last network's name, the lock's PIN as a salted hash that a computer undoes at once), `/keylog.txt` (the key test's log) and the screenshots on the SD card (`/sd/screen_*.bmp`).

What leaves the device, and where it goes:

- AI questions, with the chat memory (the last six messages), go to `api.anthropic.com` with the Anthropic key, or to the server set with `ai.set_endpoint()` with that server's own key; never both.
- Homelab's tokens go to the metrics server and to GitHub, over checked TLS; the key that switches a machine off goes nowhere (`homelab.ask_box()` signs a number the machine sends once).
- The Miniflux key goes only to the Miniflux server set with `mf_setup()`; feed requests go to each feed's server; the weather requests (the city you search for, then its coordinates) to Open-Meteo; NTP to `pool.ntp.org`.
- Home looks for a Hue bridge (while it knows none, or when `r` is pressed and it does not answer) by asking Philips' discovery page (`discovery.meethue.com`), which sees the connection's public address and gets no key.
- A key goes to a server on the internet only over TLS checked against the roots in `pico_net.py`, never over plain http, and never on to another server through a redirect. Feeds and weather carry no key and are not checked.
- The TLS key exchange is classical (ECDHE): the firmware's mbedTLS 3.6 has no post-quantum key exchange. Use keys made for the device alone, scoped and revocable.
