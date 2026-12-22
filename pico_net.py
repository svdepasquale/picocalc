"""The toolkit's HTTP/1.0 client (pico_utils.http_module() returns it): the
call shape of micropython-lib requests, minus what made that one unsafe here.
requests 0.10.2 (frozen in the firmware) wraps TLS with CERT_NONE, and on a
redirect asks again with the same headers (API keys included, to any host,
even over http) and no timeout. Here:

- TLS is verified against the roots below whenever a request carries a
  credential (Authorization, X-Api-Key, X-Auth-Token) to a public host: the
  Anthropic and Miniflux keys, an AI endpoint's own key. Public content
  (feeds, weather) stays unverified: each
  verified handshake costs 1.4-3.7 s and 10-15 KB of heap on the device
  (measured 2026-10-11). The check needs the clock: it reads 2021 after
  power-on until NTP, and certificates are then "not yet valid".
- Redirects: three at most, the same timeout each hop, credential headers
  dropped when the scheme, host or port changes; a 307/308 that would carry
  the body there is refused.
- Bodies read through .content/.text/.json() are capped (max_bytes).

Upkeep: if a provider moves to a CA whose root is not below, its verified
requests fail with "certificate check failed" until the root is added."""

import gc

try:
    import ujson as json
except ImportError:
    import json


MODULE_VERSION = "2026-12-22.1"
USER_AGENT = "PicoCalc"
TIMEOUT = 15
MAX_BYTES = 65536  # what .content reads at most
MAX_REDIRECTS = 3
MAX_HEAD = 8192  # status line and headers
CREDENTIAL_HEADERS = ("authorization", "x-api-key", "x-auth-token", "proxy-authorization", "cookie")
_VERIFY_HEADERS = ("authorization", "x-api-key", "x-auth-token", "proxy-authorization")
_PRIVATE_SUFFIXES = (".local", ".lan", ".home", ".internal", ".home.arpa")

