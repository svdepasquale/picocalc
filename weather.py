import gc

from pico_utils import clean as _clean, clip as _clip
from pico_utils import load_json, save_json, http_module as _http_module, check_wifi
from pico_utils import http_request as _http_request, net_error as _net_error
from pico_utils import paint as _paint, GREY, BWHITE, BBLUE, BCYAN, BGREEN, BYELLOW, BRED
from pico_utils import BMAGENTA, WHITE, BLACK, BLUE
from pico_utils import drawn as _drawn, _weekday
from pico_utils import ticks_ms as _ticks_ms, ticks_diff as _ticks_diff


CONFIG_FILE = "weather_config.json"
MODULE_VERSION = "2026-12-16.2"
API_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
# The geocoder ranks names by this language: with "en" the first hit for
# Milano or Napoli is a village elsewhere and Roma is Romania; with "it" the
# Italian city comes first and English names still match (Rome, Milan).
GEO_LANGUAGE = "it"
DEFAULT_LAT = 41.9
DEFAULT_LON = 12.5
_GEO_CACHE = {}

WMO_CODES = {
    0: "Clear",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Frz drizzle",
    57: "Heavy frz drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Heavy frz rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Heavy snow shwrs",
    95: "Thunderstorm",
    96: "T-storm+hail",
    99: "T-storm+hail",
}


def _load_config():
    data = load_json(CONFIG_FILE)
    if isinstance(data, dict):
        return data
    return {}


def _save_config(config):
    return save_json(CONFIG_FILE, config)


def _temp_color(value):
    try:
        t = float(value)
    except Exception:
        return WHITE
    if t <= 0:
        return BBLUE
    if t <= 10:
        return BCYAN
    if t <= 20:
        return BGREEN
    if t <= 28:
        return BYELLOW
    return BRED


def _sky_color(code):
    if code in (0, 1):
        return BYELLOW  # clear
    if code in (2, 3):
        return WHITE  # clouds
    if code in (45, 48):
        return GREY  # fog
    if code in (71, 73, 75, 77, 85, 86):
        return BWHITE  # snow
    if code in (95, 96, 99):
        return BMAGENTA  # storms
    return BCYAN  # drizzle, rain, showers


def _temp(value):
    return _paint("{}\u00b0C".format(value), _temp_color(value))


def _get_location():
    config = _load_config()
    lat = config.get("lat", DEFAULT_LAT)
    lon = config.get("lon", DEFAULT_LON)
    name = config.get("name", "")
    return lat, lon, name


def _scrub(value):
    # Every string of a server's answer without control characters: names,
    # times and codes are printed (an ESC would drive the screen terminal).
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, dict):
        return dict((key, _scrub(item)) for key, item in value.items())
    return value


def _location_label(name, lat, lon):
    if name:
        return _clip(name, 20)
    return "{},{}".format(lat, lon)


def set_location(lat, lon, name=""):
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except Exception:
        print("Invalid coordinates.")
        return False
    if lat_f < -90 or lat_f > 90:
        print("Lat range: -90..90")
        return False
    if lon_f < -180 or lon_f > 180:
        print("Lon range: -180..180")
        return False
    config = _load_config()
    config["lat"] = lat_f
    config["lon"] = lon_f
    # cleaned: the name may come from the geocoding service (shown, saved)
    config["name"] = _clip(_clean(str(name)).strip(), 28) if name else ""
    if not _save_config(config):
        print("Location not saved.")  # after save_json's own error line
        return False
    _LAST_FETCH[2] = None  # its weather was for the old place
    label = _location_label(config["name"], lat_f, lon_f)
    print("Location:", label)
    return True


def _url_encode(text):
    safe = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~"
    out = []
    for ch in str(text):
        if ch in safe:
            out.append(ch)
        elif ch == " ":
            out.append("+")
        else:
            for b in ch.encode("utf-8"):
                out.append("%{:02X}".format(b))
    return "".join(out)


