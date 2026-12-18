"""
Go-live watcher: who of the people you follow (your FlaVR group, your other friends, yourself) is
live right now, on which platforms, and posts about it.

Each platform is checked on its own timer (TWITCH_EVERY_SEC 120, YOUTUBE_EVERY_SEC 600,
KICK_EVERY_SEC 180) through flavrpromo/platforms/. After every check ``reconcile()`` merges the
answers per PERSON, not per channel:

  * live on several platforms at once (multistreaming) = one session with several platforms;
  * the session ends END_GRACE (``end_grace``, setting END_GRACE_MIN, default 5 min; Sen 2026-12-15:
    ends used to take 15+ min to show; each talent may pick their own 5-15 min on the website, kv
    END_WAIT_KEY, ``grace_for``) after the last time any platform said live, and its end time
    is that last sighting (not when the watcher noticed). It only ends once the platforms the stream
    was on at that last sighting have been checked AFTER it, and so has every platform the person
    streams on that hasn't answered once since this watcher started: right after the bot starts,
    Twitch may answer minutes before YouTube, and "not on Twitch" must not end a YouTube stream that
    simply hasn't been looked at yet (a long redeploy did exactly that). A platform the person was
    NOT live on is not waited for (a Twitch-only stream no longer waits up to 10 min for YouTube);
  * offline everywhere and back = the same session ("1 restart"), so a crashed OBS doesn't post
    twice: within END_GRACE nothing ended at all; back within RESTART_GRACE (15 min) of the end
    (by the platform's start time) reopens the ended session, counts a restart and edits the card
    back to live (on_change), so a quicker end costs nothing when OBS comes back a few minutes later;
  * a "new" stream whose platform start time is before the person's last stream ended is that
    same stream: the old session is reopened instead of a second one being made
    (``merge_overlaps`` in flavrpromo/store.py also folds such pairs together once at start-up).

The main platform (the link and picture a post shows) is the person's own pick, else the first
live one of YouTube, Twitch, Kick.

Each finished stream gets its VOD looked up (``find_vod``: the Twitch archive, the YouTube
stream page itself, which becomes the VOD, or with KICK_VODS the Kick VOD) before ``on_end`` runs,
so the post and the weekly calendar can link it.

Upcoming streams for the calendar: ``refresh_schedules`` asks Twitch's schedule API for every
Twitch account every SCHEDULE_EVERY (6 h), and each YouTube check saves the waiting rooms it
found. Both land in the ``scheduled`` table; ``on_scheduled(person, item)`` is called for each
item the bot hadn't seen before (flavrpromo/calendar_post.py turns those into calendar pings).

Weeks the bot wasn't watching (it only knows what it saw live): ``backfill(start, end)`` asks
each platform for the streams that FINISHED in that time (Twitch past broadcasts, YouTube's uploads
list with real start / end times; Kick's VOD list only with KICK_VODS, flavrpromo/platforms/kick.py) and saves the ones the
watcher didn't already have as normal sessions marked source "vod". flavrpromo/calendar_post.py
calls it (``ensure_backfill``) for last week, at start-up, and before each review. A past stream that
overlaps a session the bot already has isn't added again, but a platform the live check missed is added
to that session, with its link and picture (``_add_missed``, owner 2026-12-01). Twitch's list
is free (rate limit only), so it is asked for everyone. YouTube's costs quota, so it is asked
only for ACTIVE people (owner 2026-11-20): someone the free checks saw stream or post a video in
those days (store.last_activity), and only once per new activity: kv "yt_backfill.<start>"
remembers {person id: when checked}. ``everyone=True`` (/calendar refresh by hand) asks everyone.

Kick VODs (Sen 2026-12-15, KICK_VODS): Kick puts a VOD on its list a while after the stream (its
list is cached up to ~4 h), so ``run_kick_vods`` runs ``backfill(only={"kick"})`` over the last
KICK_VOD_DAYS days every KICK_VODS_EVERY_H hours. That adds Kick streams the watcher missed, and
``_add_missed`` swaps a saved stream's Kick channel / videos-page link for its real VOD link.

After each YouTube check the website's series that are due are read too (flavrpromo/series.py
``refresh``: a talent's own playlists, the titles of videos they linked together), a few per check.

What happens on a change is the bot's business (flavrpromo/bot.py ``LivePoster``): ``on_start``
posts in the person's group channel and returns where, ``on_change`` edits it when the
platforms, title or game change (games of one stream: flavrpromo/games.py), ``on_end`` edits it to "was live" with the length and VOD. Sessions
are kept in the database (flavrpromo/store.py), which later rounds use for the weekly calendar.

People the website put on a break or graduated (flavrpromo/talent_status.py ``paused_ids``, Sen 2026-12-16) are
left out of every check, look-up, schedule and back-fill until their status is "active" again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from . import games
from .platforms.kick import is_vod_link
from .store import PLATFORMS, Store
from .talent_status import paused_ids    # website status (thread 2): hiatus / graduated people are not checked

log = logging.getLogger("flavrpromo.watcher")
# seconds: a stream that comes back this soon after it ended (its platform start time) is the same
# stream, reopened with one more restart (``_one``); also how close to "now" backfill leaves streams alone
RESTART_GRACE = 15 * 60.0
KICK_VOD_DAYS = 3               # run_kick_vods looks this many days back each time
# seconds offline on every platform before a stream counts as ended: the default of Watcher.end_grace,
# which flavrpromo/__main__.py sets from END_GRACE_MIN (config.py; 1-15 min)
END_GRACE = 5 * 60.0
# Each talent's own wait (Sen 2026-12-15, the website's My page "When a stream ends", edit talent_update
# "end_wait", flavrpromo/sitelink.py ``EditApplier._talent_update``): kv END_WAIT_KEY = {person id (text):
# minutes}, END_WAIT_MIN..END_WAIT_MAX; a person not in it uses end_grace. Shared by every server
# (store.SHARED_KEYS) and read by the Data half here. Same range as vtuberhq-site sitedata.END_WAIT_CHOICES.
END_WAIT_KEY = "end_wait"
END_WAIT_MIN, END_WAIT_MAX = 5, 15
BACKFILL_MERGE = 30 * 60.0     # backfill: one person's streams on two platforms this close = one multistream
SCHEDULE_EVERY = 6 * 3600.0     # Twitch schedule look-ups: one call per Twitch account this often

# on_start(person, session, infos) -> (channel id, message id) or ("", "")
OnStart = Callable[[Dict[str, Any], Dict[str, Any], Dict[str, Dict[str, Any]]], Awaitable[Tuple[str, str]]]
OnChange = Callable[[Dict[str, Any], Dict[str, Any], Dict[str, Dict[str, Any]]], Awaitable[None]]
OnEnd = Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[None]]
# on_scheduled(person, item): a newly seen upcoming stream {key, at, title, game, url, thumb, platform}
OnScheduled = Callable[[Dict[str, Any], Dict[str, Any]], Awaitable[None]]


def youtube_id(url: str) -> str:
    """"https://www.youtube.com/watch?v=abc12345678" → "abc12345678" ("" when it isn't one)."""
    if "watch?v=" not in (url or ""):
        return ""
    return url.split("watch?v=", 1)[1].split("&", 1)[0]


def is_vod_of(platform: str, url: str) -> bool:
    """Is ``url`` a real VOD link of that platform (not a channel page or Kick's videos-page stand-in)?
    Decides what goes in sessions.vod_links (find_vods, backfill, _add_missed, _kick_vod_in), which the website
    shows as one chip per platform on a stream's VOD card. Twitch: a /videos/<id> archive; YouTube: a watch link
    (the stream's own page is its VOD); Kick: ``platforms.kick.is_vod_link``."""
    url = str(url or "")
    if not url.startswith("https://"):
        return False
    if platform == "twitch":
        return "twitch.tv/videos/" in url
    if platform == "youtube":
        return bool(youtube_id(url))
    if platform == "kick":
        return is_vod_link(url)
    return False


def _vod_links(session: Dict[str, Any]) -> Dict[str, str]:
    """A session row's vod_links as a dict (the column holds JSON text; rows made in code may hold a dict).
    Anything unreadable counts as no links. Callers merge new links over it before update_session."""
    raw = session.get("vod_links") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            return {}
    return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def main_platform(person: Dict[str, Any], live_on: Dict[str, Any]) -> str:
    """The person's chosen main platform if it is live, else YouTube, Twitch, Kick in that order."""
    pick = person.get("main_platform") or ""
    if pick in live_on:
        return pick
    return next((p for p in PLATFORMS if p in live_on), "")


class Watcher:
    def __init__(self, store: Store, checkers: Dict[str, Any], every: Dict[str, int],
                 clock: Callable[[], float] = time.time):
        self.store = store
        self.checkers = {k: c for k, c in checkers.items() if c is not None}
        self.every = every
        self.last_filled = 0        # sessions the last backfill added a missed platform to (/calendar refresh says so)
        self._backfill_lock = asyncio.Lock()    # one backfill at a time (``backfill``)
        self.clock = clock
        # platform → {platform_id: Live}: the newest answer of each platform
        self.seen: Dict[str, Dict[str, Dict[str, Any]]] = {p: {} for p in PLATFORMS}
        self.last_check: Dict[str, float] = {}
        self.errors: Dict[str, str] = {}
        self.on_start: Optional[OnStart] = None
        self.on_change: Optional[OnChange] = None
        self.on_end: Optional[OnEnd] = None
        self.on_scheduled: Optional[OnScheduled] = None
        # seconds offline everywhere before a stream ends (END_GRACE_MIN, set by flavrpromo/__main__.py);
        # never longer than RESTART_GRACE, or a comeback after the end would be a new stream
        self.end_grace = END_GRACE
        self._lock = asyncio.Lock()
        # people whose open session saw no platform live at the last merge (a possible restart)
        self._gone: set[int] = set()
        # YouTube title → game guesses (flavrpromo/gameinfo.py GameInfo.guess; it remembers its answers
        # per title, so asking again is cheap); set by flavrpromo/__main__.py when Twitch keys are there
        self.guess_game: Optional[Callable[[str], Awaitable[str]]] = None
        self._guessing: set[str] = set()            # titles being guessed right now

    # ── checking ───────────────────────────────────────────────────────
    async def resolve_missing(self, platform: str) -> None:
        """Look up platform ids for accounts added without one (a new /friend add, or a failed look-up)."""
        checker = self.checkers.get(platform)
        paused = paused_ids(self.store)      # on a break / graduated on the website: not looked up
        todo = [a for a in self.store.accounts(platform) if not a["platform_id"] and a["person_id"] not in paused]
        if not checker or not todo:
            return
        found = await checker.resolve([a["handle"] for a in todo])
        for a in todo:
            info = found.get(a["handle"])
            if info and info.get("platform_id"):
                self.store.set_account_info(a["id"], info["platform_id"], info.get("display", ""), info.get("avatar", ""))

    async def check(self, platform: str) -> None:
        """Ask one platform who is live, then merge (reconcile)."""
        checker = self.checkers.get(platform)
        if not checker or not getattr(checker, "ready", True):
            return
        try:
            # looking up new channels on its own: one bad handle (a platform answering 400 for the whole
            # batch) must not stop the live checks of everyone already known (helper scan 2026-12-17)
            await self.resolve_missing(platform)
        except Exception as e:
            log.warning("%s channel look-up failed: %s", platform.title(), str(e) or type(e).__name__)
        try:
            paused = paused_ids(self.store)  # on a break / graduated on the website: not checked
            accounts = [a for a in self.store.accounts(platform) if a["platform_id"] and a["person_id"] not in paused]
            self.seen[platform] = await checker.live(accounts) if accounts else {}
            self.last_check[platform] = self.clock()
            self.errors.pop(platform, None)
        except Exception as e:      # keep the last answer; a platform hiccup is not "everyone went offline"
            self.errors[platform] = str(e) or type(e).__name__
            log.warning("%s check failed: %s", platform.title(), self.errors[platform])
            return
        if platform == "youtube":
            # the same check found the waiting rooms (scheduled streams); save them for the calendar
            upcoming = getattr(checker, "upcoming", {}) or {}
            self.record_uploads("youtube", accounts, getattr(checker, "new_uploads", {}) or {})
            # the free feed reads: when each person last posted anything (the reviews' activity flag)
            posted = getattr(checker, "posted", {}) or {}
            for a in accounts:
                if posted.get(a["platform_id"]):
                    self.store.note_activity(a["person_id"], posted[a["platform_id"]], now=self.clock())
            for a in accounts:
                items = [dict(i, key=i.get("video_id") or i.get("url")) for i in upcoming.get(a["platform_id"], [])
                         if i.get("at")]
                await self._save_scheduled(a["person_id"], "youtube", items)
            # the website's series (flavrpromo/series.py): read the playlists / video titles that are due
            try:
                from . import series
                await series.refresh(self.store, checker, self.clock())
            except Exception:
                log.exception("series refresh failed")
        await self.reconcile()

    async def _save_scheduled(self, person_id: int, platform: str, items: List[Dict[str, Any]]) -> None:
        new = self.store.replace_scheduled(person_id, platform, items, now=self.clock())
        if not new or not self.on_scheduled:
            return
        person = next((p for p in self.store.everyone() if p["id"] == person_id), None)
        for item in new:
            if person and float(item["at"]) > self.clock():
                try:
                    await self.on_scheduled(person, {**item, "platform": platform})
                except Exception:
                    log.exception("on_scheduled failed")

    def record_uploads(self, platform: str, accounts: List[Dict[str, Any]], found: Dict[str, List[Dict[str, Any]]]) -> int:
        """Save non-stream videos (``found``: {platform_id: [entry]}) for the reviews' "Also this week"
        (store table "uploads"). Returns how many were new."""
        new = 0
        for a in accounts:
            for u in found.get(a["platform_id"], []):
                new += self.store.add_upload(a["person_id"], platform, u["video_id"], u["kind"], u["at"], u.get("title") or "",
                                             u.get("url") or "", u.get("thumb") or "", float(u.get("length") or 0))
        return new

    async def refresh_schedules(self) -> None:
        """Twitch schedules of everyone followed (YouTube's come with each YouTube check), their
        Twitch uploads and highlights for the reviews, and their top clips of the week for the website
        (flavrpromo/clips.py)."""
        tw = self.checkers.get("twitch")
        if not tw or not getattr(tw, "ready", True) or not hasattr(tw, "schedule"):
            return
        paused = paused_ids(self.store)      # on a break / graduated on the website: no schedule look-ups
        for a in [a for a in self.store.accounts("twitch") if a["platform_id"] and a["person_id"] not in paused]:
            if hasattr(tw, "recent_uploads"):
                try:
                    found = await tw.recent_uploads(a["platform_id"], self.clock() - 8 * 86400)
                    self.record_uploads("twitch", [a], {a["platform_id"]: found})
                except Exception as e:
                    log.info("Twitch uploads for %s failed: %s", a["handle"], e)
            try:
                segs = await tw.schedule(a["platform_id"], limit=10)
            except Exception as e:
                log.info("Twitch schedule for %s failed: %s", a["handle"], e)
                continue
            items = [dict(s, key=s.get("key") or f"{a['platform_id']}:{int(s['at'])}",
                          url=s.get("url") or f"https://twitch.tv/{a['handle'].lstrip('@')}")
                     for s in segs if s.get("at")]
            await self._save_scheduled(a["person_id"], "twitch", items)
        # the website's "Top clips this week" (Sen 2026-12-16, flavrpromo/clips.py): one Get Clips call per account
        try:
            from . import clips
            await clips.refresh(self.store, tw, self.clock())
        except Exception:
            log.exception("Twitch clips refresh failed")

    async def run_schedules(self) -> None:
        """Background task (flavrpromo/__main__.py): refresh_schedules every SCHEDULE_EVERY, then the website's
        channel numbers (flavrpromo/counts.py: Twitch followers + YouTube subscribers; on its own so it runs even
        without a Twitch app)."""
        while True:
            try:
                await self.refresh_schedules()
            except Exception:
                log.exception("schedule refresh failed")
            try:
                from . import counts
                await counts.refresh(self.store, self.checkers.get("twitch"), self.checkers.get("youtube"),
                                     self.clock(), paused_ids(self.store))
            except Exception:
                log.exception("channel numbers refresh failed")
            await asyncio.sleep(SCHEDULE_EVERY)

    async def find_vod(self, person: Dict[str, Any], session: Dict[str, Any]) -> Tuple[str, str]:
        """(VOD link, VOD picture) of a finished stream: ``find_vods`` without the per-platform list."""
        url, pic, _all = await self.find_vods(person, session)
        return url, pic

    async def find_vods(self, person: Dict[str, Any], session: Dict[str, Any]) -> Tuple[str, str, Dict[str, str]]:
        """(VOD link, VOD picture, {platform: VOD link}) of a finished stream, trying the person's main platform
        first. Called by ``_one`` when a stream ends (sessions.vod_url / vod_thumb / vod_links).

        YouTube: the stream's own page is its VOD (picture: hqdefault.jpg). Twitch: the newest
        archive video (Helix videos). Kick: with KICK_VODS its VOD from the channel's list (started
        within 3 h of this stream), else the channel's videos page (``run_kick_vods`` swaps in the
        real VOD once Kick lists it).

        The link comes from the first platform that has one; the picture from the first that has one
        that loads, so a Kick VOD whose own picture doesn't load gets the same stream's YouTube / Twitch
        picture (Sen 2026-12-15). Every platform the stream was on is asked (Sen 2026-12-16: all three VODs on
        the website's card), so a stream on three platforms costs one Twitch archive look-up and one Kick list
        read more than before; the third value holds only real VOD links (not Kick's videos-page stand-in)."""
        try:
            links = json.loads(session.get("links") or "{}") if isinstance(session.get("links"), str) \
                else dict(session.get("links") or {})
        except ValueError:
            links = {}
        order = sorted(links, key=lambda p: (p != (person.get("main_platform") or "youtube"), PLATFORMS.index(p)
                                             if p in PLATFORMS else 9))
        url, picture, found = "", "", {}
        for p in order:
            got, pic = await self._vod_on(p, person, session, links)
            if got and is_vod_of(p, got):
                found[p] = got
            if not url and got:
                url, picture = got, pic
            elif url and not picture and pic:
                picture = pic       # the same stream's picture from another platform
        return url, picture, found

    async def _vod_on(self, p: str, person: Dict[str, Any], session: Dict[str, Any],
                      links: Dict[str, str]) -> Tuple[str, str]:
        """``find_vod`` on one platform: (VOD link, picture), either may be ""."""
        if p == "youtube":
            vid = youtube_id(links[p])
            if vid:
                return links[p], f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        elif p == "twitch" and "twitch" in self.checkers and hasattr(self.checkers["twitch"], "last_vod"):
            acc = next((a for a in person.get("accounts") or [] if a["platform"] == "twitch" and a["platform_id"]), None)
            if acc:
                try:
                    vod = await self.checkers["twitch"].last_vod(acc["platform_id"])
                except Exception as e:
                    log.info("Twitch VOD look-up failed: %s", e)
                    vod = None
                # only a VOD made at about this stream's start (not an older one)
                if vod and vod.get("url") and abs(float(vod.get("created_at") or session["started_at"])
                                                  - float(session["started_at"])) < 3 * 3600:
                    return vod["url"], vod.get("thumb") or ""
        elif p == "kick" and links[p]:
            kick = self.checkers.get("kick")
            acc = next((a for a in person.get("accounts") or [] if a["platform"] == "kick" and a["platform_id"]), None)
            if kick is not None and getattr(kick, "past_ready", False) and acc:
                try:
                    vods = await kick.vods(acc["platform_id"])
                except Exception as e:
                    log.info("Kick VOD look-up failed: %s", e)
                    vods = []
                start = float(session["started_at"])
                near = [v for v in vods if abs(v["started_at"] - start) < 3 * 3600]
                if near:
                    v = min(near, key=lambda v: abs(v["started_at"] - start))
                    return v["url"], v["thumb"] if await kick.thumb_ok(v["thumb"]) else ""
            return links[p].rstrip("/") + "/videos", ""
        return "", ""

    def _youtube_due(self, person_id: int, start: float, end: float, done: Dict[str, float]) -> bool:
        """backfill: ask YouTube (quota) about this person? Only when something of theirs happened in
        [start, end) after their last YouTube look-up for these days (``done``: {person id: unix s})."""
        last = self.store.last_activity(person_id, start, end)
        return last > 0 and last > float(done.get(str(person_id), 0))

    async def run_kick_vods(self, every_h: float) -> None:
        """Background task (flavrpromo/__main__.py, only with KICK_VODS): every ``every_h`` hours
        (KICK_VODS_EVERY_H) fill in the last KICK_VOD_DAYS days from Kick's VOD lists alone. The first
        run waits one round, so a restart doesn't ask Kick about everyone at once."""
        while True:
            await asyncio.sleep(max(1.0, every_h) * 3600)
            now = self.clock()
            try:
                await self.backfill(now - KICK_VOD_DAYS * 86400, now, only={"kick"})
            except Exception:
                log.exception("Kick VOD round failed")

    async def backfill(self, start: float, end: float, everyone: bool = False,
                       only: Optional[set] = None) -> int:
        """``_backfill`` one at a time (helper scan 2026-12-17). Callers: the calendar's ensure_backfill (through
        link.RemoteWatcher → the Data side's jobs in two containers), /calendar refresh and ``run_kick_vods``.
        Two fills of the same week at once both read "no session there yet" before either saved, so a past
        stream was saved twice; the second now waits and then sees the first one's sessions."""
        async with self._backfill_lock:
            return await self._backfill(start, end, everyone, only)

    async def _backfill(self, start: float, end: float, everyone: bool = False,
                        only: Optional[set] = None) -> int:
        """Fill [start, end) (unix s) with finished streams from the platforms' own lists; returns how
        many sessions were added. The same person on two platforms within BACKFILL_MERGE (or
        overlapping) = one multistream session. Anything that overlaps a session the bot already has
        is skipped, and so is anything that ended in the last RESTART_GRACE (it may still be live:
        the watcher owns that one). ``only``: ask just these platforms (``run_kick_vods``: {"kick"});
        None = all. A platform is asked only when its checker is ``past_ready`` (Kick: KICK_VODS) or,
        without that, ``ready``."""
        now = self.clock()
        known: Dict[int, List[Tuple[float, float]]] = {}
        rows: Dict[int, List[Dict[str, Any]]] = {}      # the saved sessions themselves, to add a missed platform to
        for s in self.store.sessions_between(start - 86400, end):
            known.setdefault(s["person_id"], []).append((float(s["started_at"]), float(s["ended_at"] or now)))
            rows.setdefault(s["person_id"], []).append(s)
        added = filled = 0
        done_key = f"yt_backfill.{int(start)}"      # YouTube look-ups already made for these days
        done = self.store.get(done_key, {}) or {}
        paused = paused_ids(self.store)      # on a break / graduated on the website: no YouTube look-ups
        for person in self.store.everyone():
            if person["id"] in paused:
                continue
            found: List[Dict[str, Any]] = []
            for a in person.get("accounts") or []:
                c = self.checkers.get(a["platform"])
                if not a.get("platform_id") or c is None or (only is not None and a["platform"] not in only) \
                        or not getattr(c, "past_ready", getattr(c, "ready", True)) or not hasattr(c, "past_streams"):
                    continue
                if a["platform"] == "youtube":
                    if not everyone and not self._youtube_due(person["id"], start, end, done):
                        continue            # quiet in these days, or already looked up since: no quota spent
                    done[str(person["id"])] = now
                try:
                    for v in await c.past_streams(a["platform_id"], start, end):
                        found.append({**v, "platform": a["platform"]})
                except Exception as e:      # one platform failing mustn't stop the rest
                    log.info("%s past streams for %s failed: %s", a["platform"].title(), person["name"], e)
            merged: List[Dict[str, Any]] = []
            for v in sorted(found, key=lambda v: v["started_at"]):
                if v["ended_at"] > now - RESTART_GRACE:
                    continue
                twin = next((m for m in merged if abs(m["started_at"] - v["started_at"]) < BACKFILL_MERGE
                             or (v["started_at"] < m["ended_at"] and m["started_at"] < v["ended_at"])), None)
                if twin:
                    twin["ended_at"] = max(twin["ended_at"], v["ended_at"])
                    twin["links"].setdefault(v["platform"], v["url"])
                    twin["thumbs"].setdefault(v["platform"], v.get("thumb") or "")
                    if v["platform"] not in twin["platforms"]:
                        twin["platforms"].append(v["platform"])
                    continue
                merged.append({**v, "platforms": [v["platform"]], "links": {v["platform"]: v["url"]},
                               "thumbs": {v["platform"]: v.get("thumb") or ""}})
            mine = known.get(person["id"], [])
            for m in merged:
                if any(m["started_at"] < b and a < m["ended_at"] for a, b in mine):
                    # the watcher saw this one (or an earlier backfill did); a platform it missed is added
                    filled += self._add_missed(person, rows.get(person["id"], []), m)
                    continue
                # the VOD link / picture of the person's main platform first (default YouTube)
                main = next((p for p in [person.get("main_platform") or "youtube", *PLATFORMS] if p in m["links"]))
                vod = m["links"][main]
                thumb = m["thumbs"][main] or next((t for t in m["thumbs"].values() if t), "")
                self.store.start_session(person["id"], m["started_at"], ended_at=m["ended_at"],
                                         last_seen=m["ended_at"], platforms=m["platforms"], links=m["links"],
                                         title=m["title"], url=vod, thumb=thumb, vod_url=vod, vod_thumb=thumb,
                                         vod_links={p: u for p, u in m["links"].items() if is_vod_of(p, u)},
                                         source="vod")
                mine.append((m["started_at"], m["ended_at"]))
                added += 1
        if only is None or "youtube" in only:
            self.store.put(done_key, done)      # (a Kick-only round leaves no "yt_backfill.<start>" row)
        if added or filled:
            log.info("Filled in %d past stream(s) and %d missed platform copy(ies) from the platforms", added, filled)
        if only is None:
            self.last_filled = filled           # /calendar refresh reports it; a Kick round mustn't change it
        return added

    def _add_missed(self, person: Dict[str, Any], saved: List[Dict[str, Any]], m: Dict[str, Any]) -> int:
        """backfill: a platform's past stream ``m`` (merged, {started_at, ended_at, platforms, links, thumbs})
        overlaps a session the bot already has. Owner 2026-12-01: Lulu's Nov 27 stream was on Twitch and
        YouTube, but the live check only ever saw Twitch, so the calendar had no YouTube link or picture and
        backfill skipped the YouTube copy as "already seen". Now each platform of ``m`` the session lacks is
        added (platforms + links), and when the session has no VOD picture, or the added platform is the
        person's main one (default YouTube, like ``find_vod``), its VOD link and picture are taken too.
        Start / end times are left alone (the watcher's are the real ones).
        Kick VODs (Sen 2026-12-15): a Kick copy the session already has, but only as the channel link the
        live check saw (or find_vod's videos-page stand-in), gets its real VOD link (``is_vod_link``); and
        when the session's VOD is still such a stand-in, or none, the Kick VOD becomes the session's VOD,
        with its own picture if it loaded (else the picture it had stays). Returns 1 if a session changed."""
        s = next((x for x in saved if m["started_at"] < float(x["ended_at"] or self.clock())
                  and float(x["started_at"]) < m["ended_at"]), None)
        if s is None or s.get("ended_at") is None:
            return 0                        # still open: the live watcher owns it
        try:
            plats = list(json.loads(s.get("platforms") or "[]")) if isinstance(s.get("platforms"), str) else list(s.get("platforms") or [])
            links = dict(json.loads(s.get("links") or "{}")) if isinstance(s.get("links"), str) else dict(s.get("links") or {})
        except ValueError:
            plats, links = [], {}
        new = [p for p in m["platforms"] if p not in plats]
        better = [p for p in m["platforms"] if p == "kick" and p in plats and is_vod_link(m["links"][p])
                  and not is_vod_link(links.get(p, ""))]
        if better:
            return self._kick_vod_in(s, plats, links, m)
        if not new:
            return 0
        plats = sorted(plats + new, key=lambda p: PLATFORMS.index(p) if p in PLATFORMS else 9)
        for p in new:
            links[p] = m["links"][p]
        fields: Dict[str, Any] = {"platforms": plats, "links": links,
                                  "vod_links": {**_vod_links(s), **{p: m["links"][p] for p in new if is_vod_of(p, m["links"][p])}}}
        main = person.get("main_platform") or "youtube"
        lead = main if main in new else next((p for p in new if m["thumbs"].get(p)), "")
        if lead and (main in new or not (s.get("vod_thumb") or s.get("thumb"))):
            fields.update(vod_url=m["links"][lead], url=m["links"][lead])
            if m["thumbs"].get(lead):
                fields.update(vod_thumb=m["thumbs"][lead], thumb=m["thumbs"][lead])
        self.store.update_session(int(s["id"]), **fields)
        s.update(fields, platforms=json.dumps(plats), links=json.dumps(links))     # a later copy sees this one
        return 1

    def _kick_vod_in(self, s: Dict[str, Any], plats: List[str], links: Dict[str, str], m: Dict[str, Any]) -> int:
        """``_add_missed``: put the Kick VOD of ``m`` on saved session ``s`` (its Kick link was the channel
        or the videos page), and make it the session's VOD when that was empty or a Kick stand-in. Other
        platforms ``m`` brings that ``s`` lacks are added too. Returns 1."""
        for p in m["platforms"]:
            if p not in plats:
                plats.append(p)
        plats.sort(key=lambda p: PLATFORMS.index(p) if p in PLATFORMS else 9)
        links = {**links, **{p: m["links"][p] for p in m["platforms"] if p not in links or p == "kick"}}
        fields: Dict[str, Any] = {"platforms": plats, "links": links,
                                  "vod_links": {**_vod_links(s), **{p: m["links"][p] for p in m["platforms"]
                                                                    if is_vod_of(p, m["links"][p])}}}
        vod = str(s.get("vod_url") or "")
        if not vod or ("kick.com/" in vod and not is_vod_link(vod)):
            fields.update(vod_url=m["links"]["kick"], url=m["links"]["kick"])
            # Kick's own picture first; if it didn't load, the same stream's picture from another platform
            # in ``m``, else whatever the session had
            pic = m["thumbs"].get("kick") or next((t for t in m["thumbs"].values() if t), "")
            if pic:
                fields.update(vod_thumb=pic, thumb=pic)
        self.store.update_session(int(s["id"]), **fields)
        s.update(fields, platforms=json.dumps(plats), links=json.dumps(links))
        return 1

    async def run_platform(self, platform: str) -> None:
        """The one-container bot's check loop for one platform (flavrpromo/__main__.py; the Data container uses
        link.run_checks). ``check`` keeps the last answer when a platform fails; a failure after that (the
        merge, e.g. "database is locked") is logged here and the loop goes on (helper scan 2026-12-17)."""
        while True:
            try:
                await self.check(platform)
            except Exception:
                log.exception("%s check round failed; trying again next round", platform.title())
            await asyncio.sleep(self.every.get(platform, 300))

    # ── merging ────────────────────────────────────────────────────────
    def live_on(self, person: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        out = {}
        for a in person.get("accounts") or []:
            info = self.seen.get(a["platform"], {}).get(a["platform_id"]) if a["platform_id"] else None
            if info:
                out[a["platform"]] = {**info, "display": a.get("display") or a["handle"], "avatar": a.get("avatar") or ""}
        return out

    def _guess(self, title: str) -> None:
        """Ask ``guess_game`` (flavrpromo/gameinfo.py GameInfo.guess, set by flavrpromo/__main__.py; None
        without Twitch keys) about a YouTube title in the background, once at a time per title."""
        if self.guess_game is None or not title.strip() or title in self._guessing:
            return
        self._guessing.add(title)

        async def run() -> None:
            try:
                await self.guess_game(title)
            except Exception:
                log.exception("game guess failed")
            finally:
                self._guessing.discard(title)
        asyncio.get_running_loop().create_task(run())

    def grace_for(self, person: Dict[str, Any], waits: Dict[str, Any]) -> float:
        """Seconds offline before ``person``'s stream ends: their own pick from the website (``waits`` =
        kv END_WAIT_KEY, minutes, END_WAIT_MIN..END_WAIT_MAX), else ``end_grace`` (END_GRACE_MIN)."""
        mins = waits.get(str(person["id"])) if isinstance(waits, dict) else None
        if isinstance(mins, int) and not isinstance(mins, bool) and END_WAIT_MIN <= mins <= END_WAIT_MAX:
            return mins * 60.0
        return self.end_grace

    async def reconcile(self) -> None:
        async with self._lock:
            now = self.clock()
            waits = self.store.get(END_WAIT_KEY) or {}     # the talents' own waits, read once a round
            for person in self.store.everyone():
                try:
                    await self._one(person, now, self.grace_for(person, waits))
                except Exception:
                    log.exception("watcher update for %s failed", person.get("name"))

    async def _one(self, person: Dict[str, Any], now: float, grace: Optional[float] = None) -> None:
        """One person's merge (``reconcile``). ``grace``: seconds offline before their stream ends
        (``grace_for``; None = end_grace)."""
        grace = self.end_grace if grace is None else grace
        live_on = self.live_on(person)
        open_s = self.store.open_session(person["id"])
        if live_on:
            main = main_platform(person, live_on)
            info = live_on[main]
            # the game: a platform's category, else from the YouTube title (flavrpromo/games.py detect_how);
            # nothing found keeps the one already on (an empty answer never ends a game)
            game, how = games.detect_how(self.store, person, live_on, main, now)
            if how in ("", "similar"):
                self._guess(str(info.get("title") or ""))   # IGDB in the background; the next round uses it
            game = game or (open_s or {}).get("game") or ""
            fields = {"last_seen": now, "platforms": sorted(live_on, key=PLATFORMS.index), "title": info.get("title", ""),
                      "links": {p: i.get("url", "") for p, i in live_on.items()},
                      "url": info.get("url", ""), "thumb": info.get("thumb", ""), "game": game,
                      "viewers": sum(int(i.get("viewers") or 0) for i in live_on.values())}
            if open_s:
                changed = (json.loads(open_s["platforms"]) != fields["platforms"] or open_s["title"] != fields["title"])
                # a new game mid-stream: a new segment (with its history tag) and a card edit
                changed = games.track(self.store, open_s["id"], person["id"], game, now) or changed
                if person["id"] in self._gone:
                    # it was offline everywhere and came back inside RESTART_GRACE: same stream, one restart
                    self._gone.discard(person["id"])
                    fields["restarts"] = int(open_s["restarts"]) + 1
                    changed = True
                self.store.update_session(open_s["id"], **fields)
                if changed and self.on_change:
                    await self.on_change(person, {**open_s, **fields}, live_on)
                return
            started = min([float(i["started_at"]) for i in live_on.values() if i.get("started_at")] or [now])
            last = self.store.last_session(person["id"])
            if last and last.get("ended_at") is not None and started < float(last["ended_at"]) + RESTART_GRACE:
                # the platform says this stream began before the last one "ended": it never did end
                # (missed while the bot was down / a platform hadn't been checked yet). Or it began within
                # RESTART_GRACE after that end: OBS came back after the (END_GRACE) end, one restart.
                # Either way, reopen it; on_change edits its "was live" card back to live.
                fields.update(ended_at=None, vod_url="", vod_thumb="")
                if started >= float(last["ended_at"]):
                    fields["restarts"] = int(last.get("restarts") or 0) + 1
                self.store.update_session(last["id"], **fields)
                games.track(self.store, last["id"], person["id"], game, now)
                if self.on_change:
                    await self.on_change(person, {**last, **fields}, live_on)
                return
            sid = self.store.start_session(person["id"], started, **{k: v for k, v in fields.items() if k != "last_seen"})
            self.store.update_session(sid, last_seen=now)
            games.track(self.store, sid, person["id"], game, started)     # the first game, tagged
            session = {**fields, "id": sid, "started_at": started, "restarts": 0}
            if self.on_start:
                channel, message = await self.on_start(person, session, live_on)
                if message:
                    self.store.update_session(sid, post_channel=str(channel), post_message=str(message))
        elif open_s and (now - float(open_s["last_seen"]) < min(grace, RESTART_GRACE)
                         or not self._may_end(person, open_s)):
            self._gone.add(person["id"])        # offline for now; a comeback counts as a restart
        elif open_s:
            self._gone.discard(person["id"])
            ended = {"ended_at": float(open_s["last_seen"])}
            ended["vod_url"], ended["vod_thumb"], ended["vod_links"] = await self.find_vods(person, open_s)
            self.store.update_session(open_s["id"], **ended)
            games.finish(self.store, open_s["id"], ended["ended_at"])
            if self.on_end:
                await self.on_end(person, {**open_s, **ended})

    def _may_end(self, person: Dict[str, Any], session: Dict[str, Any]) -> bool:
        """``_one``: may this open session end yet? Every platform (with a working checker) it was live on
        at its last sighting must have answered after that sighting, and so must every platform of the
        person's that hasn't answered once since this watcher started (after a restart the session's
        platform list may be only what the first platform to answer said). A platform the stream wasn't
        on and that has answered before is not waited for: it would have reopened the stream if live."""
        try:
            on = set(json.loads(session.get("platforms") or "[]"))
        except (TypeError, ValueError):
            on = set()
        on |= {a["platform"] for a in person.get("accounts") or [] if a["platform"] not in self.last_check}
        return self._all_checked_since(person, float(session["last_seen"]), on)

    def _all_checked_since(self, person: Dict[str, Any], since: float, only: Optional[set] = None) -> bool:
        """Has every platform this person streams on (with a working checker) answered after ``since``?
        ``only``: just these platforms (``_may_end``); None = all of them (``owner_live``)."""
        for a in person.get("accounts") or []:
            if only is not None and a["platform"] not in only:
                continue
            c = self.checkers.get(a["platform"])
            if c is not None and getattr(c, "ready", True) and self.last_check.get(a["platform"], 0) <= since:
                return False
        return True

    # ── reading (/live, /schedule, /status) ────────────────────────────
    def owner_live(self) -> Optional[bool]:
        """Is the streamer (people marked owner) live anywhere, as this watcher sees it? True / False,
        or None when it can't say (no owner followed, or no checker has answered for them in the last
        10 minutes). FlaVR Bot asks it through /live.json (flavrpromo/server.py) so Stream Core going quiet after a
        stream isn't an alarm; flavrpromo/pings.py skips quiet hours while it is True."""
        owners = [p for p in self.store.everyone() if p.get("is_owner") and p.get("accounts")]
        if not owners:
            return None
        if any(self.live_on(p) for p in owners):
            return True
        if not all(self._all_checked_since(p, self.clock() - 600) for p in owners):
            return None
        return False


    def status(self) -> Dict[str, Any]:
        return {"platforms": {p: {"ready": bool(getattr(c, "ready", True)), "last_check": self.last_check.get(p),
                                  "error": self.errors.get(p, "")} for p, c in self.checkers.items()},
                "people": len(self.store.everyone())}

    async def schedule(self, person: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Upcoming streams of one person: Twitch's schedule + YouTube's scheduled streams."""
        out: List[Dict[str, Any]] = []
        for a in person.get("accounts") or []:
            if not a["platform_id"]:
                continue
            if a["platform"] == "twitch" and "twitch" in self.checkers:
                try:
                    out += await self.checkers["twitch"].schedule(a["platform_id"])
                except Exception as e:
                    log.info("Twitch schedule failed: %s", e)
            if a["platform"] == "youtube" and "youtube" in self.checkers:
                out += list(getattr(self.checkers["youtube"], "upcoming", {}).get(a["platform_id"], []))
        now = self.clock()
        return sorted((s for s in out if s.get("at") and s["at"] > now - 3600), key=lambda s: s["at"])