# Trust anchors, DER in base64, decoded only for a verified request.
_ROOTS = (
    # Google Trust Services LLC, GTS Root R1 (RSA 4096), until 2036-06-22
    (
    "MIIFVzCCAz+gAwIBAgINAgPlk28xsBNJiGuiFzANBgkqhkiG9w0BAQwFADBHMQswCQYDVQQG"
    "EwJVUzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIGA1UEAxMLR1RT"
    "IFJvb3QgUjEwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAwMDAwWjBHMQswCQYDVQQGEwJV"
    "UzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIGA1UEAxMLR1RTIFJv"
    "b3QgUjEwggIiMA0GCSqGSIb3DQEBAQUAA4ICDwAwggIKAoICAQC2EQKLHuOhd5s73L+UPreV"
    "p0A8of2C+X0yBoJx9vaMf/vo27xqLpeXo4xL+Sv2sfnOhB2x+cWX3u+58qPpvBKJXqeqUqv4"
    "IyfLpLGcY9vXmX7wCl7raKb0xlpHDU0QM+NOsROjyBhsS+z8CZDfnWQpJSMHobTSPS5g4M/S"
    "CYe7zUjwTcLCeoiKu7rPWRnWr4+wB7CeMfGCwcDfLqZtbBkOtdh+JhpFAz2weaSUKK0Pfybl"
    "qAj+lug8aJRT7oM6iCsVlgmy4HqMLnXWnOunVmSPlk9orj2XwoSPwLxAwAtcvfaHszVsrBhQ"
    "f4TgTM2S0yDpM7xSma8ytSmzJSq0SPly4cpk9+aCEI3oncKKiPo4Zor8Y/kB+Xj9e1x3+naH"
    "+uzfsQ55lVe0vSbv1gHR6xYKu44LtcXFilWr06zqkUspzBmkMiVOKvFlRNACzqrOSbTqn3yD"
    "sEB750Orp2yjj32JgfpMpf/VjsPOS+C12LOORc92wO1AK/1TD7Cn1TsNsYqiA94xrcx36m97"
    "PtbfkSIS5r762DL8EGMUUXLeXdYWk70paDPvOmbsB4om3xPXV2V4J95eSRQAogB/mqghtqmx"
    "lbCluQ0WEdrHbEg8QOB+DVrNVjzRlwW5y0vtOUucxD/SVRNuJLDWcfr0wbrM7Rv1/oFB2ACY"
    "PTrIrnqYNxgFlQIDAQABo0IwQDAOBgNVHQ8BAf8EBAMCAYYwDwYDVR0TAQH/BAUwAwEB/zAd"
    "BgNVHQ4EFgQU5K8rJnEaK0gnhS9SZizv8IkTcT4wDQYJKoZIhvcNAQEMBQADggIBAJ+qQibb"
    "C5u+/x6Wki4+omVKapi6Ist9wTrYggoGxval3sBOh2Z5ofmmWJyq+bXmYOfg6LEeQkEzCzc9"
    "zolwFcq1JKjPa7XSQCGYzyI0zzvFIoTgxQ6KfF2I5DUkzps+GlQebtuyh6f88/qBVRRiClmp"
    "IgUxPoLW7ttXNLwzldMXG+gnoot7TiYaelpkttGsN/H9oPM47HLwEXWdyzRSjeZ2axfG34ar"
    "J45JK3VmgRAhpuo+9K4l/3wV3s6MJT/KYnAK9y8JZgfIPxz88NtFMN9iiMG1D53Dn0reWVlH"
    "xYciNuaCp+0KueIHoI17eko8cdLiA6EfMgfdG+RCzgwARWGAtQsgWSl4vflVy2PFPEz0tv/b"
    "al8xa5meLMFrUKTX5hgUvYU/Z6tGn6D/Qqc6f1zLXbBwHSs09dR2CQzreExZBfMzQsNhFRAb"
    "d03OIozUhfJFfbdT6u9AWpQKXCBfTkBdYiJ23//OYb2MI3jSNwLgjt7RETeJ9r/tSQdirpLs"
    "QBqvFAnZ0E6yove+7u7Y/9waLd64NnHi/Hm3lCXRSHNboTXns5lndcEZOitHTtNCjv0xyBZm"
    "2tIMPNuzjsmhDYAPexZ3FL//2wmUspO8IFgV6dtxQ/PeEMMA3KgqlbbC1j+Qa3bbbP6MvPJw"
    "NQzcmRk13NfIRmPVNnGuV/u3gm3c"
    ),
    # Google Trust Services LLC, GTS Root R4 (ECDSA P-384): api.anthropic.com and openrouter.ai, leaf <- WE1 <- R4, until 2036-06-22
    (
    "MIICCTCCAY6gAwIBAgINAgPlwGjvYxqccpBQUjAKBggqhkjOPQQDAzBHMQswCQYDVQQGEwJV"
    "UzEiMCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIGA1UEAxMLR1RTIFJv"
    "b3QgUjQwHhcNMTYwNjIyMDAwMDAwWhcNMzYwNjIyMDAwMDAwWjBHMQswCQYDVQQGEwJVUzEi"
    "MCAGA1UEChMZR29vZ2xlIFRydXN0IFNlcnZpY2VzIExMQzEUMBIGA1UEAxMLR1RTIFJvb3Qg"
    "UjQwdjAQBgcqhkjOPQIBBgUrgQQAIgNiAATzdHOnaItgrkO4NcWBMHtLSZ37wWHO5t5GvWvV"
    "YRg1rkDdc/eJkTBa6zzuhXyiQHY7qca4R9gq55KRanPpsXI5nymfopjTX15YhmUPoYRlBtHc"
    "i8nHc8iMai/lxKvRHYqjQjBAMA4GA1UdDwEB/wQEAwIBhjAPBgNVHRMBAf8EBTADAQH/MB0G"
    "A1UdDgQWBBSATNbrdP9JNqPV2Py1PsVq8JQdjDAKBggqhkjOPQQDAwNpADBmAjEA6ED/g94D"
    "9J+uHXqnLrmvT/aDHQ4thQEd0dlq7A/Cr8deVl5c1RxYIigL9zC2L7F8AjEA8GE8p/SgguMh"
    "1YQdc4acLa/KNJvxn7kjNuK8YAOdgLOaVsjh4rsUecrNIdSUtUlD"
    ),
    # Internet Security Research Group, ISRG Root X1 (RSA 4096): Let's Encrypt, until 2035-06-04
    (
    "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"
    ),
    # Internet Security Research Group, ISRG Root X2 (ECDSA P-384): Let's Encrypt, until 2040-09-17
    (
    "MIICGzCCAaGgAwIBAgIQQdKd0XLq7qeAwSxs6S+HUjAKBggqhkjOPQQDAzBPMQswCQYDVQQG"
    "EwJVUzEpMCcGA1UEChMgSW50ZXJuZXQgU2VjdXJpdHkgUmVzZWFyY2ggR3JvdXAxFTATBgNV"
    "BAMTDElTUkcgUm9vdCBYMjAeFw0yMDA5MDQwMDAwMDBaFw00MDA5MTcxNjAwMDBaME8xCzAJ"
    "BgNVBAYTAlVTMSkwJwYDVQQKEyBJbnRlcm5ldCBTZWN1cml0eSBSZXNlYXJjaCBHcm91cDEV"
    "MBMGA1UEAxMMSVNSRyBSb290IFgyMHYwEAYHKoZIzj0CAQYFK4EEACIDYgAEzZvVn4CDCuwJ"
    "SvMWSj5cz3es3mcFDR0HttwW+1qLFNvicWDEukWVEYmO6gbf9yoWHKS5xcUy4APgHoIYOIvX"
    "RdgKam7mAHf7AlF9ItgKbppbd9/w+kHsOdx1ymgHDB/qo0IwQDAOBgNVHQ8BAf8EBAMCAQYw"
    "DwYDVR0TAQH/BAUwAwEB/zAdBgNVHQ4EFgQUfEKWrt5LSDv6kviejM9ti6lyN5UwCgYIKoZI"
    "zj0EAwMDaAAwZQIwe3lORlCEwkSHRhtFcP9Ymd70/aTSVaYgLXTWNLxBo1BfASdWtL4ndQav"
    "Ei51mI38AjEAi/V3bNTIZargCyzuFJ0nN6T5U6VR5CmD1/iQMVtCnwr1/q4AaOeMSQ+2b1tb"
    "FfLn"
    ),
    # ISRG, Root YE (ECDSA P-384): Let's Encrypt Gen Y, leaf <- YE1/YE2 <- Root YE, until 2045-09-02
    # (a Gen Y chain verifies even when a server no longer sends Root YE cross-signed by X2)
    (
    "MIIB2TCCAWCgAwIBAgIRAKQCa6LvbHwg1AR+XmWmk4AwCgYIKoZIzj0EAwMwLjELMAkGA1UE"
    "BhMCVVMxDTALBgNVBAoTBElTUkcxEDAOBgNVBAMTB1Jvb3QgWUUwHhcNMjUwOTAzMDAwMDAw"
    "WhcNNDUwOTAyMjM1OTU5WjAuMQswCQYDVQQGEwJVUzENMAsGA1UEChMESVNSRzEQMA4GA1UE"
    "AxMHUm9vdCBZRTB2MBAGByqGSM49AgEGBSuBBAAiA2IABDwS/6vhrcVqcbBo+wgdI3fwn9x7"
    "DNJJOY/lTOti0vkwuRN87RhEhTH17E7XyFjWsPYhIPt/wzOqxTd2b+4ZJNy9ID04YywF9U5z"
    "asDVyGSNErVNtz8uSGh5izW87j77GaNCMEAwDgYDVR0PAQH/BAQDAgEGMA8GA1UdEwEB/wQF"
    "MAMBAf8wHQYDVR0OBBYEFKPIJlqOoUzQNWP8myPIOq5W809WMAoGCCqGSM49BAMDA2cAMGQC"
    "MHhMr8N9LdL1VQKs9BdV81r76eXRB6mtjuNjzk6/lBsPNToWLTDzGYgtQKO1jl63uAIwGV7m"
    "onyF377c+MM1oqVNs17sgu7F9YKZwgLmVbeOMDbKAXHtKMDLbiGllCcs8f47"
    ),
)


