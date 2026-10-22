"""Parse v2ray-style share URIs into Xray outbound JSON objects."""

import base64
import binascii
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

SUPPORTED = ("vless", "vmess", "trojan", "ss", "socks", "http")

_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$")
_IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


class ConfigError(ValueError):
    """Raised when a share URI cannot be turned into a usable outbound."""


def _b64decode(value):
    """Decode standard or URL-safe base64, tolerating missing padding."""
    cleaned = "".join(value.split())
    cleaned = cleaned.replace("-", "+").replace("_", "/")
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        return base64.b64decode(cleaned)
    except (binascii.Error, ValueError) as exc:
        raise ConfigError(f"invalid base64 payload: {exc}") from exc


def _clean_host(value):
    """Return host if it looks like a real hostname/IP, else ''.

    Some generated configs carry junk in the `host` parameter (e.g. a Telegram
    channel slug). Feeding that to SNI or the Host header breaks the handshake,
    so anything that is not plausibly a hostname is dropped.
    """
    if not value:
        return ""
    host = value.strip()
    if _HOSTNAME_RE.match(host) or _IPV4_RE.match(host):
        return host
    return ""


def _int(value, field, default=None):
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field} must be a number, got {value!r}") from exc


def _bool(value, default=False):
    if value in (None, ""):
        return default
    return str(value).lower() in ("1", "true", "yes", "on")


def _first(query, *keys, default=None):
    for key in keys:
        values = query.get(key)
        if values and values[0] != "":
            return values[0]
    return default


def _parse_list(value):
    if not value:
        return []
    return [item for item in (part.strip() for part in value.split(",")) if item]


def _tcp_settings(query, host):
    """Map headerType to the tcp header object, or None when it must be omitted.

    An empty tcpSettings object is not equivalent to leaving it out: xray then
    falls back to a header type of "tcp", which it rejects as unknown. So the
    key is only emitted when there is actually a header to configure.
    """
    header_type = (_first(query, "headerType", default="") or "none").lower()
    if header_type in ("none", ""):
        return None
    if header_type == "http":
        request = {
            "version": "1.1",
            "method": "GET",
            "path": [_first(query, "path", default="/") or "/"],
        }
        if host:
            request["headers"] = {"Host": [host]}
        return {"header": {"type": "http", "request": request}}
    return {"header": {"type": header_type}}


def _stream_settings(query, host):
    """Build streamSettings, covering tcp/ws/grpc/http(+xhttp) transports."""
    network = (_first(query, "type", "net", "network", default="tcp") or "tcp").lower()
    security = (_first(query, "security", default="none") or "none").lower()
    sni = _first(query, "sni", "peer", "servername", default="") or ""
    sni = _clean_host(sni) or host
    fingerprint = _first(query, "fp", "fingerprint", default="") or ""
    alpn = _parse_list(_first(query, "alpn", default="") or "")

    stream = {"network": network, "security": security}

    if network in ("tcp", "raw"):
        stream["network"] = "tcp"
        tcp = _tcp_settings(query, host)
        if tcp:
            stream["tcpSettings"] = tcp
    elif network == "ws":
        headers = {}
        if host:
            headers["Host"] = host
        stream["wsSettings"] = {
            "path": _first(query, "path", default="/") or "/",
            "headers": headers,
        }
    elif network in ("grpc", "gun"):
        stream["network"] = "grpc"
        grpc = {"serviceName": _first(query, "serviceName", "path", default="") or ""}
        if _first(query, "mode") == "multi":
            grpc["multiMode"] = True
        stream["grpcSettings"] = grpc
    elif network in ("http", "h2", "h3"):
        stream["network"] = "http"
        settings = {"path": _first(query, "path", default="/") or "/"}
        if host:
            settings["host"] = [host]
        stream["httpSettings"] = settings
    elif network == "xhttp":
        stream["network"] = "xhttp"
        stream["xhttpSettings"] = {
            "path": _first(query, "path", default="/") or "/",
            "host": host or "",
            "mode": _first(query, "mode", default="auto") or "auto",
        }
    elif network == "kcp":
        kcp = {
            "header": {"type": _first(query, "headerType", default="none") or "none"},
            "seed": _first(query, "seed", default="") or "",
        }
        if _first(query, "quicSecurity") in ("aes-128-gcm", "chacha20-poly1305"):
            kcp["security"] = _first(query, "quicSecurity")
        stream["kcpSettings"] = kcp
    elif network == "quic":
        stream["quicSettings"] = {
            "security": _first(query, "quicSecurity", default="none") or "none",
            "key": _first(query, "key", default="") or "",
            "header": {"type": _first(query, "headerType", default="none") or "none"},
        }
    else:
        raise ConfigError(f"unsupported transport: {network}")

    if security == "reality":
        public_key = _first(query, "pbk", "publicKey", default="") or ""
        if not public_key:
            raise ConfigError("reality requires a public key (pbk)")
        reality = {
            "show": _bool(_first(query, "allowInsecure", "show"), False),
            "fingerprint": fingerprint or "chrome",
            "serverName": sni,
            "publicKey": public_key,
        }
        spider_x = _first(query, "spx", "spiderX")
        reality["spiderX"] = spider_x if spider_x is not None else "/"
        short_id = _first(query, "sid", "shortId")
        if short_id:
            reality["shortId"] = short_id
        stream["realitySettings"] = reality
    elif security in ("tls", "xtls"):
        tls = {"serverName": sni, "allowInsecure": _bool(_first(query, "allowInsecure"), False)}
        if fingerprint:
            tls["fingerprint"] = fingerprint
        if alpn:
            tls["alpn"] = alpn
        stream["tlsSettings"] = tls
    elif security not in ("none", ""):
        raise ConfigError(f"unsupported security layer: {security}")

    return stream


