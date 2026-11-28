"""Visitor scope: every TrustRoom state key is customer_id + visitor_id, so several people can use the same demo
customer at once without seeing each other's room.

The room creates a random id once per browser and sends it as `X-Visitor-Id`; the middleware sets it for the request
(header, else cookie, else a new server-made id that goes back in header and cookie). The id is not personal data and
is never logged in full; `short()` gives a log-safe prefix.
"""

from __future__ import annotations

import re
import secrets
import time
from contextvars import ContextVar
from pathlib import Path

HEADER = "x-visitor-id"
COOKIE = "tr_visitor"
MAX_AGE_HOURS = 48
MAX_FILES = 4000
_FORMAT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{2,63}")
_current: ContextVar[str] = ContextVar("visitor", default="")


def clean(raw: str | None) -> str | None:
    raw = (raw or "").strip()
    return raw if _FORMAT.fullmatch(raw) else None


def new() -> str:
    return "v-" + secrets.token_hex(16)


def current() -> str:
    return _current.get()


def set_current(visitor_id: str):
    return _current.set(visitor_id)


def reset(token) -> None:
    _current.reset(token)


def scope(customer_id: str) -> str:
    """Storage key of this customer for the current visitor (plain customer id only outside a request, e.g. unit tests)."""
    v = _current.get()
    return f"{customer_id}|{v}" if v else customer_id


def short(visitor_id: str | None = None) -> str:
    v = visitor_id if visitor_id is not None else _current.get()
    return (v[:6] + "…") if v else "-"


class Middleware:
    """Pure ASGI, so the context variable reaches sync and async endpoints alike."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope_, receive, send):
        if scope_["type"] != "http" or not scope_.get("path", "").startswith("/api/"):
            return await self.app(scope_, receive, send)
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope_.get("headers", [])
        }
        vid = clean(headers.get(HEADER))
        if not vid:
            for part in headers.get("cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == COOKIE:
                    vid = clean(value)
        made = vid is None
        vid = vid or new()
        token = _current.set(vid)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                extra = [
                    (b"x-visitor-id", vid.encode()),
                    (b"access-control-expose-headers", b"X-Visitor-Id"),
                ]
                if made:
                    https = scope_.get("scheme") == "https" or headers.get("x-forwarded-proto") == "https"
                    cookie = f"{COOKIE}={vid}; Path=/; Max-Age={7 * 86400}; SameSite=Lax; HttpOnly"
                    extra.append((b"set-cookie", (cookie + ("; Secure" if https else "")).encode()))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        try:
            await self.app(scope_, receive, send_with_id)
        finally:
            _current.reset(token)


def prune(root: Path, subdirs: tuple[str, ...], now: float | None = None) -> int:
    now = time.time() if now is None else now
    removed = 0
    for sub in subdirs:
        folder = root / sub
        if not folder.is_dir():
            continue
        files = []
        for f in folder.iterdir():
            try:
                files.append((f.stat().st_mtime, f))
            except OSError:
                pass
        files.sort(reverse=True)
        for i, (mtime, f) in enumerate(files):
            if i >= MAX_FILES or now - mtime > MAX_AGE_HOURS * 3600:
                f.unlink(missing_ok=True)
                removed += 1
    return removed