# ── URLs and policy ─────────────────────────────


def _scheme(url):
    # The scheme of an absolute URL ("https"), or None: letters, digits and
    # "+-." before "://" (a Location like "/a?u=http://x" is relative).
    at = url.find("://")
    if at <= 0:
        return None
    for ch in url[:at]:
        if not (ch.isalpha() or ch.isdigit() or ch in "+-."):
            return None
    return url[:at].lower()


def split_url(url):
    """(scheme, host, port, path) of an http(s) URL; path without its "/"
    (the query stays in it)."""
    scheme = _scheme(url)
    if scheme is None:
        raise ValueError("not a URL")
    if scheme not in ("http", "https"):
        # no server text in messages: they are printed (pico_utils.clean)
        raise ValueError("unsupported scheme")
    rest = url[len(scheme) + 3 :]
    end = len(rest)
    for mark in "/?#":
        at = rest.find(mark)
        if 0 <= at < end:
            end = at
    hostport = rest[:end]
    path = rest[end + 1 :] if end < len(rest) and rest[end] == "/" else rest[end:]
    if path.startswith("#"):
        path = ""
    path = path.split("#", 1)[0]
    port = 443 if scheme == "https" else 80
    if ":" in hostport:
        hostport, number = hostport.rsplit(":", 1)
        if not number or [c for c in number if c not in "0123456789"]:
            raise ValueError("bad port in URL")  # a user:pass@, an IPv6 address
        port = int(number)
    if not hostport:
        raise ValueError("no host in URL")
    return scheme, hostport.lower(), port, path