def _endpoint(address, port):
    return {"address": address, "port": _int(port, "port")}


def _parse_vless(parts, query, fragment):
    user = unquote(parts.username or "")
    if not user:
        raise ConfigError("vless URI is missing the user id")
    address = _clean_host(parts.hostname or "")
    if not address:
        raise ConfigError(f"vless URI has an invalid address: {parts.hostname!r}")
    host = _clean_host(_first(query, "host", default="") or "")

    user_entry = {"id": user, "encryption": _first(query, "encryption", default="none") or "none"}
    flow = _first(query, "flow")
    if flow:
        user_entry["flow"] = flow

    return {
        "tag": "proxy",
        "protocol": "vless",
        "settings": {
            "vnext": [{**_endpoint(address, parts.port), "users": [user_entry]}]
        },
        "streamSettings": _stream_settings(query, host),
        "_remark": unquote(fragment or ""),
    }


def _parse_trojan(parts, query, fragment):
    password = unquote(parts.username or "")
    if not password:
        raise ConfigError("trojan URI is missing the password")
    address = _clean_host(parts.hostname or "")
    if not address:
        raise ConfigError(f"trojan URI has an invalid address: {parts.hostname!r}")
    host = _clean_host(_first(query, "host", default="") or "")

    return {
        "tag": "proxy",
        "protocol": "trojan",
        "settings": {
            "servers": [
                {**_endpoint(address, parts.port), "password": password, "level": 0}
            ]
        },
        "streamSettings": _stream_settings(query, host),
        "_remark": unquote(fragment or ""),
    }