def set_city(name):
    city = str(name).strip()
    if city == "":
        print("Empty city name.")
        return False

    cache_key = city.lower()
    if cache_key in _GEO_CACHE:
        cached = _GEO_CACHE[cache_key]
        print("Cached:", _clip(cached["name"], 24))
        return set_location(cached["lat"], cached["lon"], cached["name"])

    requests = _http_module()
    if requests is None:
        return False

    if not check_wifi():
        return False

    url = "{}?name={}&count=1&language={}&format=json".format(
        GEOCODING_URL, _url_encode(city), GEO_LANGUAGE
    )

    print("Looking up:", _clip(city, 24))
    response = None
    try:
        response = _http_request(requests, "GET", url)
        status = response.status_code
        if status != 200:
            print("HTTP:", status)
            return False
        data = _scrub(response.json())
    except Exception as e:
        print("Err:", _net_error(e))
        return False
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or not results:
        print("City not found:", _clip(city, 20))
        del data
        gc.collect()
        return False

    match = results[0]
    lat = match.get("latitude")
    lon = match.get("longitude")
    if lat is None or lon is None:
        print("No coordinates for:", _clip(city, 18))
        del data
        gc.collect()
        return False
    found_name = match.get("name", city)
    country = match.get("country", "")
    label = found_name
    if country:
        label = "{}, {}".format(found_name, country)

    del data
    gc.collect()

    clipped_label = _clip(label, 28)
    _GEO_CACHE[cache_key] = {"lat": lat, "lon": lon, "name": clipped_label}
    return set_location(lat, lon, clipped_label)


def show_location():
    lat, lon, name = _get_location()
    print("Lat:", lat)
    print("Lon:", lon)
    if name:
        print("Name:", name)
    return {"lat": lat, "lon": lon, "name": name}


# ── one request ─────────────────────────────────
# The current weather and the forecast come in one request: one TLS
# handshake (~20 KB of mbedtls buffers) per screen. report() shows both from
# one request (the menu uses it); now() fetches REPORT_DAYS days so that a
# forecast(<= 3) typed within REUSE_MS reuses it, a failed one too (one "No
# Wi-Fi", not two).

REPORT_DAYS = 3  # what now() fetches: a forecast(<= 3) within REUSE_MS needs no request
REUSE_MS = 5000
_LAST_FETCH = [None, 0, None]  # data (None: failed), days, ticks (None: no fetch yet)


def _days(days):
    try:
        return max(1, min(7, int(days)))
    except Exception:
        return 3


def _fetch(days):
    requests = _http_module()
    if requests is None or not check_wifi():
        return None

    lat, lon, name = _get_location()
    url = (
        "{}?latitude={}&longitude={}&current_weather=true"
        "&hourly=temperature_2m&forecast_hours=24"
        "&daily=temperature_2m_max,temperature_2m_min,weathercode,precipitation_probability_max"
        "&forecast_days={}&timezone=auto"
    ).format(API_URL, lat, lon, days)

    print(_paint("updating...", GREY))
    response = None
    try:
        response = _http_request(requests, "GET", url)
        status = response.status_code
        if status != 200:
            print("HTTP:", status)
            return None
        data = _scrub(response.json())
    except Exception as e:
        print("Err:", _net_error(e))
        return None
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    if not isinstance(data, dict):
        print("Bad response.")
        return None
    return {
        "current": data.get("current_weather"),
        "daily": data.get("daily"),
        "hourly": data.get("hourly"),
        "name": name,
        "label": _location_label(name, lat, lon),
    }


def _weather(days, reuse=False):
    # A new request; with reuse, the last one if it is recent and has the days.
    last = _LAST_FETCH
    # 0 <= age: ticks wrap every 2**30 ms, and 6 to 12 days after the last
    # fetch the age reads negative, which passed for fresh
    age = _ticks_diff(_ticks_ms(), last[2]) if last[2] is not None else -1
    if reuse and 0 <= age < REUSE_MS:
        if last[0] is None or last[1] >= days:
            return last[0]
    data = _fetch(days)
    last[0], last[1], last[2] = data, days, _ticks_ms()
    gc.collect()  # the whole parsed response, of which data keeps a little
    return data


def _show_now(data, elapsed):
    cw = data["current"]
    if not isinstance(cw, dict):
        print("Bad response.")
        return None

    temp = cw.get("temperature", "?")
    wind = cw.get("windspeed", "?")
    wdir = cw.get("winddirection", "?")
    code = cw.get("weathercode", -1)
    wtime = cw.get("time", "")

    desc = WMO_CODES.get(code, "Code:{}".format(code))

    print(_paint(data["label"], BWHITE) + "  " + _paint(desc, _sky_color(code)))
    if not data["name"]:
        print("Tip: set_location(lat,lon,'CityName')")
    print("Now {}   wind {} km/h {}\u00b0".format(_temp(temp), wind, wdir))
    if wtime:
        print(_paint("at " + _clip(wtime, 20).replace("T", " ") + "  " + str(elapsed) + " ms", GREY))

    return {"temp": temp, "wind": wind, "wind_dir": wdir, "desc": desc, "time": wtime}