def join_url(base, location):
    """Where a redirect's Location points, from the URL that answered."""
    if _scheme(location):
        return location
    scheme, host, port, path = split_url(base)
    default = 443 if scheme == "https" else 80
    origin = "{}://{}{}".format(scheme, host, "" if port == default else ":{}".format(port))
    if location.startswith("//"):
        return scheme + ":" + location
    if location.startswith("/"):
        return origin + location
    plain = path.split("?", 1)[0]
    if location.startswith("?"):
        return origin + "/" + plain + location
    folder = plain.rsplit("/", 1)[0] if "/" in plain else ""
    return origin + "/" + (folder + "/" if folder else "") + location


def is_private(host):
    """A host on the local network (no public CA vouches for it)."""
    host = host.lower()
    if host == "localhost" or "." not in host:
        return True
    for suffix in _PRIVATE_SUFFIXES:
        if host.endswith(suffix):
            return True
    parts = host.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        a, b = int(parts[0]), int(parts[1])
        return a in (10, 127) or (a == 172 and 16 <= b <= 31) or (a, b) in ((192, 168), (169, 254))
    return False


def must_verify(host, headers, verify=None):
    """verify=None: True when a credential goes to a public host."""
    if verify is not None:
        return bool(verify)
    if is_private(host):
        return False
    for name in headers:
        if name.lower() in _VERIFY_HEADERS:
            return True
    return False


def redirect_headers(headers, old_url, new_url):
    """The headers for the next hop: credentials stay only when scheme, host
    and port are the same (https -> http never keeps them)."""
    if split_url(old_url)[:3] == split_url(new_url)[:3]:
        return headers
    return dict((k, v) for k, v in headers.items() if k.lower() not in CREDENTIAL_HEADERS)


