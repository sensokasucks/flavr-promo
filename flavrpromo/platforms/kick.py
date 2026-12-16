"""
Kick for the go-live watcher: Kick's public API with an app sign-in (KICK_CLIENT_ID /
KICK_CLIENT_SECRET from kick.com → Settings → Developer → Create app; no user sign-in needed).

  POST id.kick.com/oauth/token                       client_credentials → app token
  GET  api.kick.com/public/v1/channels?slug=a&slug=b up to 50 per call: live or not, title,
                                                     category, viewers, start time, thumbnail

Kick has no schedule or VOD API, so Kick streams show on /live but not on /schedule. The community
calendar (flavrpromo/promo.py) uses ``channels`` too, and links a finished Kick stream to the
channel's videos page (kick.com/<name>/videos, a plain link, no API call).

VODs (Sen 2026-12-15, setting KICK_VODS, off by default): the ONE exception to "official APIs only".
Kick's official API has no videos endpoint, but the list its own videos page reads is plain JSON:

  GET  kick.com/api/v2/channels/<slug>/videos        every VOD of a channel, newest first, no paging,
                                                     no sign-in (Kick caches it up to ~4 h)
  GET  web.kick.com/api/v1/videos/<uuid>/thumbnail.jpeg   that VOD's own 1280 x 720 picture

Tested from Sen's home internet on 2026-12-15 (plain scripted requests, no Cloudflare block). The
watch link isn't in the answer; it is kick.com/<slug>/videos/<uuid> (``VOD_LINK``, checked by Sen).
Kick may change or block this without warning, so a failure only logs a line: the finished stream
then keeps the videos-page link, like before. Asked slowly: one channel every VOD_PAUSE seconds, by
``Watcher.run_kick_vods`` every KICK_VODS_EVERY_H hours (last KICK_VOD_DAYS days) and by
``Watcher.find_vod`` once when a Kick stream ends. No Kick account is involved.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import aiohttp

from . import UA, Live
from .twitch import chunks, iso_ts

log = logging.getLogger("flavrpromo.kick")
TOKEN_URL = "https://id.kick.com/oauth/token"
API = "https://api.kick.com/public/v1"
# VODs (unofficial, see the top of this file); the three addresses must stay as tested
VODS_URL = "https://kick.com/api/v2/channels/{slug}/videos"
VOD_LINK = "https://kick.com/{slug}/videos/{uuid}"
VOD_THUMB = "https://web.kick.com/api/v1/videos/{uuid}/thumbnail.jpeg"
VOD_PAUSE = 2.0         # seconds between two VOD-list requests (one channel each), to stay polite


def is_vod_link(url: str) -> bool:
    """True for one Kick VOD's watch link (kick.com/<slug>/videos/<uuid>), False for the channel
    (kick.com/<slug>) or its videos page (kick.com/<slug>/videos). Watcher._add_missed uses it to
    swap a live / placeholder link for the real VOD."""
    return "kick.com/" in (url or "") and "/videos/" in url and not url.rstrip("/").endswith("/videos")


def vod_time(text: str) -> Optional[float]:
    """Kick's "2026-12-14 21:15:58" (UTC, though it doesn't say so) or an ISO time → unix seconds."""
    text = str(text or "").strip()
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def parse_vods(slug: str, items: Any, min_sec: float = 0) -> List[Dict[str, Any]]:
    """The VOD list's JSON → [{started_at, ended_at, title, url, thumb, uuid}] (unix s), newest first as
    Kick sends it. Left out: a stream still live, private / pruned / not "public" videos, anything
    shorter than ``min_sec`` (KICK_VOD_MIN_MIN; Sen's own list had a 70-second one) and rows without
    a start time or uuid. ``duration`` is in MILLISECONDS. ``thumb`` is the VOD's own picture address
    (``VOD_THUMB``); the list's "thumbnail" field is the channel's, the same for every VOD, so unused."""
    out: List[Dict[str, Any]] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or it.get("is_live"):
            continue
        video = it.get("video") if isinstance(it.get("video"), dict) else {}
        uuid = str(video.get("uuid") or "").strip()
        if not uuid or not all(c.isalnum() or c == "-" for c in uuid) or len(uuid) > 64:
            continue
        if video.get("is_private") or video.get("is_pruned") or str(video.get("status") or "public") != "public":
            continue
        start = vod_time(it.get("start_time")) or vod_time(it.get("created_at"))
        try:
            length = float(it.get("duration") or 0) / 1000.0
        except (TypeError, ValueError):
            length = 0.0
        if start is None or length <= 0 or length < min_sec:
            continue
        out.append({"started_at": start, "ended_at": start + length, "title": str(it.get("session_title") or ""),
                    "url": VOD_LINK.format(slug=slug, uuid=uuid), "thumb": VOD_THUMB.format(uuid=uuid),
                    "uuid": uuid})
    return out


class Kick:
    platform = "kick"

    def __init__(self, http: aiohttp.ClientSession, client_id: str, client_secret: str):
        self.http = http
        self.client_id = client_id
        self.client_secret = client_secret
        self._token = ""
        self._token_until = 0.0
        # VODs (KICK_VODS): flavrpromo/__main__.py sets these from config.py
        self.vods_on = False                # KICK_VODS
        self.vod_min_sec = 300.0            # KICK_VOD_MIN_MIN, in seconds
        self._last_vod_call = 0.0           # monotonic s of the last VOD-list request (VOD_PAUSE)
        self._thumb_ok: Dict[str, bool] = {}    # VOD picture address → it loaded (only good answers kept)

    @property
    def ready(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @property
    def past_ready(self) -> bool:
        """May Watcher.backfill / find_vod ask for this platform's past streams? Only with KICK_VODS on
        (the list needs no keys, so this doesn't depend on ``ready``)."""
        return bool(self.vods_on)

    async def _pause(self) -> None:
        """Wait until VOD_PAUSE seconds have passed since the last VOD request."""
        wait = self._last_vod_call + VOD_PAUSE - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_vod_call = time.monotonic()

    async def vods(self, slug: str) -> List[Dict[str, Any]]:
        """Every VOD of one channel (``parse_vods``). Raises on a refusal / non-JSON answer (a Cloudflare
        page), which the callers log and skip."""
        slug = slug.strip().lower()
        if not slug or not all(c.isalnum() or c in "-_" for c in slug):
            return []
        await self._pause()
        async with self.http.get(VODS_URL.format(slug=slug),
                                 headers={"User-Agent": UA, "Accept": "application/json"}) as r:
            if r.status != 200:
                raise RuntimeError(f"Kick VOD list answered HTTP {r.status}")
            try:
                data = await r.json(content_type=None)
            except ValueError:
                raise RuntimeError("Kick VOD list wasn't JSON (blocked?)") from None
        return parse_vods(slug, data, self.vod_min_sec)

    async def thumb_ok(self, url: str) -> bool:
        """Does this VOD picture load (HTTP 200, an image)? A good answer is remembered for as long as the
        bot runs; a bad one is asked again next time (Kick may make the picture a little later)."""
        if self._thumb_ok.get(url):
            return True
        try:
            async with self.http.get(url, headers={"User-Agent": UA}) as r:
                ok = r.status == 200 and r.headers.get("Content-Type", "").startswith("image/")
        except Exception:
            ok = False
        if ok:
            self._thumb_ok[url] = True
        return ok

    async def past_streams(self, slug: str, since: float, until: float) -> List[Dict[str, Any]]:
        """Watcher.backfill: this channel's VODs that started in [since, until) (unix s), oldest first, the
        same shape as Twitch / YouTube's (started_at, ended_at, title, url, thumb). A VOD whose own
        picture doesn't load gets thumb "": backfill then takes the same stream's Twitch / YouTube
        picture (Sen 2026-12-15: Kick's own first, the others as the fallback)."""
        if not self.vods_on:
            return []
        out = []
        for v in reversed(await self.vods(slug)):
            if since <= v["started_at"] < until:
                if not await self.thumb_ok(v["thumb"]):
                    v = {**v, "thumb": ""}
                out.append(v)
        return out

    async def _app_token(self) -> str:
        if self._token and time.time() < self._token_until - 300:
            return self._token
        async with self.http.post(TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.client_secret,
                                                   "grant_type": "client_credentials"}) as r:
            data = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError(f"Kick sign-in refused (HTTP {r.status}): check KICK_CLIENT_ID / SECRET")
        self._token = str(data.get("access_token") or "")
        self._token_until = time.time() + float(data.get("expires_in") or 3600)
        return self._token

    async def channels(self, slugs: List[str]) -> List[Dict[str, Any]]:
        out = []
        for part in chunks(slugs, 50):
            for attempt in (1, 2):
                token = await self._app_token()
                async with self.http.get(API + "/channels", params=[("slug", s) for s in part],
                                         headers={"Authorization": f"Bearer {token}", "User-Agent": UA}) as r:
                    if r.status == 401 and attempt == 1:
                        self._token = ""
                        continue
                    if r.status != 200:
                        raise RuntimeError(f"Kick channels answered HTTP {r.status}")
                    out.extend((await r.json(content_type=None)).get("data") or [])
                    break
        return out

    async def resolve(self, handles: List[str]) -> Dict[str, Optional[Dict[str, str]]]:
        found = {str(c.get("slug") or "").lower(): c for c in await self.channels([h.lower().lstrip("@") for h in handles])}
        out: Dict[str, Optional[Dict[str, str]]] = {}
        for h in handles:
            c = found.get(h.lower().lstrip("@"))
            out[h] = {"platform_id": str(c.get("slug") or ""), "display": str(c.get("slug") or ""),
                      "avatar": ""} if c else None
        return out

    async def live(self, accounts: List[Dict[str, Any]]) -> Dict[str, Live]:
        slugs = [a["platform_id"] for a in accounts if a.get("platform_id")]
        out: Dict[str, Live] = {}
        for c in await self.channels(slugs) if slugs else []:
            st = c.get("stream") or {}
            if not st.get("is_live"):
                continue
            slug = str(c.get("slug") or "")
            out[slug] = {"title": str(c.get("stream_title") or ""), "game": str((c.get("category") or {}).get("name") or ""),
                         "viewers": int(st.get("viewer_count") or 0), "started_at": iso_ts(str(st.get("start_time") or "")),
                         "url": f"https://kick.com/{slug}", "thumb": str(st.get("thumbnail") or "")}
        return out