def now():
    start = _ticks_ms()
    data = _weather(REPORT_DAYS)
    if data is None:
        return None
    return _show_now(data, _ticks_diff(_ticks_ms(), start))


def forecast(days=3):
    num_days = _days(days)
    data = _weather(num_days, reuse=True)
    if data is None:
        return None
    return _show_days(data, num_days)


def report(days=REPORT_DAYS):
    """Current weather and the forecast, from one request."""
    num_days = _days(days)
    start = _ticks_ms()
    data = _weather(num_days)
    if data is None:
        return None
    current = _show_now(data, _ticks_diff(_ticks_ms(), start))
    print("")
    return {"now": current, "days": _show_days(data, num_days)}


def _show_days(data, num_days):
    daily = data["daily"]
    if not isinstance(daily, dict):
        print("Bad response.")
        return None

    dates = daily.get("time", [])
    tmax = daily.get("temperature_2m_max", [])
    tmin = daily.get("temperature_2m_min", [])
    codes = daily.get("weathercode", [])

    print(_paint("next {} days".format(num_days), GREY))
    forecast_data = []
    for i in range(min(num_days, len(dates))):
        d = str(dates[i]) if i < len(dates) else "?"
        short_d = d[5:] if len(d) >= 10 else d
        hi = tmax[i] if i < len(tmax) else "?"
        lo = tmin[i] if i < len(tmin) else "?"
        c = codes[i] if i < len(codes) else -1
        desc = WMO_CODES.get(c, "?")
        print("{}  {} .. {}  {}".format(short_d, _temp(lo), _temp(hi), _paint(desc, _sky_color(c))))
        forecast_data.append({"date": d, "min": lo, "max": hi, "desc": desc})
    return forecast_data


# ── the drawn screen ────────────────────────────

SCREEN_DAYS = 5
_WINDS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
_WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _sky_icon(code, day=True):
    # (icon, colour) for a WMO code
    import icons

    if code in (0, 1):
        return (icons.SUN, BYELLOW) if day else (icons.MOON, BMAGENTA)
    if code == 2:
        return (icons.WEATHER, BYELLOW) if day else (icons.CLOUD_MOON, BMAGENTA)
    if code in (45, 48):
        return icons.FOG, WHITE
    if code in (71, 73, 75, 77, 85, 86):
        return icons.SNOW, BWHITE
    if type(code) is int and code >= 95:
        return icons.STORM, BYELLOW
    if type(code) is int and code > 50:
        return icons.RAIN, BBLUE
    return icons.CLOUD, WHITE


def _draw_sky(gfx, sky, x, y, size=1):
    import icons

    picture, tint = sky
    gfx.icon(picture, x, y, tint, size)
    if picture in (icons.WEATHER, icons.CLOUD_MOON):
        gfx.icon(icons.PUFF, x, y, WHITE, size)  # the cloud before the sun or the moon


def _number(value):
    return value if type(value) in (int, float) else None


def _degrees(value):
    value = _number(value)
    return "?" if value is None else "{}\u00b0".format(int(round(value)))


def _at(table, name, i):
    values = table.get(name)
    return values[i] if isinstance(values, list) and i < len(values) else None


def _draw_now(gfx, data):
    now = data["current"]
    daily = data["daily"] if isinstance(data["daily"], dict) else {}
    code = now.get("weathercode", -1)
    sky = _sky_icon(code, now.get("is_day", 1))
    gfx.card(6, 30, 308, 82)
    _draw_sky(gfx, sky, 16, 46, 2)
    temp = _number(now.get("temperature"))
    value = int(round(temp)) if temp is not None else None
    x = 78
    if value is None:
        gfx.title("?", x, 50, BWHITE, 2)
    else:
        if value < 0:
            gfx.fill_rect(x, 69, 12, 4, BWHITE)
            x += 16
        x = gfx.digits(str(abs(value)), x, 38, BWHITE, True, BLUE)
        gfx.frame(x + 2, 46, 10, 10, BWHITE, BLUE)
    x = 170
    gfx.text(_clip(data["label"], 23), x, 37, GREY)
    gfx.title(WMO_CODES.get(code, "Code {}".format(code)), x, 51, sky[1])
    wind = _number(now.get("winddirection"))
    side = _WINDS[int(wind / 45 + 0.5) % 8] if wind is not None else ""
    gfx.text("wind {} km/h {}".format(now.get("windspeed", "?"), side), x, 73, WHITE)
    rain = _number(_at(daily, "precipitation_probability_max", 0))
    x = gfx.text(_degrees(_at(daily, "temperature_2m_min", 0)), x, 89, BBLUE) + 6
    x = gfx.text(_degrees(_at(daily, "temperature_2m_max", 0)), x, 89, BRED) + 12
    if rain is not None:
        gfx.text("rain {}%".format(rain), x, 89, GREY)