# Roots trusted for some hosts only, and the only one for them: (how the name
# starts, how it ends, root).
_HOST_ROOTS = (
    # USERTrust ECC Certification Authority (P-384), until 2038-01-18
    ("api.github.com", "api.github.com",
        "MIICjzCCAhWgAwIBAgIQXIuZxVqUxdJxVt7NiYDMJjAKBggqhkjOPQQDAzCBiDELMAkGA1UE"
        "BhMCVVMxEzARBgNVBAgTCk5ldyBKZXJzZXkxFDASBgNVBAcTC0plcnNleSBDaXR5MR4wHAYD"
        "VQQKExVUaGUgVVNFUlRSVVNUIE5ldHdvcmsxLjAsBgNVBAMTJVVTRVJUcnVzdCBFQ0MgQ2Vy"
        "dGlmaWNhdGlvbiBBdXRob3JpdHkwHhcNMTAwMjAxMDAwMDAwWhcNMzgwMTE4MjM1OTU5WjCB"
        "iDELMAkGA1UEBhMCVVMxEzARBgNVBAgTCk5ldyBKZXJzZXkxFDASBgNVBAcTC0plcnNleSBD"
        "aXR5MR4wHAYDVQQKExVUaGUgVVNFUlRSVVNUIE5ldHdvcmsxLjAsBgNVBAMTJVVTRVJUcnVz"
        "dCBFQ0MgQ2VydGlmaWNhdGlvbiBBdXRob3JpdHkwdjAQBgcqhkjOPQIBBgUrgQQAIgNiAAQa"
        "rFRaqfloI+d61SRvU8Za2EurxtW20eZzca7dnNYMYf3boIkDuAUU7FfO7l0/4iGzzvfUinng"
        "o4N+LZfQYcTxmdwlkWOrfzCjtHDix6EznPO/LlxTsV+zfTJ/ijTjeXmjQjBAMB0GA1UdDgQW"
        "BBQ64QmG1M8ZwpZ2dEl23OA1xmNjmjAOBgNVHQ8BAf8EBAMCAQYwDwYDVR0TAQH/BAUwAwEB"
        "/zAKBggqhkjOPQQDAwNoADBlAjA2Z6EWCNzklwBBHU6+4WMBzzuqQhFkoJ2UOQIReVx7Hfpk"
        "ue4WQrO/isIJxOzksU0CMQDpKmFHjFJKS04YcPbWRNZu9YO6bVi9JNlWSOrvxKJGgYhqOkbR"
        "qZtNyWHa0V1Xahg="
    ),
    # Grafana Cloud's metrics: DigiCert Global Root G2 (RSA 2048), until 2038-01-15
    ("prometheus-", ".grafana.net",
        "MIIDjjCCAnagAwIBAgIQAzrx5qcRqaC7KGSxHQn65TANBgkqhkiG9w0BAQsFADBhMQswCQYD"
        "VQQGEwJVUzEVMBMGA1UEChMMRGlnaUNlcnQgSW5jMRkwFwYDVQQLExB3d3cuZGlnaWNlcnQu"
        "Y29tMSAwHgYDVQQDExdEaWdpQ2VydCBHbG9iYWwgUm9vdCBHMjAeFw0xMzA4MDExMjAwMDBa"
        "Fw0zODAxMTUxMjAwMDBaMGExCzAJBgNVBAYTAlVTMRUwEwYDVQQKEwxEaWdpQ2VydCBJbmMx"
        "GTAXBgNVBAsTEHd3dy5kaWdpY2VydC5jb20xIDAeBgNVBAMTF0RpZ2lDZXJ0IEdsb2JhbCBS"
        "b290IEcyMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuzfNNNx7a8myaJCtSnX/"
        "RrohCgiN9RlUyfuI2/Ou8jqJkTx65qsGGmvPrC3oXgkkRLpimn7Wo6h+4FR1IAWsULecYxps"
        "MNzaHxmx1x7e/dfgy5SDN67sH0NO3Xss0r0upS/kqbitOtSZpLYl6ZtrAGCSYP9PIUkY92eQ"
        "q2EGnI/yuum06ZIya7XzV+hdG82MHauVBJVJ8zUtluNJbd134/tJS7SsVQepj5WztCO7TG1F"
        "8PapspUwtP1MVYwnSlcUfIKdzXOS0xZKBgyMUNGPHgm+F6HmIcr9g+UQvIOlCsRnKPZzFBQ9"
        "RnbDhxSJITRNrw9FDKZJobq7nMWxM4MphQIDAQABo0IwQDAPBgNVHRMBAf8EBTADAQH/MA4G"
        "A1UdDwEB/wQEAwIBhjAdBgNVHQ4EFgQUTiJUIBiV5uNu5g/6+rkS7QYXjzkwDQYJKoZIhvcN"
        "AQELBQADggEBAGBnKJRvDkhj6zHd6mcY1Yl9PMWLSn/pvtsrF9+wX3N3KjITOYFnQoQj8kVn"
        "NeyIv/iPsGEMNKSuIEyExtv4NeF22d+mQrvHRAiGfzZ0JFrabA0UWTW98kndth/Jsw1HKj2Z"
        "L7tcu7XUIOGZX1NGFdtom/DzMNU+MeKNhJ7jitralj41E6Vf8PlwUHBHQRFXGU7Aj64GxJUT"
        "Fy8bJZ918rGOmaFvE7FBcf6IKshPECBV1/MUReXgRPTqh5Uykw7+U0b6LJ3/iyK5S9kJRaTe"
        "pLiaWN0bfVKfjllDiIGknibVb63dDcY3fe0Dkhvld1927jyNxF1WW6LZZm6zNTflMrY="
    ),
)


