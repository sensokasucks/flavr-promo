"""
FlaVR Promo's little web server on the home network (port LISTEN_PORT, default 3871).

  GET /health      {"ok": true}  (no password; Docker's health check)
  GET /live.json   {"owner_live": true | false | null,
                    "live": [{"name", "platforms", "since", "game", "owner"}],
                    "owner_streams": [{"started_at", "ended_at", "url", "vod_url"}]}
                   who the go-live watcher sees live right now, and the owner's streams that started
                   in the last OWNER_STREAMS_SEC (newest first; ended_at null while live). FlaVR Bot
                   reads this every minute (its PROMO_URL setting, flavrbot/promo_link.py): owner_live
                   keeps its "Stream Core stopped answering" alarm quiet after a stream and drives its
                   live mode when Core is off (with the owner's "game"); owner_streams gives its
                   after-stream recap the VOD link. null = no owner is followed (/friend add ... owner:
                   True). Change the shape only together with flavr-bot's promo_link.py.
  GET /export      a fresh copy of this bot's data for the TEST stack (docs/TEST_STACK.md): a plain
                   pack-up (flavrpromo/backup.py; never the stack's tokens or keys), made on the spot.
                   Only with the header "X-Promo-Key: <LINK_KEY>", and only when LINK_KEY is set on this
                   stack; otherwise 404, as if the page didn't exist. Reading only: nothing here can
                   change the live bot.
  GET /calendar... the calendar pages, picture, .ics feed and X Article (flavrpromo/web.py)

The calendar pages, /live.json and /health need no password: they are public anyway (stream titles and
times). Every request passes flavrpromo/guard.py first (Host must be a home-network address, changes
only from our own pages, SETTINGS_PASSWORD on the settings pages when set). Never forward the port on
the router. Before the split (2026-11-20) these pages were served by FlaVR Bot's Stream Core
listener on 3870; FlaVR Promo has its own port so both stacks can run on the same PC.

Who calls it: flavrpromo/__main__.py makes one ``Server``, appends web.add_routes to ``extra_routes``,
sets ``owner_live`` to the watcher's answer and calls ``start`` / ``stop``.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Optional

from aiohttp import web

from . import guard
from .store import Store

log = logging.getLogger("flavrpromo.server")
OWNER_STREAMS_SEC = 24 * 3600       # how far back /live.json lists the owner's streams (s)


class Server:
    def __init__(self, store: Store):
        self.store = store
        # the watcher's view of the owner: True live somewhere, False offline everywhere, None unknown
        # (set by flavrpromo/__main__.py to Watcher.owner_live)
        self.owner_live: Callable[[], Optional[bool]] = lambda: None
        # more pages on the same port: each is called with the aiohttp app (flavrpromo/web.py add_routes)
        self.extra_routes: List[Callable[[web.Application], None]] = []
        # /export (the test stack's "Copy from the live bot"): LINK_KEY and DATA_DIR, set by
        # flavrpromo/__main__.py. An empty key keeps the page off.
        self.link_key = ""
        self.data_dir = ""
        # the door check (flavrpromo/guard.py): extra Host names (PAGE_HOSTS + WEB_ADDRESS's host) and the
        # settings pages' password (SETTINGS_PASSWORD, "" = none), set by flavrpromo/__main__.py
        self.page_hosts: List[str] = []
        self.settings_password = ""
        self._runner: Optional[web.AppRunner] = None

    def app(self) -> web.Application:
        # 10 MB request bodies: the settings page's picture uploads (hosts.MAX_PICTURE 8 MB, flavrpromo/settings_page.py)
        app = web.Application(client_max_size=10 * 1024 * 1024,
                              middlewares=[guard.make_middleware(lambda: self.page_hosts,
                                                                 lambda: self.settings_password)])
        app.router.add_get("/health", self._health)
        app.router.add_get("/live.json", self._live)
        app.router.add_get("/export", self._export)
        for add in self.extra_routes:
            add(app)
        return app

    async def _health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def _export(self, request: web.Request) -> web.StreamResponse:
        given = request.headers.get("X-Promo-Key", "")
        if not self.link_key or not self.data_dir or not hmac.compare_digest(given.encode(), self.link_key.encode()):
            raise web.HTTPNotFound()
        from .backup import pack            # late: backup.py is only needed for this page
        with tempfile.TemporaryDirectory(prefix="flavr-export-") as tmp:
            # no passphrase = a plain archive WITHOUT settings.env: the copy can't carry secrets
            path = await asyncio.to_thread(pack, self.data_dir, tmp, "")
            resp = web.StreamResponse(headers={"Content-Type": "application/gzip",
                                               "Content-Disposition": f'attachment; filename="{path.name}"'})
            await resp.prepare(request)
            with Path(path).open("rb") as f:
                while chunk := f.read(1024 * 1024):
                    await resp.write(chunk)
            await resp.write_eof()
            return resp

    async def _live(self, request: web.Request) -> web.Response:
        owners = {p["id"] for p in self.store.people() if p.get("is_owner")}
        rows = []
        for r in self.store.live_now():
            plats = r.get("platforms")
            if isinstance(plats, str):
                try:
                    plats = json.loads(plats)
                except ValueError:
                    plats = []
            rows.append({"name": r.get("name"), "platforms": plats or [],
                         "since": float(r.get("started_at") or time.time()),
                         "game": r.get("game") or "", "owner": r.get("person_id") in owners})
        # the owner's recent streams, newest first, for FlaVR Bot's recap VOD link
        now = time.time()
        mine = [s for s in self.store.sessions_between(now - OWNER_STREAMS_SEC, now + 60) if s["person_id"] in owners]
        streams = [{"started_at": float(s["started_at"]),
                    "ended_at": float(s["ended_at"]) if s.get("ended_at") is not None else None,
                    "url": s.get("url") or "", "vod_url": s.get("vod_url") or ""} for s in reversed(mine)]
        return web.json_response({"owner_live": self.owner_live(), "live": rows, "owner_streams": streams})

    async def start(self, host: str, port: int) -> None:
        self._runner = web.AppRunner(self.app(), access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, host, port).start()
        log.info("Calendar pages on %s:%s", host, port)

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()
