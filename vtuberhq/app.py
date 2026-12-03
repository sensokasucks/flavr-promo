"""
VTuberHQ's aiohttp web app.

  GET /              the landing page (any allowed host; group subdomains show it too for now)
  GET /privacy       the privacy page
  GET /robots.txt    allow all (live) / block all (SITE_TEST_MODE)
  GET /health        {"ok": true} for Docker's health check; answers on any host name
  GET /static/...    vtuberhq/static (stylesheet, icon)
  anything else      the 404 page

``page_headers`` (middleware) runs around every request: it refuses host names not in SITE_HOSTS
(404, except /health), and adds the security headers (CSP with no scripts at all, no framing, no
referrer to other sites) plus, in test mode, ``X-Robots-Tag: noindex``. A new route gets all of
this for free; a page that needs an outside script or frame (X timelines, later) must widen CSP
here on purpose.

Who calls it: vtuberhq/__main__.py (``make_app(Settings.from_env())``) and tests/test_vtuberhq.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Awaitable, Callable

from aiohttp import web

from . import pages
from .config import Settings
from .groups import group_for_request

STATIC_DIR = Path(__file__).parent / "static"
SETTINGS_KEY = web.AppKey("settings", Settings)

# no JavaScript, no outside pictures/fonts/frames in round 1: everything from our own address
CSP = ("default-src 'none'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@web.middleware
async def page_headers(request: web.Request,
                       handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
    settings: Settings = request.app[SETTINGS_KEY]
    if request.path != "/health" and not settings.host_allowed(request.host):
        # plain 404 without our page, so a stranger's domain pointed here shows nothing of ours
        raise web.HTTPNotFound(text="Not found")
    try:
        response = await handler(request)
    except web.HTTPNotFound:
        response = web.Response(text=pages.not_found_page(settings), status=404,
                                content_type="text/html")
    h = response.headers
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), interest-cohort=()")
    if request.path.startswith("/static/"):
        # the stylesheet and icon: an hour in browsers and Cloudflare's cache
        h.setdefault("Cache-Control", "public, max-age=3600")
    else:
        # pages: Cloudflare may keep them a minute, so a flood of visitors barely reaches the Nanode
        h.setdefault("Cache-Control", "public, max-age=60")
    if settings.test_mode:
        h["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _html(text: str) -> web.Response:
    return web.Response(text=text, content_type="text/html")


async def landing(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS_KEY]
    return _html(pages.landing_page(settings, group_for_request(request, settings)))


async def privacy(request: web.Request) -> web.Response:
    return _html(pages.privacy_page(request.app[SETTINGS_KEY]))


async def robots(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS_KEY]
    if settings.test_mode:
        return web.Response(text="User-agent: *\nDisallow: /\n")
    return web.Response(text="User-agent: *\nAllow: /\n")


async def health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


def make_app(settings: Settings) -> web.Application:
    # small request bodies: round 1 takes no uploads or forms at all
    app = web.Application(middlewares=[page_headers], client_max_size=64 * 1024)
    app[SETTINGS_KEY] = settings
    app.router.add_get("/", landing)
    app.router.add_get("/privacy", privacy)
    app.router.add_get("/robots.txt", robots)
    app.router.add_get("/health", health)
    app.router.add_static("/static/", STATIC_DIR, show_index=False, follow_symlinks=False)
    return app
