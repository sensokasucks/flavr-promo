"""
Collab streams (owner 2026-11-22: "detect an @mention of other friend/group (like FlaVR) and mark
that as a possible collab for me to confirm it, then we can give that a special highlight on the
calendars").

How it works
  1. Spotting (``scan``, every calendar tick in flavrpromo/calendar_post.py): each stream title of
     this week and next (live / past streams in the sessions table, upcoming ones in the scheduled
     table) is read for
       * an @mention: "@FlaVR", "@luluteala", "@Pippa" (``find``). It is matched to a group (its key or
         name) or a person the bot follows (name, a channel handle or display name, X handle). An @
         nobody here knows still counts ("@someone" = kind "handle"): collabs with outside streamers;
       * "w/", "with", "ft.", "feat.", "featuring" followed by the name of a person the bot follows
         ("cozy night w/ Lulu"). Only known people here, so "with friends" or "with chat" never count.
     Left out: the person themself (their own name or channels), their OWN group ("@FlaVR" in a FlaVR
     member's title is like the #flavr hashtag on every stream, not a collab), @everyone / @here.
     Hashtags (#flavr) are never read: they're on nearly every title.
  2. A stream with a mention gets a "suggested" row (store table collabs). The owner gets one DM per
     suggestion with Confirm / Not a collab buttons (flavrpromo/bot.py ``dm_collab``; the /pings kind
     "collab"; held during quiet hours), and it is listed on the web page /settings/collabs and by
     /collab list. Dismissed rows are never suggested again for that stream; a suggested row picks up
     new names when the title changes. When both streamers tag each other it's one question: the
     second row follows the first one's answer (``twins``).
  3. Confirmed rows (``mark``, from calendar.build_week) set ``Tile.collab`` to the partners' names; the
     partner's own tile at the same time (a person the bot follows) gets the first person's name too.
     Everything that draws the calendar shows it: the board picture and day / focus pictures
     (flavrpromo/render.py, a gold COLLAB ribbon and "with ..." line), the post's list
     (calendar_post.line), the copy-ready text (share.py) and the .ics feed (web.py).
  4. Hand-made collabs (owner 2026-12-01: "NiiCola and Cara Malone streamed together but i have no way
     to mark that", "mark people outside of who the bot follows to make things more fair", "link
     multiple streams as part of a collab"): a collab_links row joins any streams the owner picks
     (``link_streams``: the web page's tick boxes, /collab add) and carries TAGS, people tagged by hand
     with an optional channel link, whether the bot follows them or not. The streams of one collab can
     start and end at different times (owner 2026-12-01), so each stream keeps its own row and start
     time; nothing is matched by time inside a link. ``refresh_link`` gives every member the others'
     names + the tags as partners, so ``mark`` highlights each of them. When the owner types a followed
     person as a partner (or confirms a title that names one), that person's stream OVERLAPPING in time
     is linked too (``overlapping``), whatever its start.

Settings (kv): "collab_detect" false = no spotting (confirmed ones still show). Matching window: a
collab row belongs to the person's stream that starts within calendar.MATCH_WINDOW of its ``at``, so a
confirmed scheduled stream stays confirmed when it goes live.

Who calls it: calendar.py ``build_week`` (``mark``), calendar_post.py ``CalendarPoster.collab_tick``
(``scan`` + the DMs), bot.py (/collab, the DM buttons), collab_page.py (the web page).
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterable, List, Optional

from . import groups
from .store import Store

SCAN_BACK = 86400.0            # scan from yesterday (a stream that's on now may have started then) ...
SCAN_AHEAD = 14 * 86400.0      # ... to two weeks ahead (this week's board and next week's)
SKIP_HANDLES = {"everyone", "here", "channel", "youtube", "twitch", "kick", "x", "twitter"}

# "@name": letters, digits, _ . - (YouTube handles allow . and -); not inside an e-mail address
MENTION = re.compile(r"(?<![\w@])@([A-Za-z0-9][\w.\-]{0,38}[A-Za-z0-9_]|[A-Za-z0-9])")
# "w/ Lulu", "with Lulu", "ft. Lulu", "feat Lulu", "featuring Lulu": the words that follow are tried
# against known people only (``_after_with``)
WITH = re.compile(r"(?i)(?:(?<![\w])w/|\bwith\b|\bft\b\.?|\bfeat\b\.?|\bfeaturing\b)\s*@?")
WITH_WORDS = 4                 # names up to this many words ("Mumkey Dee", "Cara Malone")


def norm(text: str) -> str:
    """Lower case letters and digits only, for matching: "Cara Malone" = "caramalone" = "@CaraMalone"."""
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


class Index:
    """Everyone a title could mention, by normalised name. Built once per scan from store.people()
    and the groups (flavrpromo/groups.py)."""

    def __init__(self, people: Iterable[Dict[str, Any]], group_keys: Iterable[str]):
        self.people: Dict[str, Dict[str, Any]] = {}       # normalised name / handle → partner dict
        self.groups: Dict[str, Dict[str, Any]] = {}
        self.own: Dict[int, set] = {}                      # person id → their own normalised names
        self.group_of: Dict[int, str] = {}
        for g in group_keys:
            if g == "community":                           # the self-promo board (promo.py), not a team
                continue
            part = {"kind": "group", "key": g, "name": groups.name(g)}
            for n in (g, groups.name(g)):
                if norm(n):
                    self.groups[norm(n)] = part
        for p in people:
            names = {p.get("name") or "", p.get("x_handle") or ""}
            for a in p.get("accounts") or []:
                names |= {a.get("handle") or "", a.get("display") or ""}
            keys = {norm(n.lstrip("@")) for n in names} - {""}
            self.own[int(p["id"])] = keys
            self.group_of[int(p["id"])] = p.get("grp") or ""
            part = {"kind": "person", "key": int(p["id"]), "name": p["name"]}
            for k in keys:
                self.people.setdefault(k, part)

    def mention(self, handle: str) -> Dict[str, Any]:
        """What "@handle" points at: a person, a group, or an unknown handle."""
        k = norm(handle)
        return self.people.get(k) or self.groups.get(k) or {"kind": "handle", "key": handle.lower(), "name": "@" + handle}


def _after_with(text: str, index: Index) -> Optional[Dict[str, Any]]:
    """The known person named right after "w/" / "with" / "ft.": the longest run of up to WITH_WORDS
    words that matches a person's name or handle. None when it's no one the bot follows."""
    words = re.findall(r"[\w.\-']+", text[:80])
    for n in range(min(WITH_WORDS, len(words)), 0, -1):
        part = index.people.get(norm("".join(words[:n])))
        if part:
            return part
    return None


def find(title: str, person_id: int, index: Index) -> List[Dict[str, Any]]:
    """The collab partners a stream title names (see the module notes), in title order, no repeats.
    ``person_id``: whose stream it is (they and their own group are left out)."""
    title = title or ""
    out: List[Dict[str, Any]] = []
    own = index.own.get(person_id, set())
    own_group = index.group_of.get(person_id, "")

    def keep(part: Optional[Dict[str, Any]]) -> None:
        if not part:
            return
        if part["kind"] == "person" and int(part["key"]) == person_id:
            return
        if part["kind"] == "group" and part["key"] == own_group:
            return
        if part["kind"] == "handle" and (norm(part["key"]) in own or part["key"] in SKIP_HANDLES):
            return
        if not any(p["kind"] == part["kind"] and p["key"] == part["key"] for p in out):
            out.append(dict(part))

    hits = [(m.start(), "@", m.group(1)) for m in MENTION.finditer(title)]
    hits += [(m.end(), "w", title[m.end():]) for m in WITH.finditer(title)]
    for _, how, text in sorted(hits, key=lambda h: h[0]):
        keep(index.mention(text) if how == "@" else _after_with(text, index))
    return out


def names(partners: List[Dict[str, Any]]) -> List[str]:
    return [p.get("name") or "" for p in partners if p.get("name")]


def enabled(store: Store) -> bool:
    """Spotting on (kv "collab_detect", default on; the web page's switch)."""
    return store.get("collab_detect") is not False


def scan(store: Store, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Read the titles from SCAN_BACK ago to SCAN_AHEAD ahead and save what they mention (module notes,
    step 2). Returns the rows that are NEW suggestions (the caller DMs those). Quick: a few hundred
    rows at most. Called by calendar_post.CalendarPoster.collab_tick about once a minute."""
    from .calendar import MATCH_WINDOW         # late import: calendar.py imports this module
    if not enabled(store):
        return []
    now = time.time() if now is None else now
    a, b = now - SCAN_BACK, now + SCAN_AHEAD
    people = [p for p in store.people() if not p.get("hidden")]
    ids = {p["id"] for p in people}
    index = Index(people, groups.keys())
    items = [(s["person_id"], float(s["started_at"]), s.get("title") or "") for s in store.sessions_between(a, b)]
    items += [(s["person_id"], float(s["at"]), s.get("title") or "") for s in store.scheduled_between(a, b)]
    fresh: List[Dict[str, Any]] = []
    for pid, at, title in sorted(items, key=lambda i: i[1]):
        if pid not in ids or not title:
            continue
        found = find(title, pid, index)
        if not found:
            continue
        row = store.collab_near(pid, at, MATCH_WINDOW)
        if row is None:
            # both streamers tagged each other: the other side's row decides this one too (one DM)
            twin = next(iter(twins(store, pid, at, found)), None)
            if twin and twin["state"] != "suggested":
                store.collab_add(pid, at, found, title, state=twin["state"], now=now)
                continue
            cid = store.collab_add(pid, at, found, title, now=now)
            if twin:
                store.collab_update(cid, dm_sent=1)
                continue
            fresh.append(store.collab_get(cid) or {})
            continue
        if row["state"] == "suggested":
            # the title changed (or the live title names someone the schedule didn't): add the new names
            have = {(p["kind"], p["key"]) for p in row["partners"]}
            more = [p for p in found if (p["kind"], p["key"]) not in have]
            if more:
                store.collab_update(row["id"], partners=row["partners"] + more, title=title)
    return [r for r in fresh if r]


def add(store: Store, person_id: int, at: float, partners: List[Dict[str, Any]], title: str = "",
        now: Optional[float] = None) -> int:
    """Mark a stream as a collab by hand (/collab add, partners typed as text): followed people in
    ``partners`` who have a stream overlapping this one get it linked (``overlapping``); groups,
    outside streamers and followed people with no such stream become tags. Joins the stream's existing
    collab if it has one. Returns the stream's row id."""
    now = time.time() if now is None else now
    end = stream_end(store, person_id, at)
    streams = [(person_id, at, title)]
    tags: List[Dict[str, str]] = []
    for p in partners:
        other = overlapping(store, int(p["key"]), at, end) if p["kind"] == "person" else None
        if other:
            streams.append((int(p["key"]), other["at"], other["title"]))
        else:
            tags.append({"name": p.get("name") or "", "url": p.get("url") or ""})
    link = link_streams(store, streams, tags, now=now)
    row = next((r for r in store.collabs_in_link(link) if r["person_id"] == person_id), None)
    return int(row["id"]) if row else 0


# ── hand-made collabs (collab_links) ───────────────────────────────────────
LINK_MATCH = 120.0      # s: a picked stream's start and an existing row's are the same stream within this


def _found(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What a row's own title named: ``found`` (rows from 2026-12-01 on), else for an older unlinked auto
    row its partners (they were all found in the title)."""
    if row.get("found"):
        return list(row["found"])
    return list(row["partners"]) if row.get("source") == "auto" and not row.get("link") else []


def link_streams(store: Store, streams: List[tuple], tags: Optional[List[Dict[str, str]]] = None,
                 link: int = 0, now: Optional[float] = None) -> int:
    """Join streams [(person id, start, title)] into one collab (``link`` = add to that one; 0 = a new
    one, or the collab one of the streams is already in). ``tags`` are added to the collab's tags (same
    name = replaced). Every stream becomes a confirmed row of the link; a stream that was in another
    collab moves. Returns the link id. Called by the web page (tick boxes), ``add`` and ``decide``."""
    now = time.time() if now is None else now
    rows = []
    for pid, at, title in streams:
        rows.append((pid, float(at), title, store.collab_near(int(pid), float(at), LINK_MATCH)))
    if not link:
        link = next((int(r["link"]) for *_, r in rows if r and r.get("link") and store.link_get(int(r["link"]))), 0)
    if not link:
        link = store.link_add([], now=now)
    touched = {link}
    for pid, at, title, r in rows:
        if r is None:
            cid = store.collab_add(int(pid), at, [], title, state="confirmed", source="manual", now=now)
            store.collab_update(cid, link=link)
            continue
        if r.get("link") and int(r["link"]) != link:
            touched.add(int(r["link"]))
        store.collab_update(r["id"], link=link, found=_found(r), state="confirmed", decided_at=now)
    if tags:
        set_tags(store, link, merge_tags((store.link_get(link) or {}).get("tags") or [], tags), refresh=False)
    for k in touched:
        refresh_link(store, k)
    return link


def merge_tags(old: List[Dict[str, str]], new: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Tags of a collab with ``new`` added; the same name (any case) is replaced, so a link can be fixed."""
    out = [dict(t) for t in old]
    for t in new:
        if not (t.get("name") or "").strip():
            continue
        out = [o for o in out if norm(o.get("name") or "") != norm(t["name"])] + [{"name": t["name"].strip(),
                                                                                  "url": (t.get("url") or "").strip()}]
    return out


def set_tags(store: Store, link: int, tags: List[Dict[str, str]], refresh: bool = True, whole_box: bool = False) -> None:
    """Replace a collab's tags and rewrite its members' partners. ``whole_box``: ``tags`` came from a tag
    box that showed the titles' names too (``box_tags``), so the box is now the whole list: the members'
    title-found names are cleared, and a name deleted from the box stays gone."""
    store.link_update(link, tags=tags)
    if whole_box:
        for r in store.collabs_in_link(link):
            store.collab_update(r["id"], found=[])
    if refresh:
        refresh_link(store, link)


def box_tags(store: Store, rows: List[Dict[str, Any]], tags: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """What a collab's tag box shows (Collabs page card, stack editor collab box): its tags, then every name
    the members' own titles named (``_found``) that isn't a linked stream's person, once each. Owner
    2026-12-01: an @handle from a title showed up as a third partner that wasn't in the box, so it read as
    though the channel link had been taken for a person; with everything in the box, each line is one
    person and the box is the whole list. ``rows``: the collab's rows; ``tags``: its saved tags.
    Saving the box goes through ``set_tags(..., whole_box=True)``."""
    linked = {int(r["person_id"]) for r in rows}
    out = [dict(name=t.get("name") or "", url=t.get("url") or "") for t in tags if t.get("name")]
    for r in rows:
        for p in _found(r):
            if p.get("kind") == "person" and int(p["key"]) in linked:
                continue
            name = str(p.get("name") or "").lstrip("@")
            if name and norm(name) not in {norm(o["name"]) for o in out}:
                out.append({"name": name, "url": p.get("url") or ""})
    return out


def refresh_link(store: Store, link: int) -> None:
    """Give every stream of a collab its partners: the other members (by person, once each), then the
    tags, then what its own title named. A collab left with no streams is deleted."""
    data = store.link_get(link)
    rows = store.collabs_in_link(link)
    if data is None:
        return
    if not rows:
        store.link_remove(link)
        return
    tags = [{"kind": "tag", "key": norm(t.get("name") or ""), "name": t.get("name") or "", "url": t.get("url") or ""}
            for t in data["tags"] if t.get("name")]
    for r in rows:
        parts: List[Dict[str, Any]] = []
        for o in rows:
            if o["person_id"] != r["person_id"] and not any(p["key"] == o["person_id"] for p in parts if p["kind"] == "person"):
                parts.append({"kind": "person", "key": int(o["person_id"]), "name": o["name"]})
        for p in tags + _found(r):
            if norm(p.get("name") or "") not in {norm(q["name"]) for q in parts} and \
                    not (p.get("kind") == "person" and int(p["key"]) == r["person_id"]):
                parts.append(dict(p))
        store.collab_update(r["id"], partners=parts, state="confirmed")


def unlink(store: Store, cid: int) -> None:
    """Take one stream out of its collab (web page "Take out"): a row made by hand goes; a row its title
    made stays as "not a collab" with its own names, so it isn't suggested again."""
    row = store.collab_get(cid)
    if not row:
        return
    link = int(row.get("link") or 0)
    if row.get("source") == "manual":
        store.collab_remove(cid)
    else:
        store.collab_update(cid, link=0, partners=_found(row), state="dismissed")
    if link:
        refresh_link(store, link)


def delete_link(store: Store, link: int) -> None:
    """Undo a whole hand-made collab (web page "Delete collab", /collab remove)."""
    for r in store.collabs_in_link(link):
        unlink(store, int(r["id"]))
    store.link_remove(link)


URL = re.compile(r"(?i)\b((?:https?://)?(?:www\.)?(?:twitch\.tv|youtube\.com|youtu\.be|kick\.com|x\.com|twitter\.com|"
                 r"bsky\.app|tiktok\.com)/\S+|https?://\S+)")


def parse_tags(text: str) -> List[Dict[str, str]]:
    """Tags typed by the owner, one per line or comma: "TofuIchigo twitch.tv/tofuichigo", "Some Group",
    "@handle https://...". A link is optional (twitch.tv / youtube.com / kick.com / x.com ... or any
    http(s) address); "https://" is added when missing. Only http(s) links are kept."""
    out: List[Dict[str, str]] = []
    for raw in re.split(r"[\n,]", text or ""):
        raw = raw.strip()
        if not raw:
            continue
        m = URL.search(raw)
        url = m.group(1).rstrip(").,") if m else ""
        name = (raw[:m.start()] + raw[m.end():]).strip(" -–—:()") if m else raw
        if url and not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        if not name and url:
            name = url.rstrip("/").rsplit("/", 1)[-1]
        name = name[1:] if name.startswith("@") and len(name) > 1 else name
        if name:
            out.append({"name": name[:60], "url": url[:300]})
    return out


def tags_text(tags: List[Dict[str, str]]) -> str:
    """The tags as the page's text box shows them, one per line (parse_tags reads it back)."""
    return "\n".join((t["name"] + (" " + t["url"] if t.get("url") else "")) for t in tags if t.get("name"))


def stream_end(store: Store, person_id: int, at: float) -> float:
    """When the stream starting at ``at`` ended (still live: its last sighting; planned: 2 h after)."""
    for s in store.sessions_between(at - LINK_MATCH, at + LINK_MATCH):
        if s["person_id"] == person_id:
            return float(s.get("ended_at") or s.get("last_seen") or at)
    return at + 7200


def overlapping(store: Store, person_id: int, a: float, b: float) -> Optional[Dict[str, Any]]:
    """This person's stream that overlaps [a, b] in time ({at, end, title}), the longest overlap first; None
    when they streamed nothing then. Start times may differ by hours (owner 2026-12-01)."""
    best, most = None, 0.0
    for s in streams_between(store, a - 24 * 3600, b, person_id):
        lap = min(b, s["end"]) - max(a, s["at"])
        if lap > most:
            best, most = s, lap
    return best


def streams_between(store: Store, a: float, b: float, person_id: int = 0) -> List[Dict[str, Any]]:
    """Every stream starting in [a, b) of people not hidden (one person when ``person_id``):
    [{pid, name, at, end, title, kind}] oldest first; kind "stream" = the watcher saw it (end = its end,
    or its last sighting while live), "scheduled" = planned (end = 2 h after). A scheduled item within
    MATCH_WINDOW of a real stream of the same person is left out (it's that stream). The web page's
    tick boxes list these; ``overlapping`` uses them too."""
    from .calendar import MATCH_WINDOW
    hidden = {p["id"] for p in store.people() if p.get("hidden")}
    out = [{"pid": s["person_id"], "name": s["name"], "at": float(s["started_at"]),
            "end": float(s.get("ended_at") or s.get("last_seen") or s["started_at"]), "title": s.get("title") or "",
            "kind": "stream"} for s in store.sessions_between(a, b)
           if s["person_id"] not in hidden and (not person_id or s["person_id"] == person_id)]
    for s in store.scheduled_between(a, b):
        if s["person_id"] in hidden or (person_id and s["person_id"] != person_id):
            continue
        if not any(o["pid"] == s["person_id"] and abs(o["at"] - float(s["at"])) < MATCH_WINDOW for o in out):
            out.append({"pid": s["person_id"], "name": s["name"], "at": float(s["at"]), "end": float(s["at"]) + 7200,
                        "title": s.get("title") or "", "kind": "scheduled"})
    return sorted(out, key=lambda o: o["at"])


def twins(store: Store, person_id: int, at: float, partners: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The other side of a two-way tag: rows of the people in ``partners`` within MATCH_WINDOW of ``at``
    that name ``person_id`` back (Pippa's "w/ @luluteala" and Lulu's "w/ @pipkinpippa" are one collab)."""
    from .calendar import MATCH_WINDOW
    out = []
    for p in partners:
        if p.get("kind") != "person":
            continue
        r = store.collab_near(int(p["key"]), at, MATCH_WINDOW)
        if r and any(q.get("kind") == "person" and int(q["key"]) == person_id for q in r["partners"]):
            out.append(r)
    return out


def decide(store: Store, cid: int, yes: bool, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Confirm (``yes``) or dismiss one row (DM buttons, web page, /collab confirm | dismiss). The other
    side of a two-way tag (``twins``) still waiting gets the same answer. Returns the row after the
    change, None when it's gone."""
    row = store.collab_get(cid)
    if not row:
        return None
    state, when = ("confirmed" if yes else "dismissed"), (time.time() if now is None else now)
    store.collab_update(cid, state=state, decided_at=when)
    for t in twins(store, row["person_id"], float(row["at"]), row["partners"]):
        if t["state"] == "suggested":
            store.collab_update(t["id"], state=state, decided_at=when)
    if yes and not row.get("link"):
        # a confirmed title that names followed people: link their streams that overlap this one (any start)
        end = stream_end(store, row["person_id"], float(row["at"]))
        others = [(int(p["key"]), o["at"], o["title"]) for p in row["partners"] if p.get("kind") == "person"
                  for o in [overlapping(store, int(p["key"]), float(row["at"]), end)] if o]
        if others:
            link_streams(store, [(row["person_id"], float(row["at"]), row.get("title") or "")] + others, now=when)
    return store.collab_get(cid)


def partners_from_text(store: Store, text: str, person_id: int = 0) -> List[Dict[str, Any]]:
    """Partners typed by the owner ("FlaVR, Lulu, @someone"): each comma-separated part is a group, a
    person the bot follows, or else kept as typed (an outside streamer)."""
    index = Index(store.people(), groups.keys())
    out: List[Dict[str, Any]] = []
    for raw in (text or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        tag = (parse_tags(raw) or [{"name": raw, "url": ""}])[0]      # "Name twitch.tv/name" keeps its link
        part = index.people.get(norm(tag["name"])) or index.groups.get(norm(tag["name"]))
        if not part:
            part = {"kind": "handle", "key": tag["name"].lower(), "name": tag["name"], "url": tag["url"]}
        if part["kind"] == "person" and int(part["key"]) == person_id:
            continue
        if not any(p["kind"] == part["kind"] and p["key"] == part["key"] for p in out):
            out.append(dict(part))
    return out


def mark(store: Store, tiles: List[Any]) -> None:
    """Set ``collab`` (partner names) on each tile that is a confirmed collab; called by
    calendar.build_week for every board, review, focus and talent picture. A partner the bot follows
    who streams at the same time gets the first person's name on their own tile too."""
    from .calendar import MATCH_WINDOW
    mine = [t for t in tiles if getattr(t, "person_id", 0)]
    if not mine:
        return
    a = min(t.at for t in mine) - MATCH_WINDOW
    b = max(t.at for t in mine) + MATCH_WINDOW
    rows = store.collabs_between(a, b, "confirmed")
    for t in mine:
        for r in rows:
            if abs(float(r["at"]) - t.at) >= MATCH_WINDOW:
                continue
            if r["person_id"] == t.person_id:
                add = r["partners"]
            elif not r.get("link") and any(p["kind"] == "person" and int(p["key"]) == t.person_id for p in r["partners"]):
                # the partner's own stream near the same time: "with <who mentioned them>" (a hand-made collab
                # has a row for each of its streams instead, whatever their start times)
                add = [{"name": r["name"]}]
            else:
                continue
            for p in add:
                n = p.get("name") or ""
                if n and n not in t.collab:
                    t.collab.append(n)
                if n and p.get("url"):
                    t.collab_urls[n] = p["url"]        # a tagged person's channel link (post list, share text)


def with_text(partners: List[str], limit: int = 3) -> str:
    """"with FlaVR, Lulu and Pippa" (more than ``limit`` names: "with FlaVR, Lulu +2")."""
    if not partners:
        return ""
    if len(partners) > limit:
        return "with " + ", ".join(partners[:limit - 1]) + f" +{len(partners) - limit + 1}"
    if len(partners) == 1:
        return "with " + partners[0]
    return "with " + ", ".join(partners[:-1]) + " and " + partners[-1]


def with_md(names_: List[str], urls: Dict[str, str], limit: int = 3, defuse: Any = None) -> str:
    """Discord markdown "with [TofuIchigo](<https://twitch.tv/tofuichigo>) and NiiCola": ``with_text`` with each
    tagged person's channel link (Tile.collab_urls) on their name; <...> keeps Discord from adding a preview.
    ``defuse``: a function run over each name first (share.no_tags, so a pasted name never pings)."""
    shown = names_ if len(names_) <= limit else names_[:limit - 1]
    clean = (lambda s: s.replace("[", "(").replace("]", ")").replace("*", ""))
    def one(n: str) -> str:
        label = clean(defuse(n) if defuse else n)
        return f"[{label}](<{urls[n]}>)" if urls.get(n) else label
    parts = [one(n) for n in shown]
    if len(names_) > limit:
        return "with " + ", ".join(parts) + f" +{len(names_) - len(shown)}"
    return "with " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]) if parts else ""


def dm_text(row: Dict[str, Any]) -> str:
    """The owner's DM for one suggestion (bot.py ``dm_collab`` adds the buttons). <t:…:F> shows the
    stream's time in the reader's own time zone."""
    title = (row.get("title") or "").replace("`", "'")[:150]
    who = ", ".join(names(row["partners"]))
    return (f"🤝 **Possible collab:** **{row['name']}** <t:{int(row['at'])}:F> mentions **{who}**\n> {title}\n"
            "Confirm it and it gets the collab highlight on the calendars.")


def streams_of(store: Store, person_id: int, now: float) -> List[Dict[str, Any]]:
    """This person's streams the collab marks can point at, from SCAN_BACK ago to SCAN_AHEAD ahead:
    [{at, title, kind}] oldest first (kind "stream" = the watcher saw it, "scheduled" = upcoming). A
    scheduled item within MATCH_WINDOW of a real stream is left out (it's the same stream).
    Used by ``pick_stream`` (/collab add) and the web page's "Mark a collab" menu."""
    from .calendar import MATCH_WINDOW
    a, b = now - SCAN_BACK, now + SCAN_AHEAD
    out = [{"at": float(s["started_at"]), "title": s.get("title") or "", "kind": "stream"}
           for s in store.sessions_between(a, b) if s["person_id"] == person_id]
    for s in store.scheduled_between(a, b):
        if s["person_id"] == person_id and not any(abs(o["at"] - float(s["at"])) < MATCH_WINDOW for o in out):
            out.append({"at": float(s["at"]), "title": s.get("title") or "", "kind": "scheduled"})
    return sorted(out, key=lambda o: o["at"])


def pick_stream(store: Store, person_id: int, now: float, tz: Any, weekday: Optional[int] = None,
                week: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The stream /collab add means: on ``weekday`` (0 = Sunday ... 6 = Saturday, local time) the first one
    from today on; without a day the one on now (started in the last 12 h) or else the next one. ``week``
    (0 this week, -1 last week, 1 next week ...): look only in that Sunday-to-Saturday week, so a collab
    from last week can still be marked (owner 2026-12-01); with a day, the first stream that day."""
    from datetime import datetime, timedelta
    if week is not None:
        from .calendar import week_start
        start = week_start(now, tz)
        d0, d1 = (start + timedelta(days=7 * week)).date(), (start + timedelta(days=7 * week + 7)).date()
        a = datetime(d0.year, d0.month, d0.day, tzinfo=tz).timestamp()
        b = datetime(d1.year, d1.month, d1.day, tzinfo=tz).timestamp()
        items = streams_between(store, a, b, person_id)
        if weekday is not None:
            items = [i for i in items if (datetime.fromtimestamp(i["at"], tz).weekday() + 1) % 7 == weekday]
        return items[0] if items else None
    items = streams_of(store, person_id, now)
    if weekday is not None:
        items = [i for i in items if (datetime.fromtimestamp(i["at"], tz).weekday() + 1) % 7 == weekday
                 and i["at"] >= now - 12 * 3600]
        return items[0] if items else None
    recent = [i for i in items if now - 12 * 3600 <= i["at"] <= now]
    if recent:
        return recent[-1]
    ahead = [i for i in items if i["at"] > now]
    return ahead[0] if ahead else None