def _draw_hours(gfx, hourly):
    # The next 24 hours as a filled curve, the hours under it
    temps = hourly.get("temperature_2m") if isinstance(hourly, dict) else None
    if not isinstance(temps, list):
        return
    temps = [_number(t) for t in temps]
    if len(temps) < 2 or None in temps:
        return
    low, high = min(temps), max(temps)
    span = (high - low) or 1
    x0, top, w, h = 34, 134, 276, 44
    base = top + h + 6
    gfx.text("next 24 hours", 8, 117, GREY)
    gfx.text(_degrees(high), 8, top - 4, BRED)
    gfx.text(_degrees(low), 8, top + h - 7, BBLUE)
    steps = len(temps) - 1
    for x in range(0, w, 2):
        at = x * steps / w
        i = int(at)
        t = temps[i] + (temps[i + 1] - temps[i]) * (at - i)
        y = top + int((high - t) * h / span)
        gfx.fill_rect(x0 + x, y, 2, base - y, BLUE)
        gfx.fill_rect(x0 + x, y, 2, 3, BCYAN)
    for i in range(0, steps, 4):
        hour = str(_at(hourly, "time", i) or "")[11:13]
        gfx.text(hour, x0 + i * w // steps, base + 3, GREY)


def _draw_days(gfx, daily):
    if not isinstance(daily, dict):
        return
    dates = daily.get("time") or []
    for i in range(min(SCREEN_DAYS, len(dates))):
        x = 6 + i * 62
        gfx.card(x, 204, 60, 90)
        try:
            year, month, day = [int(part) for part in str(dates[i]).split("-")]
            name = "Today" if i == 0 else "{} {}".format(_WEEK[_weekday(year, month, day)], day)
        except ValueError:
            name = "?"
        gfx.center(name, 208, BWHITE if i == 0 else WHITE, x, 60)
        _draw_sky(gfx, _sky_icon(_at(daily, "weathercode", i)), x + 18, 222)
        low = gfx.cp(_degrees(_at(daily, "temperature_2m_min", i)))
        high = gfx.cp(_degrees(_at(daily, "temperature_2m_max", i)))
        at = x + (60 - (len(low) + len(high) + 1) * 6) // 2
        at = gfx.text(low, at, 250, BBLUE) + 6
        gfx.text(high, at, 250, BRED)
        rain = _number(_at(daily, "precipitation_probability_max", i))
        if rain is not None:
            gfx.center("{}%".format(rain), 264, GREY, x, 60)
            gfx.meter(x + 8, 281, 44, rain / 100, BBLUE, 4)


def show():
    """The weather screen: now, the next 24 hours, five days. Printed
    (report()) where gfx does not draw."""
    gfx = _drawn()
    if gfx is None:
        return report()
    data = _weather(SCREEN_DAYS)
    if data is None:
        return None  # it said why
    if not isinstance(data["current"], dict):
        print("Bad response.")
        return None
    gfx.fill_rect(0, gfx.HEADER_H, gfx.WIDTH, gfx.HEIGHT - gfx.HEADER_H, BLACK)
    _draw_now(gfx, data)
    _draw_hours(gfx, data["hourly"])
    _draw_days(gfx, data["daily"])
    return data


BRIEF_MS = 3600000  # older than an hour, it is not the weather now


def brief():
    """The weather read in the last hour in a few words, "" for none."""
    data, _, at = _LAST_FETCH
    if at is None or not 0 <= _ticks_diff(_ticks_ms(), at) < BRIEF_MS:
        return ""  # none, for another place, or old
    current = data["current"] if data else None
    if not isinstance(current, dict):
        return ""
    return "{}\u00b0 {}".format(current.get("temperature", "?"), WMO_CODES.get(current.get("weathercode"), ""))


def ver():
    print("weather:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- Weather --")
    print("now()/w()     Current weather")
    print("forecast(d)   Forecast 1-7 days")
    print("  fc(d)       Alias for forecast")
    print("report(d)/r(d) Both, one request")
    print("set_city(name)  Set by city")
    print("set_location(lat,lon,name)")
    print("  Set by coordinates")
    print("show_location() Show location")
    print("tip: import weather as m")


def h():
    return help()


def w():
    return now()


def fc(days=3):
    return forecast(days)


def r(days=REPORT_DAYS):
    return report(days)


def sc(name):
    return set_city(name)