# ── connection ──────────────────────────────────


def _roots(host):
    import binascii

    host = host.lower()
    for start, end, root in _HOST_ROOTS:
        if host.startswith(start) and host.endswith(end):
            return [binascii.a2b_base64(root)]
    return [binascii.a2b_base64(text) for text in _ROOTS]


def _clock_ready():
    # mbedtls checks validity dates: the clock must be set (one quiet NTP try)
    import pico_utils

    if pico_utils.clock_synced():
        return True
    try:
        import clock_ntp

        clock_ntp.sync_quiet(3)
    except Exception:
        pass
    return pico_utils.clock_synced()


def _wrap(sock, host, verify):
    import tls

    ctx = tls.SSLContext(tls.PROTOCOL_TLS_CLIENT)
    if verify:
        ctx.verify_mode = tls.CERT_REQUIRED
        for der in _roots(host):
            ctx.load_verify_locations(der)  # positional: the device rejects cadata=
    else:
        ctx.verify_mode = tls.CERT_NONE
    try:
        return ctx.wrap_socket(sock, server_hostname=host)
    except ValueError as error:  # mbedtls: "The certificate is not ..."
        text = " ".join(str(error).split())
        if "certif" in text.lower():
            raise ValueError("certificate check failed: " + text[:60])
        raise


def _connect(scheme, host, port, timeout, verify):
    # A stream with write/readline/read/readinto/close. Tests replace it.
    import socket

    if verify and not _clock_ready():
        raise OSError("clock not set: can't check the certificate")
    ai = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)[0]
    sock = socket.socket(ai[0], socket.SOCK_STREAM, ai[2])
    try:
        sock.settimeout(timeout)
        sock.connect(ai[-1])
        if scheme == "https":
            gc.collect()  # mbedtls wants ~20 KB of buffers
            sock = _wrap(sock, host, verify)
        return sock
    except BaseException:
        sock.close()
        raise


# ── responses ───────────────────────────────────


def _text(data):
    try:
        return str(data, "utf-8")
    except UnicodeError:
        return "".join(chr(b) if b < 128 else "?" for b in data)


class Response:
    def __init__(self, raw, status, reason, headers, max_bytes):
        self.raw = raw
        self.status_code = status
        self.reason = reason
        self.headers = headers
        self.encoding = "utf-8"
        self._max = max_bytes
        self._content = None

    def close(self):
        if self.raw is not None:
            try:
                self.raw.close()
            except Exception:
                pass
            self.raw = None

    @property
    def content(self):
        if self._content is None:
            try:
                self._content = read_body(self.raw, self.headers.get("content-length"), self._max)
            finally:
                self.close()
        return self._content

    @property
    def text(self):
        return _text(self.content)

    def json(self):
        return json.loads(self.content)