def _parse_vmess(body):
    """vmess:// is base64 of a JSON blob (v2rayN format)."""
    try:
        data = json.loads(_b64decode(body).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"vmess payload is not valid base64 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("vmess payload must decode to a JSON object")

    address = _clean_host(data.get("add") or "")
    if not address:
        raise ConfigError(f"vmess payload has an invalid address: {data.get('add')!r}")
    user_id = data.get("id") or ""
    if not user_id:
        raise ConfigError("vmess payload is missing the user id")

    query = {
        "type": data.get("net") or "tcp",
        "headerType": data.get("type") or "none",
        "host": data.get("host") or "",
        "path": data.get("path") or "",
        "sni": data.get("sni") or "",
        "alpn": data.get("alpn") or "",
        "fp": data.get("fp") or "",
        "security": data.get("tls") or "none",
        "allowInsecure": data.get("allowInsecure") or "",
        "serviceName": data.get("path") or "",
        "mode": data.get("mode") or "",
    }
    user_entry = {
        "id": user_id,
        "security": data.get("scy") or "auto",
        "alterId": _int(data.get("aid"), "aid", 0),
    }
    if data.get("encryption"):
        user_entry["encryption"] = data["encryption"]

    return {
        "tag": "proxy",
        "protocol": "vmess",
        "settings": {
            "vnext": [
                {
                    **_endpoint(address, data.get("port")),
                    "users": [user_entry],
                }
            ]
        },
        "streamSettings": _stream_settings(query, _clean_host(query["host"])),
        "_remark": data.get("ps") or "",
    }


def _parse_shadowsocks(body, query, fragment):
    """ss:// supports both the legacy and SIP002 formats."""
    method = password = None
    address = port = None

    if "@" in body:
        userinfo, _, hostpart = body.rpartition("@")
        decoded = _b64decode(userinfo).decode("utf-8", "replace") \
            if not userinfo.startswith("ss:") else unquote(userinfo[3:])
        method, _, password = decoded.partition(":")
        address, port = _split_host_port(hostpart)
    else:
        decoded = _b64decode(body).decode("utf-8", "replace")
        method, _, rest = decoded.partition(":")
        password, _, hostpart = rest.rpartition("@")
        address, port = _split_host_port(hostpart)

    if not method or not password:
        raise ConfigError("shadowsocks URI is missing method or password")
    if not address or not port:
        raise ConfigError("shadowsocks URI has an invalid server address")

    return {
        "tag": "proxy",
        "protocol": "shadowsocks",
        "settings": {
            "servers": [
                {**_endpoint(address, port), "method": method, "password": password, "level": 0}
            ]
        },
        "_remark": unquote(fragment or ""),
    }


def _parse_socks(parts, query, fragment, scheme):
    user = unquote(parts.username or "")
    password = unquote(parts.password or "")
    address = _clean_host(parts.hostname or "")
    if not address:
        raise ConfigError(f"{scheme} URI has an invalid address")
    server = _endpoint(address, parts.port)
    if user:
        server["users"] = [{"user": user, "pass": password, "level": 0}]
    return {
        "tag": "proxy",
        "protocol": "socks",
        "settings": {"servers": [server]},
        "_remark": unquote(fragment or ""),
    }


def _split_host_port(value):
    """Split 'host:port', keeping bracketed IPv6 literals intact."""
    if value.startswith("["):
        closing = value.find("]")
        if closing == -1:
            raise ConfigError(f"malformed IPv6 address: {value!r}")
        host = value[1:closing]
        rest = value[closing + 1:]
        port = rest[1:] if rest.startswith(":") else ""
        return host, port
    host, sep, port = value.rpartition(":")
    if not sep:
        return host, ""
    return host, port


def split_uris(text, limit=None):
    """Split pasted clipboard text into individual share URIs.

    Handles three shapes people actually paste: one URI per line, URIs
    separated by any whitespace, and a whole base64 subscription blob. Comment
    lines (`#`-leading with no scheme) and blank lines are dropped.
    """
    return split_clipboard(text, limit)[0]


def split_clipboard(text, limit=None):
    """Like split_uris, but also reports how many pasted lines were not links.

    Silently dropping a line that failed to parse would leave the user
    wondering why "5 configs" turned into "4 results", so the count of
    non-link lines comes back alongside the links.
    """
    if not text or not text.strip():
        return [], 0

    candidates = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        candidates.append(stripped)

    # A single token with no scheme is probably a base64 subscription.
    if len(candidates) == 1 and "://" not in candidates[0]:
        try:
            decoded = _b64decode(candidates[0]).decode("utf-8")
        except (ConfigError, UnicodeDecodeError):
            decoded = ""
        if "://" in decoded:
            candidates = [line.strip() for line in decoded.splitlines() if line.strip()]

    uris = []
    skipped = 0
    seen = set()
    for candidate in candidates:
        # Count a whole non-link line once, not once per whitespace-separated
        # word, so "hello world" reads as 1 skipped line rather than 2.
        if "://" not in candidate:
            skipped += 1
            continue
        for piece in candidate.split():
            if piece in seen:
                continue
            seen.add(piece)
            uris.append(piece)
            if limit is not None and len(uris) >= limit:
                return uris, skipped
    return uris, skipped


def parse_uri(uri):
    """Convert a single v2ray share URI into an Xray outbound object.

    Supports vless://, vmess://, trojan://, ss://, socks:// and socks5://.
    Raises ConfigError with a human-readable message on bad input.
    """
    if not uri or not uri.strip():
        raise ConfigError("please paste a config URI")

    uri = uri.strip().split()[0]
    scheme = uri.split("://", 1)[0].lower() if "://" in uri else ""
    if scheme not in SUPPORTED:
        raise ConfigError(
            f"unsupported scheme {scheme or '(none)'!r}; "
            f"expected one of: {', '.join(SUPPORTED)}"
        )

    try:
        parts = urlsplit(uri)
    except ValueError as exc:
        raise ConfigError(f"could not parse URI: {exc}") from exc

    query = parse_qs(parts.query, keep_blank_values=False)
    fragment = parts.fragment

    if scheme == "vless":
        outbound = _parse_vless(parts, query, fragment)
    elif scheme == "trojan":
        outbound = _parse_trojan(parts, query, fragment)
    elif scheme == "vmess":
        outbound = _parse_vmess(uri.split("://", 1)[1].split("#", 1)[0])
    elif scheme == "ss":
        outbound = _parse_shadowsocks(uri.split("://", 1)[1].split("#", 1)[0], query, fragment)
    elif scheme in ("socks", "http"):
        outbound = _parse_socks(parts, query, fragment, scheme)
    else:  # pragma: no cover - scheme list and branches are kept in sync
        raise ConfigError(f"unsupported scheme: {scheme}")

    outbound["_uri_scheme"] = scheme
    return outbound
