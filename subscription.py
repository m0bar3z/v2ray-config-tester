"""Import a bounded share-link list directly from a public HTTP(S) server."""

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit

from v2ray_uri import SUPPORTED, split_clipboard

MAX_BYTES = 320 * 1024
TIMEOUT = 15


class SubscriptionError(ValueError):
    """A message safe to display without exposing the subscription token."""


def _download(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.port == 0):
        raise SubscriptionError("Enter an HTTP or HTTPS subscription URL without login credentials.")
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    host = parts.hostname.encode("idna").decode("ascii")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for entry in addresses:
        ip = ipaddress.ip_address(entry[4][0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise SubscriptionError("Subscription URLs must resolve to public addresses.")

    # Connect to the checked address, keeping the original name for TLS and Host.
    # Never follow a redirect to another, unchecked destination.
    deadline = time.monotonic() + TIMEOUT
    conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    try:
        conn.sock = socket.create_connection(addresses[0][4][:2], timeout=TIMEOUT)
        if secure:
            conn.sock = ssl.create_default_context().wrap_socket(conn.sock, server_hostname=host)
        authority = f"[{host}]" if ":" in host else host
        if parts.port:
            authority += f":{port}"
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        conn.request("GET", path, headers={"Host": authority, "Connection": "close",
                                           "User-Agent": "v2ray-config-tester/1.0"})
        with conn.getresponse() as response:
            if 300 <= response.status < 400:
                raise SubscriptionError("Use the final subscription URL. Redirects are disabled.")
            if response.status != 200:
                raise SubscriptionError(f"Subscription server returned HTTP {response.status}.")
            data = bytearray()
            while time.monotonic() < deadline:
                chunk = response.read1(16384)
                if not chunk:
                    if response.length:
                        raise SubscriptionError("Incomplete subscription download.")
                    return data.decode("utf-8-sig")
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise SubscriptionError("Subscription exceeds 320 KiB.")
            raise TimeoutError()
    finally:
        conn.close()


def import_links(url):
    if not isinstance(url, str) or not url or len(url) > 8192 or any(c.isspace() for c in url):
        raise SubscriptionError("Enter a valid subscription URL.")
    try:
        text = _download(url)
    except SubscriptionError:
        raise
    except (OSError, ValueError, http.client.HTTPException):
        raise SubscriptionError("Could not download subscription. Check the URL and connection.") from None
    links, _ = split_clipboard(text)
    links = [link for link in links if link.partition("://")[0].lower() in SUPPORTED]
    if not links:
        raise SubscriptionError("No supported share links found in the subscription.")
    return links