def read_body(raw, length, cap):
    """The body, cap bytes at most (ValueError past it)."""
    try:
        length = int(length) if length is not None else None
    except ValueError:
        length = None
    if length is not None and length > cap:
        raise ValueError("response too big")
    out = bytearray()
    while raw is not None and (length is None or len(out) < length):
        want = 1024 if length is None else min(1024, length - len(out))
        chunk = raw.read(want)
        if not chunk:
            break
        out.extend(chunk)
        if len(out) > cap:
            raise ValueError("response too big")
    return bytes(out)


def read_head(raw):
    """(status, reason, headers) from the stream; header names lowercase."""
    line = raw.readline(MAX_HEAD)  # capped: a line with no end would fill the heap
    used = len(line)
    if not line:  # closed before it said anything
        raise OSError("no answer")
    if not line.endswith(b"\n"):
        raise ValueError("response head too big" if used >= MAX_HEAD else "the answer is cut short")
    parts = line.split(None, 2)
    if len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
        raise ValueError("not an HTTP response")
    try:
        status = int(parts[1])
    except ValueError:
        raise ValueError("bad status line")
    reason = _text(parts[2].strip()) if len(parts) > 2 else ""
    headers = {}
    while True:
        line = raw.readline(MAX_HEAD - used + 1)
        used += len(line)
        if used > MAX_HEAD or len(headers) > 60:
            raise ValueError("response head too big")
        if not line or line in (b"\r\n", b"\n"):
            break
        if not line.endswith(b"\n"):
            raise ValueError("the answer is cut short")
        colon = line.find(b":")
        if colon > 0:
            headers[_text(line[:colon]).strip().lower()] = _text(line[colon + 1 :]).strip()
    return status, reason, headers


class _Chunked:
    # A body sent in chunks, read as one that is not: HTTP/1.0 was asked for,
    # but some devices (a Sonos) answer in 1.1 all the same.

    def __init__(self, raw):
        self.raw = raw
        self.left = 0  # of the chunk being read
        self.ended = False

    def readinto(self, buf):
        if self.ended:
            return 0
        if not self.left:
            line = self.raw.readline(64)
            if line in (b"\r\n", b"\n"):  # the end of the chunk before
                line = self.raw.readline(64)
            try:
                self.left = int(line.split(b";")[0], 16)
            except ValueError:
                raise ValueError("bad chunk")
            if self.left <= 0:
                self.ended = True
                return 0
        n = self.raw.readinto(memoryview(buf)[: min(len(buf), self.left)])
        if not n:
            raise ValueError("the answer is cut short")
        self.left -= n
        return n

    def read(self, size):
        buf = bytearray(size)
        return bytes(buf[: self.readinto(buf) or 0])

    def close(self):
        self.raw.close()


# ── requests ────────────────────────────────────


def _body(data, json_data):
    if json_data is not None:
        data = json.dumps(json_data)
    if isinstance(data, str):
        data = data.encode()  # bytes: Content-Length counts bytes, not characters
    return data


def _send(raw, method, host, port, scheme, path, headers, body):
    default = 443 if scheme == "https" else 80
    lines = ["{} /{} HTTP/1.0".format(method, path)]
    names = [k.lower() for k in headers]
    if "host" not in names:
        lines.append("Host: " + (host if port == default else "{}:{}".format(host, port)))
    if "user-agent" not in names:
        lines.append("User-Agent: " + USER_AGENT)
    lines.append("Connection: close")
    for name, value in headers.items():
        if name.lower() not in ("connection", "content-length"):
            lines.append("{}: {}".format(name, value))
    if body is not None:
        lines.append("Content-Length: {}".format(len(body)))
    raw.write(("\r\n".join(lines) + "\r\n\r\n").encode())
    if body:
        raw.write(body)


