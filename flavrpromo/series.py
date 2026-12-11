"""
Series for the website (Sen 2026-12-10, vtuberhq-site feature "videos"; its docs/SYNC.md "Series").

A series is a named set of videos shown as ONE card on a talent's website page, with its episodes in
order (a playthrough, a pre-recorded show, a set of VODs). Three kinds:

  playthrough  made by the bot, nothing to set up: every game a person streamed on PLAYTHROUGH_MIN or
               more days with a VOD (Just Chatting and the other NON_GAMES never count), its VODs
               oldest first as Part 1, 2, 3 ... (``playthroughs``, worked out at every push from the
               sessions + segments tables, PLAYTHROUGH_DAYS back). Id "g-" + 10 hex of the game's name,
               so it stays the same between pushes. The talent may hide one on the website (edit
               series_hide); hidden ids are kept in kv HIDDEN_KEY {person id: [ids]}.
  playlist     a YouTube playlist of the talent's OWN channel, brought in on My series (edit series_add
               with "playlist"). ``refresh`` (the watcher, data half) reads it: one playlists.list (1
               quota unit) to check whose it is, then playlistItems.list (1 unit per 50 videos, at most
               PLAYLIST_MAX) in the playlist's own order. Again every REFRESH_EVERY.
  manual       videos the talent linked together by hand on My series: links in their order (any
               https video link: YouTube, a Twitch VOD, ...). ``refresh`` asks YouTube once for the
               titles / dates of YouTube links the talent gave no title (videos.list, 1 unit per 50);
               sitelink fills the rest from what the bot already knows (its own VODs and uploads).

Quota (YOUTUBE_API_KEY, 10,000 free units a day): a playlist of 200 videos is 5 units every 12 hours;
SERIES_PER_ROUND rows at most per YouTube check. Nothing here touches Discord (the watcher half,
flavrpromo/link.py), and nothing here is per server: series are master-list facts like merch.

Rows: store table "series" (flavrpromo/store.py notes). The website's limits are the same numbers
(vtuberhq-site sitedata.SERIES_*); keep them in step.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any, Dict, List, Optional

from .store import Store

log = logging.getLogger("flavrpromo.series")

KINDS = ("playlist", "manual")          # the kinds a talent makes on the website (playthroughs are the bot's)
KEY_RE = re.compile(r"^s-[0-9a-f]{10}$")        # a series id made by the website (sitedata.new_series_id)
AUTO_RE = re.compile(r"^g-[0-9a-f]{10}$")       # an automatic playthrough's id (``auto_id``)
# a YouTube playlist id as the website sends it (it already took it out of a pasted link): a channel's
# own playlists start with "PL"
PLAYLIST_RE = re.compile(r"^PL[A-Za-z0-9_-]{10,40}$")
TITLE_MAX, BLURB_MAX, EP_TITLE_MAX, URL_MAX = 80, 300, 140, 300   # = vtuberhq-site sitedata SERIES_* limits
MAX_OWN = 10                    # series a talent can make (website sitedata.SERIES_MAX_OWN)
MAX_EPISODES = 60               # episodes a manual series holds / a push carries per series (sitedata.SERIES_MAX_EPISODES)
PLAYLIST_MAX = 200              # playlist videos read (4 playlistItems pages); the push sends the first MAX_EPISODES
HIDDEN_KEY = "site_series_hidden"     # kv {person id (str): [hidden playthrough ids]}; shared (store.SHARED_KEYS "site_")
# the talent's own episode order / numbers / titles (Sen 2026-12-11, the website's edit series_episodes):
# kv {"<person id>:<series id>": {"order": "date" | "list" | "", "fixes": [{url, n, title, skip}]}}; shared
# ("site_"). Kept here and sent back with the series as they are: the WEBSITE applies them
# (vtuberhq-site sitedata.arrange_episodes). Keyed by person too, because a playthrough's id is the game's.
FIXES_KEY = "site_series_fixes"
ORDERS = ("date", "list")       # = vtuberhq-site sitedata.SERIES_ORDERS ("" = the kind's default there)
NUMBER_MAX = 9999               # the highest episode number a talent may type (sitedata.EPISODE_NUMBER_MAX)
# the games a talent named for a stream themselves (Sen 2026-12-11, the website's edit stream_games):
# kv {person id (str): [{"at": unix s (the stream's start as the website showed it), "games": [names]}]};
# shared ("site_"). Read by sitelink._games_for (the push) and ``playthroughs``; entries older than
# STREAM_GAMES_DAYS are dropped when a new one is saved.
STREAM_GAMES_KEY = "site_stream_games"
STREAM_GAMES_DAYS = 400         # longer than PLAYTHROUGH_DAYS, so a playthrough keeps the talent's games
STREAM_GAMES_PER_PERSON = 200   # entries kept per person (the oldest go first)
PLAYTHROUGH_MIN = 3             # a game streamed with a VOD on at least this many streams = a playthrough
PLAYTHROUGH_DAYS = 365          # how far back playthroughs look (older VODs are often gone anyway)
MAX_AUTO = 6                    # playthroughs per person in a push, most episodes first
REFRESH_EVERY = 12 * 3600.0     # seconds: a playlist is read again this often; a manual series' titles once
SERIES_PER_ROUND = 4            # rows refreshed per YouTube check at most (the rest next check)


def auto_id(game: str) -> str:
    """A playthrough's id from its game's name (any case), the same at every push."""
    return "g-" + hashlib.sha1(game.strip().lower().encode()).hexdigest()[:10]


def youtube_id(url: str) -> str:
    """The video id of a YouTube link (watch?v=, youtu.be/, /shorts/, /live/), "" otherwise."""
    m = re.match(r"^https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)"
                 r"([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else ""


def playlist_id(text: str) -> str:
    """A playlist id from a pasted playlist link (...?list=PL...) or the bare id; "" when neither."""
    text = (text or "").strip()
    m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", text)
    pid = m.group(1) if m else text
    return pid if PLAYLIST_RE.match(pid) else ""


def clean_episodes(raw: Any) -> Optional[List[Dict[str, str]]]:
    """A manual series' episodes from the website: [{url (https), title (may be "")}], in order, at most
    MAX_EPISODES. None when anything is off (the whole edit is refused, nothing half-saved)."""
    if not isinstance(raw, list) or len(raw) > MAX_EPISODES:
        return None
    out = []
    for e in raw:
        if not isinstance(e, dict) or not isinstance(e.get("url"), str) or not isinstance(e.get("title", ""), str):
            return None
        url, title = e["url"].strip(), " ".join(e.get("title", "").split())
        if not url.startswith("https://") or len(url) > URL_MAX or any(c.isspace() for c in url) \
                or len(title) > EP_TITLE_MAX:
            return None
        out.append({"url": url, "title": title})
    return out


def hidden(store: Store) -> Dict[str, List[str]]:
    """kv HIDDEN_KEY: {person id (str): [playthrough ids they hid]}."""
    got = store.get(HIDDEN_KEY, {}) or {}
    return got if isinstance(got, dict) else {}


def set_hidden(store: Store, person_id: int, sid: str, hide: bool) -> None:
    """Hide or show one playthrough of one person (the website's series_hide)."""
    got = hidden(store)
    ids = [x for x in got.get(str(person_id), []) if x != sid]
    if hide:
        ids.append(sid)
    got[str(person_id)] = ids[-50:]
    store.put(HIDDEN_KEY, got)


# ── the talent's own episode order (website edit series_episodes) ──
def fixes(store: Store) -> Dict[str, Dict[str, Any]]:
    """kv FIXES_KEY: {"<person id>:<series id>": {"order", "fixes"}}."""
    got = store.get(FIXES_KEY, {}) or {}
    return got if isinstance(got, dict) else {}


def set_fixes(store: Store, person_id: int, sid: str, order: str, items: List[Dict[str, Any]]) -> None:
    """Keep (or with no order and no fixes, forget) one series' order + fixes, already checked by
    sitelink.EditApplier._series_episodes."""
    got = fixes(store)
    key = f"{int(person_id)}:{sid}"
    if order or items:
        got[key] = {"order": order, "fixes": items}
    else:
        got.pop(key, None)
    store.put(FIXES_KEY, got)


def forget_fixes(store: Store, person_id: int, sid: str) -> None:
    """A removed series' fixes go too (sitelink.EditApplier._series_remove)."""
    set_fixes(store, person_id, sid, "", [])


def clean_fix_list(raw: Any) -> Optional[List[Dict[str, Any]]]:
    """A series_episodes edit's "fixes": [{url (https), n (0..NUMBER_MAX), title (<= EP_TITLE_MAX), skip}], at
    most MAX_EPISODES, one per url. None when anything is off (the whole edit is refused)."""
    if not isinstance(raw, list) or len(raw) > MAX_EPISODES:
        return None
    out, seen = [], set()
    for f in raw:
        if not isinstance(f, dict):
            return None
        url, n, title, skip = f.get("url"), f.get("n", 0), f.get("title", ""), f.get("skip", False)
        if not isinstance(url, str) or not url.startswith("https://") or len(url) > URL_MAX or any(c.isspace() for c in url) \
                or url in seen or isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= NUMBER_MAX \
                or not isinstance(title, str) or not isinstance(skip, bool):
            return None
        title = " ".join(title.split())
        if len(title) > EP_TITLE_MAX:
            return None
        seen.add(url)
        if n or title or skip:
            out.append({"url": url, "n": n, "title": title, "skip": skip})
    return out


# ── the games a talent named for a stream (website edit stream_games) ──
def stream_games(store: Store) -> Dict[str, List[Dict[str, Any]]]:
    """kv STREAM_GAMES_KEY: {person id (str): [{"at", "games"}]}."""
    got = store.get(STREAM_GAMES_KEY, {}) or {}
    return got if isinstance(got, dict) else {}


def set_stream_games(store: Store, person_id: int, at: int, games: List[str], now: Optional[float] = None) -> None:
    """Keep the games of the stream starting at ``at`` (an empty list = back to what the platforms said),
    replacing an entry for the same time; old entries (STREAM_GAMES_DAYS) are dropped here."""
    now = time.time() if now is None else now
    got = stream_games(store)
    rows = [r for r in got.get(str(person_id), []) if int(r.get("at", 0)) != int(at)
            and int(r.get("at", 0)) >= now - STREAM_GAMES_DAYS * 86400]
    if games:
        rows.append({"at": int(at), "games": list(games)})
    got[str(person_id)] = sorted(rows, key=lambda r: r["at"])[-STREAM_GAMES_PER_PERSON:]
    store.put(STREAM_GAMES_KEY, got)


def games_at(entries: List[Dict[str, Any]], at: float, window: float) -> List[str]:
    """The games named for the stream nearest to ``at`` within ``window`` seconds ([] = none). The same
    rule as vtuberhq-site sitedata.nearest_stream, seen from the stream's side."""
    near = [r for r in entries if abs(float(r.get("at", 0)) - at) < window]
    return list(min(near, key=lambda r: abs(float(r["at"]) - at))["games"]) if near else []


def playthroughs(store: Store, now: float) -> Dict[int, List[Dict[str, Any]]]:
    """Every person's automatic playthroughs: {person id: [{id, kind "playthrough", title, game,
    episodes [{at, title, url, thumb}] oldest first, hidden}]}, most episodes first, at most MAX_AUTO.
    One stream that played two games is an episode of both. A stream whose games the talent named on the
    website (STREAM_GAMES_KEY, Sen 2026-12-11) counts for THOSE games instead of what the platform said.
    ``thumb`` = the platform picture's link (sitelink turns it into an automatic picture)."""
    from .games import NON_GAMES
    from .sitelink import MATCH_WINDOW
    rows = store.playthrough_vods(now - PLAYTHROUGH_DAYS * 86400)
    named = stream_games(store)
    swapped, done = [], set()
    for r in rows:
        mine = games_at(named.get(str(r["person_id"]), []), float(r["started_at"]), MATCH_WINDOW)
        if not mine:
            swapped.append(r)
        elif int(r["id"]) not in done:          # one row per named game, once per stream
            done.add(int(r["id"]))
            swapped += [dict(r, game=g) for g in mine]
    rows = swapped
    by: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        game = str(r["game"]).strip()
        if not game or game.lower() in NON_GAMES:
            continue
        k = (int(r["person_id"]), game.lower())
        s = by.setdefault(k, {"game": game, "eps": [], "seen": set()})
        if int(r["id"]) in s["seen"]:
            continue
        s["seen"].add(int(r["id"]))
        s["eps"].append({"at": int(r["started_at"]), "title": str(r.get("title") or ""), "url": str(r["vod_url"]),
                         "thumb": str(r.get("vod_thumb") or r.get("thumb") or "")})
    hid = hidden(store)
    out: Dict[int, List[Dict[str, Any]]] = {}
    for (pid, _), s in by.items():
        if len(s["eps"]) < PLAYTHROUGH_MIN:
            continue
        sid = auto_id(s["game"])
        out.setdefault(pid, []).append({"id": sid, "kind": "playthrough", "title": s["game"], "game": s["game"],
                                        "episodes": s["eps"], "hidden": sid in hid.get(str(pid), [])})
    for pid in out:
        out[pid] = sorted(out[pid], key=lambda x: -len(x["episodes"]))[:MAX_AUTO]
    return out


def _due(row: Dict[str, Any], now: float) -> bool:
    """Should ``refresh`` look at this row now? A new or changed one (state "waiting") always; a playlist
    again every REFRESH_EVERY; a manual one only when it has YouTube links without a title yet and its
    last look is REFRESH_EVERY old (a video that is gone keeps its blank title, so it isn't asked forever)."""
    if row["state"] == "waiting":
        return True
    if now - float(row.get("fetched_at") or 0) < REFRESH_EVERY:
        return False
    if row["kind"] == "playlist":
        return True
    return any(youtube_id(e.get("url", "")) and not e.get("got") for e in row["episodes"])


async def refresh(store: Store, youtube: Any, now: Optional[float] = None) -> int:
    """Read the playlists and fill in manual series' YouTube titles that are due (``_due``), at most
    SERIES_PER_ROUND. Called by flavrpromo/watcher.py after each YouTube check (the data half; needs
    YOUTUBE_API_KEY). Returns how many rows it looked at. A failure marks that row "error" with a note
    for the talent's My series page (state / note go to the website with the push)."""
    if youtube is None or not getattr(youtube, "api_key", ""):
        return 0
    now = time.time() if now is None else now
    todo = [r for r in store.series_all() if _due(r, now)][:SERIES_PER_ROUND]
    for row in todo:
        try:
            if row["kind"] == "playlist":
                await _read_playlist(store, youtube, row, now)
            else:
                await _fill_manual(store, youtube, row, now)
        except Exception as e:          # a quota or network problem: try again at the next REFRESH_EVERY
            log.info("Series %s: %s", row["key"], e)
            store.series_update(row["key"], fetched_at=now,
                                **({"state": "error", "note": "YouTube didn't answer. Trying again later."}
                                   if row["state"] == "waiting" else {}))
    return len(todo)


async def _read_playlist(store: Store, youtube: Any, row: Dict[str, Any], now: float) -> None:
    """One playlist series: is the playlist the talent's own (one of their YouTube channels, accounts
    table)? Then its videos in the playlist's order."""
    info = await youtube.playlist_info(row["playlist"])
    if info is None:
        store.series_update(row["key"], state="error", fetched_at=now,
                            note="That playlist wasn't found. Is it public or unlisted, not private?")
        return
    own = {a["platform_id"] for a in store.accounts("youtube") if int(a["person_id"]) == int(row["person_id"])}
    if info["channel_id"] not in own:
        store.series_update(row["key"], state="error", fetched_at=now, episodes=[],
                            note="That playlist belongs to another channel. Only playlists of your own "
                                 "YouTube channel (the one the bot follows) can be brought in.")
        return
    items = await youtube.playlist_items(row["playlist"], PLAYLIST_MAX)
    eps = [{"url": f"https://www.youtube.com/watch?v={v['video_id']}", "title": v["title"][:EP_TITLE_MAX],
            "at": int(v["at"] or 0), "thumb": v["thumb"], "got": True} for v in items]
    store.series_update(row["key"], state="ok", note="" if eps else "The playlist has no public videos yet.",
                        episodes=eps, fetched_at=now)


async def _fill_manual(store: Store, youtube: Any, row: Dict[str, Any], now: float) -> None:
    """One manual series: titles, dates and pictures of its YouTube links (what the talent typed wins)."""
    eps = [dict(e) for e in row["episodes"]]
    ids = list({youtube_id(e.get("url", "")) for e in eps} - {""})
    facts = await youtube.video_facts(ids) if ids else {}
    for e in eps:
        vid = youtube_id(e.get("url", ""))
        if vid:
            got = facts.get(vid)
            e["got"] = True
            if got:
                e["title"] = e.get("title") or got["title"][:EP_TITLE_MAX]
                e["at"], e["thumb"] = int(got["at"] or 0), got["thumb"]
    store.series_update(row["key"], state="ok", note="", episodes=eps, fetched_at=now)
