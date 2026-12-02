"""Shared HTTP/WebSocket origin, Host, and response header security helpers."""
from __future__ import annotations

from urllib.parse import urlparse

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "testserver"})
ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost"})
STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "DELETE", "PATCH"})

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "media-src 'self' blob:; "
    "connect-src 'self' ws://127.0.0.1:* wss://127.0.0.1:* ws://localhost:* wss://localhost:* https://*.desertant.com; "
    "worker-src 'self' blob:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": CSP_POLICY,
}


def is_allowed_host(host_header: str | None, allowed_port: int | None = None) -> bool:
    if not host_header:
        return False
    parsed = urlparse("http://" + host_header.strip())
    if parsed.hostname not in ALLOWED_HOSTS:
        return False
    if allowed_port is not None and parsed.port != allowed_port:
        return False
    return True


def is_allowed_origin(origin_header: str | None, allowed_port: int | None = None) -> bool:
    if not origin_header:
        return True
    parsed = urlparse(origin_header.strip())
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in ALLOWED_ORIGIN_HOSTS:
        return False
    if allowed_port is not None and parsed.port != allowed_port:
        return False
    return True


def is_allowed_fetch_site(fetch_site_header: str | None) -> bool:
    if not fetch_site_header:
        return True
    return fetch_site_header.strip().lower() in {"same-origin", "none"}