def request(method, url, data=None, json=None, headers=None, timeout=TIMEOUT, verify=None, max_bytes=MAX_BYTES, stream=None, **kwargs):
    """One HTTP request (following up to MAX_REDIRECTS redirects): a Response
    whose .raw streams the body, or .content/.text/.json() up to max_bytes.
    verify: None = verify TLS when a credential goes to a public host."""
    method = method.upper()
    headers = dict(headers or {})
    body = _body(data, json)
    if json is not None and not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = "application/json"
    for hop in range(MAX_REDIRECTS + 1):
        scheme, host, port, path = split_url(url)
        checked = scheme == "https" and must_verify(host, headers, verify)
        if not checked and verify is None and scheme == "http" and must_verify(host, headers, None):
            raise ValueError("refused: a key over plain http to " + host)
        raw = _connect(scheme, host, port, timeout, checked)
        try:
            _send(raw, method, host, port, scheme, path, headers, body)
            status, reason, got = read_head(raw)
        except BaseException:
            raw.close()
            raise
        if "chunked" in got.get("transfer-encoding", "").lower():
            raw = _Chunked(raw)
        location = got.get("location")
        if status not in (301, 302, 303, 307, 308) or not location:
            return Response(raw, status, reason, got, max_bytes)
        raw.close()
        if hop == MAX_REDIRECTS:
            break
        new_url = join_url(url, location)
        headers = redirect_headers(headers, url, new_url)
        # 303 turns anything but GET/HEAD into GET; 301/302 only POST (as browsers)
        if (status == 303 and method not in ("GET", "HEAD")) or (status in (301, 302) and method == "POST"):
            method, body = "GET", None
            headers = dict((k, v) for k, v in headers.items() if k.lower() != "content-type")
        elif body and split_url(url)[:3] != split_url(new_url)[:3]:
            # 307/308 would send the body (a question to the AI) on to a
            # server it was not meant for
            raise ValueError("refused: redirect with a body to " + split_url(new_url)[1])
        url = new_url
    raise ValueError("too many redirects")


def soap(url, service, action, arguments=(), timeout=5):
    """Call a UPnP action (a router's, a speaker's): the answer's XML as text.
    arguments: (name, value) pairs. OSError when it answers with an error."""
    body = "".join(["<{0}>{1}</{0}>".format(name, value) for name, value in arguments])
    body = (
        '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"'
        ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
        '<u:{0} xmlns:u="{1}">{2}</u:{0}></s:Body></s:Envelope>'
    ).format(action, service, body)
    headers = {"Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": '"{}#{}"'.format(service, action)}
    response = request("POST", url, data=body, headers=headers, timeout=timeout, max_bytes=16384)
    try:
        if response.status_code != 200:
            raise OSError("HTTP {}".format(response.status_code))
        return response.text
    finally:
        response.close()


def xml_value(text, name):
    """What the first <name> of some XML holds, "" if there is none. Entities
    stay as they are."""
    start = text.find("<" + name)
    while start >= 0 and text[start + len(name) + 1 : start + len(name) + 2] not in (">", " "):
        start = text.find("<" + name, start + 1)
    if start < 0:
        return ""
    start = text.find(">", start) + 1
    if start == 0 or text[start - 2 : start] == "/>":
        return ""
    end = text.find("</" + name + ">", start)
    return text[start:end] if end >= 0 else ""


def get(url, **kwargs):
    return request("GET", url, **kwargs)


def head(url, **kwargs):
    return request("HEAD", url, **kwargs)


def post(url, **kwargs):
    return request("POST", url, **kwargs)


def put(url, **kwargs):
    return request("PUT", url, **kwargs)


def delete(url, **kwargs):
    return request("DELETE", url, **kwargs)


# ── standard ────────────────────────────────────


def ver():
    print("pico_net:", MODULE_VERSION)
    return MODULE_VERSION


def help():
    print("-- pico_net (HTTP client) --")
    print("get(url, headers=..., timeout=15)")
    print("post(url, json=... or data=...)")
    print("verify=None: TLS checked when a key goes to a public host")
    print("r.status_code r.json() r.text r.raw r.close()")


def h():
    return help()
