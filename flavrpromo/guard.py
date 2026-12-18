"""
The door check of FlaVR Promo's web server (port LISTEN_PORT, default 3871): which requests may in.

Why (helper scan 2026-12-17, "port 3871 open to web pages and the home network"): the settings pages
can run any slash command as the owner, change the hosts' lines, point KoboldCpp somewhere else and
restore a database, and had no check at all. Two tricks worked from any web page open in a browser on
the home network:
  * a form on another site that POSTs to http://192.168.x.x:3871/settings/... (cross-site request), and
  * "DNS rebinding": an outside name that first points at the attacker, then at 127.0.0.1, so the
    browser thinks the bot's pages ARE that site and lets the page read and change them.

What this file does, for every request (``middleware``, installed by flavrpromo/server.py Server.app):
  1. Host check. The Host header must be one of: an IP address (127.0.0.1, 192.168.1.20, [::1] ...),
     "localhost", a home-network name without a dot ("sens-pc") or ending in .local / .lan /
     .home.arpa / .internal, the host of WEB_ADDRESS, or a name listed in PAGE_HOSTS. A rebinding attack
     always uses an outside name with dots, so it fails here (403). Applies to every page, /health too.
  2. Origin check on changes (POST and the like): a browser sends Origin (or at least Sec-Fetch-Site);
     it must be this same address. A form on another site is refused (403). Tools that send neither
     (curl, FlaVR Bot, the test stack's /export) are let through: they are not a browser page.
     Settings pages (``PRIVATE`` below) also refuse a cross-site GET unless it is a plain click on a link
     (Sec-Fetch-Mode navigate + Dest document): a picture tag or a script on another site can't make a
     settings page do anything, while a link in a Discord DM still opens.
  3. Optional password (SETTINGS_PASSWORD): when set, every page under ``PRIVATE`` asks for it with the
     browser's own sign-in box (HTTP Basic; any user name, only the password counts). The calendar
     pages, the OBS picture, .ics feed, /live.json and /health stay open (they only show public stream
     times). Off when empty, so nothing changes for a stack that hasn't set it.

Settings: PAGE_HOSTS (extra names, comma separated), SETTINGS_PASSWORD, WEB_ADDRESS (flavrpromo/config.py,
.env.example, docker-compose.yml; keep the four in step). Who calls ``middleware``: Server.app only.
Tests: tests/test_guard.py.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import ipaddress
import logging
from typing import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from aiohttp import web

log = logging.getLogger("flavrpromo.guard")

# Address beginnings of the owner-only pages (keep in step with the add_routes of settings_page.py,
# card_page.py, article_editor.py, tall_page.py, command_forms.py, collab_page.py, backup_page.py and
# host_picker.py). Everything else on the port is public stream info.
PRIVATE = ("/settings", "/hosts/")
# home-network name endings a public DNS name can't be made to use (mDNS, router names, RFC 8375)
HOME_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
REALM = 'Basic realm="FlaVR Promo settings", charset="UTF-8"'


def _host_only(value: str) -> str:
    """'192.168.1.5:3871' → '192.168.1.5', '[::1]:3871' → '::1', 'PC.Local' → 'pc.local'."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value[1:].split("]", 1)[0]
    if value.count(":") == 1:
        value = value.split(":", 1)[0]
    return value.rstrip(".")


def host_ok(host_header: str, extra: Iterable[str] = ()) -> bool:
    """True when the Host header names this PC the way a home-network visitor would (point 1 above).
    ``extra``: PAGE_HOSTS + the host of WEB_ADDRESS, already lower-case host names."""
    host = _host_only(host_header)
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True                     # a typed IP address can't be re-pointed by an outside DNS name
    except ValueError:
        pass
    if host == "localhost" or host in set(extra):
        return True
    if "." not in host:                 # "sens-pc": only the home network's own DNS / hosts file has those
        return True
    return host.endswith(HOME_SUFFIXES)


def _same_origin(request: web.Request) -> bool:
    """Point 2: does a browser say this request comes from our own pages? No browser headers = not a page."""
    origin = request.headers.get("Origin")
    if origin and origin != "null":
        parts = urlsplit(origin)
        return parts.netloc.lower() == request.host.lower()
    if origin == "null":                # sandboxed frames and some redirects: never our own pages
        return False
    site = request.headers.get("Sec-Fetch-Site", "")
    if site:
        return site in ("same-origin", "none")
    referer = request.headers.get("Referer", "")
    if referer:
        return urlsplit(referer).netloc.lower() == request.host.lower()
    return True                         # curl, FlaVR Bot, the test stack: no page behind them


def _plain_click(request: web.Request) -> bool:
    """A cross-site GET that is only someone following a link (opens the page; nothing hidden)."""
    return (request.headers.get("Sec-Fetch-Mode", "navigate") == "navigate"
            and request.headers.get("Sec-Fetch-Dest", "document") == "document")


def password_ok(request: web.Request, password: str) -> bool:
    """Point 3: the browser's sign-in box answer (Authorization: Basic ...), compared in constant time."""
    raw = request.headers.get("Authorization", "")
    if not raw.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(raw[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    given = decoded.split(":", 1)[1] if ":" in decoded else ""
    return hmac.compare_digest(given.encode(), password.encode())


def is_private(path: str) -> bool:
    return path == "/settings" or path.startswith(PRIVATE)


def make_middleware(extra_hosts: Callable[[], Iterable[str]], password: Callable[[], str]):
    """The aiohttp middleware for Server.app. Both arguments are read on every request, so the
    server's settings (Server.page_hosts / Server.settings_password) can be set after the app is made."""

    @web.middleware
    async def middleware(request: web.Request,
                         handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        if not host_ok(request.headers.get("Host", ""), extra_hosts()):
            log.warning("Refused a request for %s with Host %r (not a home-network address; add it to "
                        "PAGE_HOSTS if it is yours)", request.path, request.headers.get("Host", ""))
            raise web.HTTPForbidden(text="This address isn't one of this bot's own (PAGE_HOSTS).")
        private = is_private(request.path)
        if request.method not in SAFE_METHODS and not _same_origin(request):
            log.warning("Refused a %s to %s from another site (%s)", request.method, request.path,
                        request.headers.get("Origin") or request.headers.get("Referer") or "?")
            raise web.HTTPForbidden(text="Changes are only taken from this bot's own pages.")
        if private and request.method in SAFE_METHODS and not _same_origin(request) and not _plain_click(request):
            raise web.HTTPForbidden(text="Settings pages only open as a page of their own.")
        pw = password()
        if private and pw and not password_ok(request, pw):
            raise web.HTTPUnauthorized(headers={"WWW-Authenticate": REALM},
                                       text="This bot's settings need the SETTINGS_PASSWORD.")
        return await handler(request)

    return middleware


def hosts_from(web_address: str, page_hosts: str) -> list[str]:
    """PAGE_HOSTS ("a.example, b") + WEB_ADDRESS's host, lower case: the names ``host_ok`` also takes."""
    out = [h for h in (_host_only(x) for x in (page_hosts or "").split(",")) if h]
    if web_address:
        name = _host_only(urlsplit(web_address if "//" in web_address else "//" + web_address).netloc)
        if name:
            out.append(name)
    return out


__all__ = ["make_middleware", "host_ok", "password_ok", "hosts_from", "is_private", "PRIVATE"]
