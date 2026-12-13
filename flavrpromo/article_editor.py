"""
The article editor: http://<this PC>:3871/settings/article (owner 2026-11-21: "a little article
editor ... so i can build articles section by section by having it regen sections, letting pick the
pictures being brought in (hosts), and grabbing new lines from kobold").

An X Article (flavrpromo/share.py ``article``, the same text /calendar/article shows) is cut into
sections: summary, who streamed, one per day, uploads, the hashtag line. The editor adds two host
sections around them, the host intro (Colette or Clark opens) and the host outro (their sign-off),
and the owner's own text sections. For each section the owner can:
  * leave it in or out, move it up or down;
  * Regen: a calendar section is built again from the latest calendar (new streams, VODs, titles);
    a host section gets its template lines shuffled and, with KoboldCpp set up, new ✨ lines asked
    for in the background (flavrpromo/host_picker.py ``start_ai``, only that section's slots);
  * the page saves itself as menus and tick boxes change and swaps in only what changed (flavrpromo/panel.py
    SCRIPT; pictures carry ``stamp`` in their URL so only a changed one is drawn again); sections are folding
    cards that can be dragged into a new order; a tall section can be copied;
  * day style: every day section shows its classic picture or, as a choice for the whole article and per day,
    a tall "day in detail" picture built from chunks (``day_style``, ``ensure_day_talls``);
  * "+ Add a tall section" (flavrpromo/recipes.py): a ready-made tall picture for the games of the week, one
    day in detail or one person's week, split over several pictures when it is long; its ✨ has KoboldCpp
    write each stream's / game's remark. "+ Add a tall picture" below is the empty stack to build by hand.
  * "+ Add a tall picture": a tall section built from chunks (header, host moment, stream, stats, a
    day's pictures ...), each set with menus on its own builder page (flavrpromo/tall_page.py, picture
    drawn by flavrpromo/tall.py, at most 1600 x 2133 so X shows it whole); drafts keep them in p["talls"];
  * ✨ beside one line: KoboldCpp rewrites just that line (``redo_line``, one request), in place;
  * host sections: pick one of the lines (or type their own) and the picture: the opener card (with
    the regular / chibi switch: which one is big and which one peeks), the desk card (regular or
    chibi), any one of the host's pictures on its own, or none. Card pictures are drawn with
    Chromium like the review cards (flavrpromo/host_cards.py).
Day pictures come in the host's look by default (owner 2026-11-21: the board-look day pictures
"dont follow the color scheme and fancy format the hosts come in with"): host_cards.day draws
Colette's taped polaroids or Clark's filed photos, with the host's line about that day (picked from
hosts.day_line, editable per day, ↻ for another). "Board look" at the top switches back to
render.day_card (/calendar/day.png). In the host's look a day picture has a layout
(host_cards.DAY_LAYOUTS: pinned wall, timeline, spotlight; owner 2026-11-21 "one or two more
alternative layouts so i can pick from them"): one for the whole article at the top, and each day
can pick its own. Drafts: p["day_look"] "host" / "board", p["day_layout"] the article's layout,
p["day_layouts"] {day: layout, "" = the article's}.
p["day_kinds"] / p["day_vars"] {day: host picture kind / pool variant id, "" = the default chibi_happy / the draft's pick}:
which host picture stands on that day's classic picture (owner 2026-11-22: "no way to pick from the host images").
p["figs"] {"opener" / "desk": {pscale, prot, px, py, pflip}}: the same for the opener and desk cards' picture (host_cards fx).
p["day_figs"] {day: {pscale, prot, px, py, pflip}}: its size % / turn / move / mirror, as the tall builder's chunks have (tall.PIC_NUMBERS).

Every line (round 2, owner 2026-11-21: "a better way to regen the open/close cards ... kobold regen
lines in each section so i dont have to scroll to the top and get forced to change all the lines")
is its own slot with its own buttons: ↻ shuffles in another template line for just that slot, ✨ asks
KoboldCpp for new lines for just that slot (one request, the page waits for it) and picks the first
one; the other slots keep their picks. A day picture's line is slot "day<N>" in p["candidates"]
(its template facts in p["day_facts"][N], the KoboldCpp facts sentence in p["day_text"][N]).
The cover (/settings/article/cover) comes in the host's look too (host_cards.cover; p["cover_look"]
"host" / "board", p["cover_figure"] which picture stands on it).
Colours (owner 2026-11-22: "more color schemes for article images"): every picture in the host's look
can be drawn in a colour scheme instead of the host's own colours (flavrpromo/schemes.py). p["scheme"]
is the article's choice on the Look card ("" = the host's own, a scheme key, "random", "mix"),
p["schemes"] {section id: key or "host"} one picture's own choice; ``scheme_for`` resolves them and
the picture routes pass the finished card page through schemes.recolour (tall pictures take the scheme
as their theme, flavrpromo/tall_page.py). Board-look pictures keep the board's colours.
"Open the finished article" shows it on the copy page (flavrpromo/web.py ``article_html``): the host
pictures sit in Save blocks like the day pictures (X can't fetch pictures from the home network).

Drafts live in kv article_draft.<group>.<which> (which: week / weekend for the reviews, week0 /
week-1 / week1 for this / last / next week) until "Start over" or until the calendar moves on: a draft
remembers which week it was made for (p["week_of"], ``week_mark``) and, because the pictures are always
drawn from the week that "Last week" (or "This week" ...) means TODAY, a draft of an earlier week is
replaced by a fresh one the next time it is opened (``roll_over``; owner 2026-12-13: the opener card
said "Nov 22 – 28" and the cover "Dec 6 – 12" in an article made the same minute). A draft has the same fields as a
pending review on the picker page (host, facts, notes, candidates, picks, ai, opener_kind, desk_kind),
so host_picker's card drawing and KoboldCpp writing work on it unchanged, plus sections, pics,
texts, heading and pose. No password, like the rest of port 3871 (home network only).
Who calls it: flavrpromo/__main__.py (``add_routes`` on the web server).
"""

from __future__ import annotations

import html
import json
import random
import re
import time
import zlib
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from aiohttp import web

from . import groups, host_cards, host_picker, hosts, kobold, recipes, schemes, tall
from .calendar import review_range
from .render import COVER_H, COVER_W, clock
from .settings_page import _e, frame
from .web import article_html, article_query, build_article, get_week

PREFIX = "article_draft."
# which article: (key, label shown, review label, week offset)
WHICH: Tuple[Tuple[str, str, str, int], ...] = (
    ("week", "Week review (Mon to Thu)", "week", 0), ("weekend", "Weekend review (Fri to Sun)", "weekend", 0),
    ("week0", "This week", "", 0), ("week-1", "Last week (the full recap)", "", -1), ("week1", "Next week", "", 1))
WEEK_HEADINGS = {0: "This Week", -1: "Last Week", 1: "Next Week"}
HOST_SECTIONS = {"intro": "Host intro", "outro": "Host outro"}
# a host section's slots (host_picker / hosts.review_candidates names) and the KoboldCpp slots it asks for
# ("reply" = banter: the other host's answer on the opener card, flavrpromo/hosts.py ``_add_reply``)
SLOTS = {"intro": ("opener", "note", "reply"), "outro": ("desk_highlight", "desk_nudge", "desk_signoff")}
# picture choices for a host section: the two cards, or one of the host's pictures on its own
# ("pic:<kind>", hosts.KINDS; the prefix keeps the desk card apart from the plain desk picture)
CARD_PICS = {"opener": "Opener card", "desk": "Desk card", "none": "No picture"}
MAX_TEXT = 3000             # characters in one of the owner's own text sections
# what a fresh draft takes over from the earlier week's draft it replaces (``roll_over``): the host and
# the Look card's choices, nothing that was written or built from that week's streams
KEEP_LOOK = ("host", "scheme", "day_look", "day_layout", "day_style", "day_seams", "day_stream_look", "cover_look",
             "cover_figure", "opener_kind", "desk_kind", "pose", "pics", "pins", "figs")


def draft_key(group: str, which: str) -> str:
    return f"{PREFIX}{group}.{which}"


def _which(which: str) -> Tuple[str, str, str, int]:
    return next((w for w in WHICH if w[0] == which), WHICH[0])


def _slots_of(sec: str, p: Dict[str, Any]) -> List[str]:
    return [s for s in (p.get("candidates") or {}) if any(s.startswith(x) for x in SLOTS[sec])]


def week_mark(poster: Any, p: Dict[str, Any]) -> str:
    """"2026-12-06": the first day of the week (or review) that draft ``p``'s article means RIGHT NOW
    (poster.clock): last week's Sunday for "Last week", the newest Monday / Friday for the reviews. The
    same start ``get_week`` builds, without building it. Kept in the draft as p["week_of"]; when the two
    differ the calendar has moved on since the draft was made (``is_stale``)."""
    label, off = p.get("label") or "", int(p.get("off") or 0)
    start = review_range(label, poster.clock(), poster.tz)[0] if label else poster.week_of(off)
    return f"{start:%Y-%m-%d}"


def is_stale(poster: Any, p: Dict[str, Any]) -> bool:
    """True when draft ``p`` was made for an earlier week than its article shows now. Its lines, numbers
    and calendar sections are that old week's while every picture would be drawn from the new one, so it
    must not be edited further: the editor's POST and the tall builder (flavrpromo/tall_page.py) send
    such a draft back to the editor page, which replaces it (``roll_over``). A draft from before
    p["week_of"] existed is settled there too (False here)."""
    return bool(p.get("week_of")) and p["week_of"] != week_mark(poster, p)


async def roll_over(poster: Any, p: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Draft ``p`` if it is for the week its article shows now, else a fresh draft for that week with the
    same host and Look choices (``KEEP_LOOK``) and a note for the page saying so. The old week's text
    sections, tall pictures, picked lines and order go: they were about other streams. A draft without
    p["week_of"] (made before 2026-12-13) is told apart by the date range in its facts.
    Called by ``current`` (every way a draft is opened); the caller saves what comes back."""
    mark = week_mark(poster, p)
    if p.get("week_of") == mark:
        return p, ""
    was = str((p.get("facts") or {}).get("range") or "")
    if not p.get("week_of"):
        week, _ = await _article(poster, p)
        if was in ("", week.range_text):            # an older draft of this same week: just mark it
            p["week_of"] = mark
            return p, ""
    fresh = await new_draft(poster, p["group"], p["which"], str(p.get("host") or ""))
    for k in KEEP_LOOK:
        if k in p:
            fresh[k] = p[k]
    return fresh, (f"The draft that was here was for {was or 'an earlier week'}. This is a fresh one for "
                   f"{fresh['facts']['range']}, with the same host and look.")


async def current(poster: Any, group: str, which: str, make: bool = True) -> Tuple[str, Optional[Dict[str, Any]], str]:
    """(kv key, draft, note) of a group's article: the saved draft, rolled over to the week it shows now
    (``roll_over``) and saved again when that changed it; a new one when there is none (``make`` False:
    None instead). The one way to open a draft by group + article: the editor page and the Tall pictures
    page (flavrpromo/tall_page.py) both use it, so neither works on an earlier week's draft."""
    dkey = draft_key(group, which)
    async with host_picker.draft_lock(dkey):
        p = poster.store.get(dkey)
        if not p and not make:
            return dkey, None, ""
        note = ""
        if not p:
            p = await new_draft(poster, group, which)
            poster.store.put(dkey, p)
        else:
            mark = p.get("week_of")
            p, note = await roll_over(poster, p)
            if note or p.get("week_of") != mark:
                poster.store.put(dkey, p)
        return dkey, migrate(p), note


async def _article(poster: Any, p: Dict[str, Any]) -> Tuple[Any, Dict[str, Any]]:
    """The draft's week and its share.article (with the owner's tags and handles)."""
    week = await get_week(poster, p["group"], p.get("label") or "", int(p.get("off") or 0))
    return week, build_article(poster, week, article_query(p["group"], p.get("label") or "", int(p.get("off") or 0)))


def _host_lines(p: Dict[str, Any], shuffle: bool = False, only: Tuple[str, ...] = ()) -> None:
    """(Re)fill the draft's template lines for its host; ``shuffle`` = Regen (a new first pick);
    ``only`` limits it to those slot starts (one section's slots). The owner's picks in them go."""
    fresh = hosts.review_candidates(p["host"], p["facts"])
    for slot, lines in fresh.items():
        if only and not any(slot.startswith(o) for o in only):
            continue
        if shuffle:
            lines = random.sample(lines, len(lines))
        p["candidates"][slot] = lines
        (p.get("picks") or {}).pop(slot, None)


def _new_numbers(p: Dict[str, Any], facts: Dict[str, Any]) -> bool:
    """"Regen every calendar section" found these ``facts`` for the week: put them in the draft and, when
    they differ from the draft's (a stream ended, hours were filled in), give the host sections lines with
    the new numbers; else the opener would still say the old count next to the new calendar. The owner's
    own typed lines stay picked; template and ✨ lines are written anew (✨ lines carried the old numbers
    too). True when the lines changed. Called by the POST handler's regen_all."""
    old, p["facts"], p["notes"] = p.get("facts"), facts, hosts.notes(facts)
    if facts == old:
        return False
    cands, picks = p.get("candidates") or {}, p.get("picks") or {}
    typed = {s: v for s, v in picks.items() if v and not s.startswith("day") and v not in (cands.get(s) or [])}
    for slot in [s for s in cands if not s.startswith("day")]:     # also the slots of notes that are gone now
        cands.pop(slot)
        picks.pop(slot, None)
    p["candidates"], p["picks"] = cands, picks
    _host_lines(p)
    picks.update({s: v for s, v in typed.items() if s in cands})
    left = {x for lines in cands.values() for x in lines}
    p["ai"] = [x for x in p.get("ai") or [] if x in left]           # (the day pictures' ✨ lines stay)
    return True


async def new_draft(poster: Any, group: str, which: str, host: str = "") -> Dict[str, Any]:
    """A fresh draft: the article's sections between the host intro and outro, all in."""
    _, _name, label, off = _which(which)
    week, a = await _article(poster, {"group": group, "label": label, "off": off})
    only = str(poster.store.get("hosts_only") or "")
    key = host if host in hosts.HOSTS else (only if only in hosts.HOSTS else random.choice(list(hosts.HOSTS)))
    f = hosts.facts(poster.store, week)
    p = {"group": group, "which": which, "label": label, "off": off, "host": key, "facts": f,
         "week_of": week_mark(poster, {"label": label, "off": off}),      # which week this is (``is_stale``)
         "notes": hosts.notes(f), "candidates": {}, "picks": {}, "ai": [], "built_at": time.time(),
         "heading": "" if label else WEEK_HEADINGS.get(off, "This Week"), "pose": "",
         "opener_kind": "pose", "desk_kind": "desk", "pics": {"intro": "opener", "outro": "desk"}, "texts": {},
         "sections": [{"id": "intro", "title": HOST_SECTIONS["intro"], "on": True}]
         + [dict(s, on=True) for s in a["sections"]]
         + [{"id": "outro", "title": HOST_SECTIONS["outro"], "on": True}]}
    p["day_look"], p["cover_look"], p["cover_figure"] = "host", "host", "happy"
    p["seed"], p["pins"] = random.randrange(1_000_000), {}
    _host_lines(p)
    _day_lines(p, week)
    return p


def _day_lines(p: Dict[str, Any], week: Any, only: str = "") -> None:
    """The host's line for each day picture (hosts.day_line with that day's first stream); ``only``:
    just that day's index (its Regen), else every day (a new draft, a new host, Regen all)."""
    for i, tiles in enumerate(week.days):
        if (only and str(i) != only) or not tiles:
            continue
        first = min(tiles, key=lambda t: t.at)
        date = week.start + timedelta(days=i)
        # hosts.day_line's own blanks, but "on Tuesday" for {when_lower} (its day posts say "today")
        facts = {"when": f"{date:%A}", "when_lower": f"on {date:%A}", "count": len(tiles),
                 "first_name": first.name, "first_time": clock(first.at, week.tz)}
        p.setdefault("day_facts", {})[str(i)] = facts
        # who, with the game when known ("Lulu: Valheim"), for KoboldCpp's day lines (owner 2026-11-21)
        names = ", ".join(dict.fromkeys(f"{t.name}: {t.game}" if t.game else t.name
                                        for t in sorted(tiles, key=lambda t: t.at)))
        p.setdefault("day_text", {})[str(i)] = (f"{date:%A}: {len(tiles)} stream{'' if len(tiles) == 1 else 's'} "
                                                f"({names}), {first.name} first at {facts['first_time']}.")
        slot = f"day{i}"
        p.setdefault("candidates", {})[slot] = random.sample(_day_templates(p, i), len(_day_templates(p, i)))
        (p.get("picks") or {}).pop(slot, None)


def _day_templates(p: Dict[str, Any], i: int) -> List[str]:
    """Every template line for day ``i``'s picture in the draft host's voice."""
    f = (p.get("day_facts") or {}).get(str(i)) or {}
    return hosts.lines(p["host"], "day_one" if f.get("count") == 1 else "day_many", f) or hosts.lines(p["host"], "day_many", f)


def migrate(p: Dict[str, Any]) -> Dict[str, Any]:
    """A draft from before per-slot lines (p["day_lines"] {N: line}) → candidates day<N>."""
    for k, v in (p.pop("day_lines", None) or {}).items():
        p.setdefault("candidates", {}).setdefault(f"day{k}", [v] if v else [])
    p.setdefault("cover_look", "host")
    p.setdefault("cover_figure", "happy")
    p.setdefault("seed", int(p.get("built_at") or 0))    # which pool picture each kind shows (hosts.look)
    p.setdefault("pins", {})                              # {picture kind: pool picture id} chosen by hand
    p.setdefault("talls", {})                             # {section id "tall1": {"chunks": [...]}} (flavrpromo/tall.py)
    p.setdefault("day_style", "classic")                  # every day's picture: "classic" or "tall" (a day in detail)
    p.setdefault("day_styles", {})                        # {day number: "classic" / "tall"} where a day differs
    p.setdefault("day_talls", {})                         # {day number: [tall ids]}: the tall picture(s) made for that day
    p.setdefault("scheme", "")                            # the article's colour scheme (flavrpromo/schemes.py; "" = the host's own)
    p.setdefault("schemes", {})                           # {picture: scheme key or "host"} where one picture differs
    return p


# ── colour schemes (flavrpromo/schemes.py; owner 2026-11-22) ───────────
def scheme_part(p: Dict[str, Any], sid: str) -> str:
    """The name a picture goes by in p["schemes"]: its section id ("intro", "day3", "tall2"; "" = the
    cover). A tall picture made for a day (p["day_talls"]) goes by that day, so the day's Colours menu
    covers whichever style the day is drawn in."""
    for n, tids in (p.get("day_talls") or {}).items():
        if sid in tids:
            return f"day{n}"
    return sid


def scheme_for(p: Dict[str, Any], sid: str = "") -> str:
    """The colour scheme key picture ``sid`` of the draft is drawn in ("" = the host's own colours).
    Called by the picture routes here and by flavrpromo/tall_page.py."""
    return schemes.of(p, scheme_part(p, sid))


def _swatch(key: str, host: str) -> str:
    """Five little colour dots that show a scheme next to its menu."""
    return '<span class=sw>' + "".join(f'<i style="background:{c}"></i>' for c in schemes.swatch(key, host)) + '</span>'


def _scheme_menu(p: Dict[str, Any], sid: str) -> str:
    """One picture's own Colours menu (name "scheme_<section id>"): the article's choice, the host's own
    colours whatever the article says, or any scheme; with the dots of what it is drawn in now."""
    mine = (p.get("schemes") or {}).get(sid, "")
    opts = [("", "Colours: same as the article"), ("host", f"{hosts.HOSTS[p['host']]['name'].split()[0]}'s own colours")]
    opts += schemes.names(p["host"])
    sel = "".join(f'<option value="{v}"{" selected" if v == mine else ""}>{_e(n)}</option>' for v, n in opts)
    return (f'<label class=inline>Colours <select name="scheme_{sid}">{sel}</select> '
            f'{_swatch(schemes.of(p, sid), p["host"])}</label>')


def _looks(p: Dict[str, Any]) -> Any:
    """``with _looks(p):`` the draft's picture choices (seed + pins) apply to every host picture drawn
    inside it, so a draft keeps its pictures until the owner re-rolls or pins one (flavrpromo/hosts.py ``look``)."""
    return hosts.look(p.get("seed"), p.get("pins"))


def slot_section(slot: str) -> str:
    """Which section a slot's lines belong to (the page jumps back there after its buttons)."""
    if slot.startswith("day"):
        return slot
    return "intro" if slot.startswith(SLOTS["intro"]) else "outro"


def reroll(p: Dict[str, Any], slot: str) -> str:
    """↻ for one slot: its template lines shuffled, a different one picked. Returns the page note."""
    if slot.startswith("day"):
        fresh = _day_templates(p, int(slot[3:]))
    else:
        fresh = hosts.review_candidates(p["host"], p["facts"]).get(slot) or []
    if not fresh:
        return "No other template lines for that one."
    cur = host_picker.chosen(p, slot)
    ai = [x for x in (p.get("candidates") or {}).get(slot) or [] if x in set(p.get("ai") or [])]
    order = random.sample(fresh, len(fresh))
    order.sort(key=lambda x: x == cur)              # the current line goes last, so something new is picked
    p["candidates"][slot] = order + [x for x in ai if x not in order]
    p.setdefault("picks", {})[slot] = order[0]
    return "Another line." if order[0] != cur else "That's the only template line for it."


def _ask_of(p: Dict[str, Any], slot: str) -> Tuple[str, str, Dict[str, str]]:
    """(ask, facts sentence, the rest of kobold.Kobold.line's arguments) for one slot: a day picture
    uses that day's facts, a note names its highlight, the rest the review's facts. The rest: ``key``
    (who speaks: the draft's host, or the OTHER host for the banter slot "reply"), ``kind`` (the kind
    of slot: its length, angles and memory) and, for "reply", ``name`` / ``said_line`` (who is
    answered and the opener picked now)."""
    a = kobold.asks()
    more = {"key": p["host"], "kind": slot}
    if slot.startswith("day"):
        return a["day"], (p.get("day_text") or {}).get(slot[3:], ""), dict(more, kind="day")
    facts = kobold.facts_text(p.get("facts") or {})
    if slot.startswith("note"):
        notes = p.get("notes") or []                # a note that is gone since a Regen: asked without its text
        n = notes[int(slot[4:])] if slot[4:].isdigit() and int(slot[4:]) < len(notes) else {}
        return (a["note"].replace("{note}", f"{n.get('label', '').lower()}: {n.get('value', '')}"), facts,
                dict(more, kind="note"))
    if slot == "reply":
        return a["reply"], facts, {"key": hosts.other(p["host"]), "kind": "reply",
                                   "name": hosts.HOSTS[p["host"]]["name"], "said_line": host_picker.chosen(p, "opener")}
    return a.get(slot, a["opener"]), facts, dict(more, kind=slot if slot in a else "opener")


async def ask_slot(poster: Any, p: Dict[str, Any], slot: str) -> str:
    """✨ for one slot: per_slot fresh lines from KoboldCpp, one request each (a request = one whole
    line, a few sentences are fine; owner 2026-11-21). The page waits. They replace the slot's
    earlier ✨ lines (the template lines stay below), and the first is picked."""
    kob = getattr(poster, "kobold", None)
    if kob is None:
        return "KoboldCpp isn't set up (Settings → KoboldCpp)."
    ask, facts, more = _ask_of(p, slot)
    if slot == "reply" and not more["said_line"]:
        return "Pick an opener first: the reply answers it."
    new = await kob.lines(more.pop("key"), ask, host_picker.heading_of(p, "review"), facts, **more)
    if new is None:
        return "KoboldCpp couldn't be reached."
    if not new:
        return f"KoboldCpp answered, but with no usable line. Try ✨ again. Its answer: {kob.last_raw[:200]}"
    ai = set(p.get("ai") or [])
    kept = [x for x in (p.get("candidates") or {}).get(slot) or [] if x not in ai and x not in new]
    p["candidates"][slot] = new + kept
    p["ai"] = [x for x in p.get("ai") or [] if x in sum((p["candidates"].values()), [])] + new
    p.setdefault("picks", {})[slot] = new[0]
    return f"✨ {len(new)} new line{'' if len(new) == 1 else 's'} from KoboldCpp (the first one is picked)."


async def redo_line(poster: Any, p: Dict[str, Any], slot: str, i: int) -> str:
    """The ✨ next to one line: KoboldCpp rewrites just that one (one request); it stays in its place,
    and stays picked if it was."""
    kob = getattr(poster, "kobold", None)
    cands = (p.get("candidates") or {}).get(slot) or []
    if kob is None or not 0 <= i < len(cands):
        return "KoboldCpp isn't set up (Settings → KoboldCpp)." if kob is None else "That line is gone."
    ask, facts, more = _ask_of(p, slot)
    new = await kob.line(more.pop("key"), ask, host_picker.heading_of(p, "review"), facts,
                         avoid=[x for x in cands if x], **more)
    if new is None:
        return "KoboldCpp couldn't be reached."
    if not new or new in cands:
        return f"KoboldCpp answered, but with no new usable line. Try again. Its answer: {kob.last_raw[:200]}"
    old = cands[i]
    cands[i] = new
    p["ai"] = [x for x in p.get("ai") or [] if x != old] + [new]
    if host_picker.chosen(p, slot) == old:
        p.setdefault("picks", {})[slot] = new
    return "✨ Rewrote that line."


def _refresh(p: Dict[str, Any], a: Dict[str, Any], only: str = "") -> str:
    """Put a fresh share.article's sections in the draft: just ``only`` (one section's Regen) or all
    (new days join before the outro, vanished ones go, the owner's order and in/out stay)."""
    fresh = {s["id"]: s for s in a["sections"]}
    if only:
        sec = next((s for s in p["sections"] if s["id"] == only), None)
        if sec is None:
            return "That section isn't in this draft."
        if only not in fresh:
            return f"“{sec['title']}” isn't in the article any more (nothing there now); left as it was."
        sec.update(title=fresh[only]["title"], html=fresh[only]["html"])
        return f"Rebuilt “{sec['title']}” from the calendar."
    mine = {"intro", "outro"} | set(p.get("texts") or {}) | set(p.get("talls") or {})
    out = []
    for s in p["sections"]:
        if s["id"] in mine:
            out.append(s)
        elif s["id"] in fresh:
            out.append(dict(s, title=fresh[s["id"]]["title"], html=fresh[s["id"]]["html"]))
    have = {s["id"] for s in out}
    new = [dict(s, on=True) for s in a["sections"] if s["id"] not in have]
    at = next((i for i, s in enumerate(out) if s["id"] == "outro"), len(out))
    p["sections"] = out[:at] + new + out[at:]
    p["built_at"] = time.time()
    return "Rebuilt every calendar section." + (f" New: {', '.join(s['title'] for s in new)}." if new else "")


# ── what each section looks like in the article ────────────────────────────
DAY_STYLES = {"classic": "Classic picture", "tall": "Tall picture (the day in detail)"}


def day_style(p: Dict[str, Any], n: Any) -> str:
    """"classic" or "tall" for day ``n`` (owner 2026-11-22: "an option so i can choose between tall and classic
    styles"): the day's own choice, else the article's."""
    own = (p.get("day_styles") or {}).get(str(n)) or ""
    return own if own in DAY_STYLES else (p.get("day_style") if p.get("day_style") in DAY_STYLES else "classic")


def day_talls(p: Dict[str, Any], n: Any) -> List[str]:
    """The ids of the tall picture(s) made for day ``n`` that still exist (p["talls"]; a long day has several)."""
    return [t for t in (p.get("day_talls") or {}).get(str(n)) or [] if t in (p.get("talls") or {})]


async def ensure_day_talls(poster: Any, p: Dict[str, Any]) -> None:
    """Make the tall picture(s) of every day whose style is "tall" and that has none yet: the "one day in detail"
    recipe (flavrpromo/recipes.py), kept in p["talls"] like any tall picture (so the builder edits it) but
    shown inside the day's own section instead of the classic picture. A day with no streams stays classic.
    Called after every save; switching a day back to classic keeps its tall picture for the next switch."""
    week = None
    for s in p["sections"]:
        n = s["id"][3:]
        if not (s["id"].startswith("day") and n.isdigit()) or day_style(p, n) != "tall" or day_talls(p, n):
            continue
        if week is None:
            week, _ = await _article(poster, p)
        built, _err = recipes.build("day", p, week, n, str(p.get("day_seams") or ""), str(p.get("day_stream_look") or ""))
        ids = []
        for _title, chunks in built:
            tid = recipes.next_tall_id(p)
            p.setdefault("talls", {})[tid] = {"chunks": chunks, "day": n}
            ids.append(tid)
        p.setdefault("day_talls", {})[n] = ids


def _drop_day_talls(p: Dict[str, Any], n: str = "") -> None:
    """Forget the tall picture(s) of day ``n`` ("" = of every day): "Regen from the calendar" builds them anew."""
    for day in ([n] if n else list(p.get("day_talls") or {})):
        for tid in (p.get("day_talls") or {}).pop(day, []):
            (p.get("talls") or {}).pop(tid, None)


def _tall_block(dkey: str, p: Dict[str, Any], tid: str) -> str:
    url = html.escape(f"/settings/tall/picture?d={quote(dkey)}&t={tid}&v={stamp(p, tid)}", quote=True)
    return (f'<div class="nocopy"><img src="{url}" alt="tall picture">'
            f'<p>Tall picture · <a href="{url}" download="{tid}.png">Save</a> · put it here with X\'s picture button</p></div>')


_STAMP_SKIP = ("saved_at", "texts", "talls", "sections", "picks", "candidates", "ai", "ai_state", "ai_raw",
               "day_style", "day_styles", "day_talls", "day_seams", "day_stream_look", "day_kinds", "day_vars", "day_figs", "figs")


def stamp(p: Dict[str, Any], part: str = "") -> int:
    """A number for a picture's URL that changes only when that picture would: the draft's look (host, layouts,
    pins, facts ...) plus what ``part`` itself shows (a host section's picked lines, a day's line, a tall
    picture's chunks; "" = the cover). The editor saves itself as menus change (panel.SCRIPT) and swaps in
    only the parts of the page whose HTML changed, so a picture is drawn again only when it has to be."""
    base = {k: v for k, v in p.items() if k not in _STAMP_SKIP}
    mine: Any = None
    if part in HOST_SECTIONS:
        mine = [host_picker.chosen(p, x) for x in _slots_of(part, p)] + [(p.get("figs") or {}).get((p.get("pics") or {}).get(part), {})]
    elif part in (p.get("talls") or {}):          # its chunks and its own host style (the builder's Look card)
        mine = [p["talls"][part].get("chunks"), p["talls"][part].get("host") or ""]
        if any(c.get("type") == "stats" and c.get("look") == "notes" for c in p["talls"][part].get("chunks") or []):
            mine.append([host_picker.chosen(p, f"note{i}") for i in range(len(p.get("notes") or []))])    # the sticky notes' comments
        if any(c.get("type") in ("memo", "desk") for c in p["talls"][part].get("chunks") or []):    # the picked reply and desk lines
            mine.append([host_picker.chosen(p, x) for x in ("reply", "desk_highlight", "desk_nudge", "desk_signoff")])
    elif part:
        mine = host_picker.chosen(p, part)
        if part.startswith("day") and part[3:].isdigit():       # its own host picture
            mine = [mine, (p.get("day_kinds") or {}).get(part[3:], ""), (p.get("day_vars") or {}).get(part[3:], ""),
                    (p.get("day_figs") or {}).get(part[3:], {})]
    return zlib.crc32(json.dumps([base, mine], sort_keys=True, default=str).encode())


def _pic_url(dkey: str, sec: str, p: Dict[str, Any]) -> str:
    return f"/settings/article/picture?d={quote(dkey)}&sec={sec}&t={stamp(p, sec)}"


def _pic_name(p: Dict[str, Any], sec: str) -> str:
    return f"{sec}-{p['host']}-{(p.get('pics') or {}).get(sec, 'none').replace('pic:', '')}.png"


def section_html(dkey: str, p: Dict[str, Any], s: Dict[str, Any]) -> str:
    """One section's HTML in the finished article (calendar sections: their saved snapshot)."""
    sid = s["id"]
    if sid in HOST_SECTIONS:
        h = hosts.HOSTS[p["host"]]
        e = html.escape
        pic = (p.get("pics") or {}).get(sid, "none")
        block = ""
        if pic != "none":
            url = e(_pic_url(dkey, sid, p), quote=True)
            block = (f'<div class="nocopy"><img src="{url}" alt="{e(h["name"])}">'
                     f'<p>{e(h["name"])} · <a href="{url}" download="{_pic_name(p, sid)}">Save</a> · '
                     "put it here with X's picture button</p></div>")
        who = f"<b>{e(h['emoji'])} {e(h['name'])}:</b> "
        if sid == "intro":
            line = host_picker.chosen(p, "opener")
            reply = host_picker.chosen(p, "reply") if line else ""      # banter: the other host answers
            o = hosts.HOSTS[hosts.other(p["host"])]
            return block + (f"<p>{who}{e(line)}</p>" if line else "") + \
                (f"<p><b>{e(o['emoji'])} {e(o['name'])}:</b> {e(reply)}</p>" if reply else "")
        rows = [host_picker.chosen(p, x) for x in SLOTS["outro"]]
        rows = [x for x in rows if x]
        return block + "".join(f"<p>{who if i == 0 else ''}{'<i>' if i == len(rows) - 1 and i else ''}{e(x)}"
                               f"{'</i>' if i == len(rows) - 1 and i else ''}</p>" for i, x in enumerate(rows))
    if sid.startswith("day") and day_style(p, sid[3:]) == "tall" and day_talls(p, sid[3:]):
        # tall style: the day's tall picture(s) take the place of the classic picture block
        blocks = "".join(_tall_block(dkey, p, t) for t in day_talls(p, sid[3:]))
        body = s.get("html") or ""
        if '<div class="nocopy">' in body:
            return re.sub(r'(?s)<div class="nocopy">.*?</div>', lambda _m: blocks, body, count=1)
        return body.replace("</h2>", "</h2>" + blocks, 1)
    if sid.startswith("day") and p.get("day_look", "host") == "host":
        # the snapshot's board-look day picture (/calendar/day.png...day=N) → the host's look
        url = f"/settings/article/day?d={quote(dkey)}&day={sid[3:]}&t={stamp(p, sid)}"
        return re.sub(r'/calendar/day\.png[^"]*?day=\d', html.escape(url, quote=True), s.get("html") or "")
    if sid in (p.get("talls") or {}):
        return _tall_block(dkey, p, sid)
    if sid in (p.get("texts") or {}):
        paras = [x.strip() for x in str(p["texts"][sid]).split("\n\n") if x.strip()]
        return "".join(f"<p>{html.escape(x).replace(chr(10), '<br>')}</p>" for x in paras)
    return s.get("html") or ""


def finished(dkey: str, p: Dict[str, Any]) -> Dict[str, Any]:
    """The draft as share.article's shape (title, html) for the copy page: the sections that are in."""
    parts = [section_html(dkey, p, s) for s in p["sections"] if s.get("on")]
    title = p.get("title") or ""
    return {"title": title, "html": "\n".join(x for x in parts if x), "pictures": []}


# ── the page ───────────────────────────────────────────────────────────────
def _picker(store: Any, group: str, which: str) -> str:
    """The "which article" form at the top."""
    gopts = "".join(f'<option value="{_e(g)}"{" selected" if g == group else ""}>{_e(groups.name(g))}</option>'
                    for g in groups.keys())
    wopts = "".join(f'<option value="{w}"{" selected" if w == which else ""}>{_e(t)}</option>' for w, t, _, _ in WHICH)
    return (f'<form method=get action=/settings/article class=row><label>Group <select name=group>{gopts}</select></label>'
            f'<label>Article <select name=which>{wopts}</select></label><button>Open</button></form>')


def _line_choices(p: Dict[str, Any], slot: str, title: str, ai_on: bool = False, none: str = "") -> str:
    """One slot's lines as radio buttons, "your own", and its own ↻ / ✨ buttons in the legend.
    ``none``: a label for a "no line" choice (day pictures: no bubble)."""
    cands = (p.get("candidates") or {}).get(slot) or []
    cur = host_picker.chosen(p, slot)
    ai = set(p.get("ai") or [])
    # a ✨ on every line rewrites just that one (redo_line; owner 2026-11-21: "regenerate them individually")
    redo = (lambda i: f' <button name=action value="redo:{slot}:{i}" class="alt mini ask" title="Rewrite this line '
            f'with KoboldCpp">✨</button>') if ai_on else (lambda i: "")
    opts = "".join(f'<label><input type=radio name="{slot}" value="{_e(c)}"{" checked" if c == cur else ""}> '
                   f'{"✨ " if c in ai else ""}{_e(c)}{redo(i)}</label>' for i, c in enumerate(cands))
    custom = cur if cur and cur not in cands else ""
    opts += (f'<label><input type=radio name="{slot}" value="__custom"{" checked" if custom else ""}> your own: '
             f'<input name="{slot}__text" value="{_e(custom)}" maxlength={kobold.MAX_CHARS}></label>')
    if none:
        off = slot in (p.get("picks") or {}) and not p["picks"][slot]
        opts += f'<label><input type=radio name="{slot}" value="__none"{" checked" if off else ""}> {_e(none)}</label>'
    btns = (f' <button name=action value="reroll:{slot}" class="alt mini" title="Another template line">↻</button>'
            + (f' <button name=action value="ask:{slot}" class="alt mini ask" title="New lines from KoboldCpp">✨</button>'
               if ai_on else ""))
    return f"<fieldset><legend>{_e(title)}{btns}</legend>{opts}</fieldset>"


def _host_controls(dkey: str, p: Dict[str, Any], sid: str, ai_on: bool) -> str:
    rows = []
    for slot in _slots_of(sid, p):
        title = slot.replace("_", " ")
        if slot.startswith("note"):
            n = (p.get("notes") or [])[int(slot[4:])] if int(slot[4:]) < len(p.get("notes") or []) else {}
            title = f"opener card note: {n.get('label', '').lower()} ({n.get('value', '')})"
        if slot == "reply":                     # banter: the other host answers the opener picked above
            title = f"{hosts.HOSTS[hosts.other(p['host'])]['name']} answers the opener"
        rows.append(_line_choices(p, slot, title, ai_on, none="no reply this time" if slot == "reply" else ""))
    cur = (p.get("pics") or {}).get(sid, "none")
    pics = list(CARD_PICS.items()) + [(f"pic:{k}", f"Just the picture: {k.replace('_', ' ')}")
                                      for k, v in hosts.pictures(p["host"]).items() if v]
    sel = "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{_e(n)}</option>' for v, n in pics)
    swap = ""
    if cur == "opener":
        swap = host_picker._switch(p, "opener_kind", "opener card: which one is big",
                                   (("pose", "regular big, chibi peeks"), ("chibi", "chibi big, regular peeks")))
        pose = p.get("pose") or ""
        swap += ("<label>Pose <select name=pose>"
                 + "".join(f'<option value="{v}"{" selected" if v == pose else ""}>{_e(n)}</option>'
                           for v, n in (("", "fits the week (auto)"), ("happy", "happy"), ("pointing", "pointing"),
                                        ("sleepy", "sleepy")))
                 + "</select></label>")
    elif cur == "desk":
        swap = host_picker._switch(p, "desk_kind", "desk card picture", (("desk", "regular"), ("chibi_desk", "chibi")))
    ai = (f'<button name=action value="ai:{sid}" class=alt>✨ New lines for every slot here (in the background)</button>'
          if ai_on else "")
    colours = _scheme_menu(p, sid) if cur in ("opener", "desk") else ""     # only the cards are drawn in colours
    if cur in ("opener", "desk"):               # the card's big picture: size / turn / move / mirror, like a chunk's
        swap += "<p>" + _fig_boxes((p.get("figs") or {}).get(cur) or {}, lambda f: f"cardfig_{cur}_{f}") + "</p>"
    return (f'<div class=two><div>{"".join(rows)}</div><div><label>Picture <select name="pic_{sid}">{sel}</select>'
            f'</label>{swap}{colours}<p>{ai}</p></div></div>')


def page(poster: Any, dkey: str, p: Dict[str, Any], saved: str = "", week: Any = None) -> str:
    ai_on = getattr(poster, "kobold", None) is not None
    secs = []
    last = len(p["sections"]) - 1
    for i, s in enumerate(p["sections"]):
        sid = s["id"]
        kind = ("host" if sid in HOST_SECTIONS else "text" if sid in (p.get("texts") or {})
                else "tall" if sid in (p.get("talls") or {}) else "calendar")
        buttons = (f'<button name=action value="up:{sid}" class=alt{" disabled" if i == 0 else ""}>↑</button> '
                   f'<button name=action value="down:{sid}" class=alt{" disabled" if i == last else ""}>↓</button> ')
        if kind == "calendar":
            buttons += f'<button name=action value="regen:{sid}">↻ Regen from the calendar</button>'
            line = ""
            if sid.startswith("day") and sid[3:].isdigit():
                own = (p.get("day_styles") or {}).get(sid[3:], "")
                st = "".join(f'<option value="{v}"{" selected" if v == own else ""}>{_e(n)}</option>'
                             for v, n in [("", "Style: same as the article")] + list(DAY_STYLES.items()))
                line = f'<label class=inline>Style <select name="daystyle_{sid[3:]}">{st}</select></label>'
                if p.get("day_look", "host") == "host" or day_style(p, sid[3:]) == "tall":
                    line += " " + _scheme_menu(p, sid)      # (the board look keeps the board's own colours)
            if sid.startswith("day") and day_style(p, sid[3:]) == "tall" and day_talls(p, sid[3:]):
                # tall style: its picture(s) are built from chunks; the classic layout and bubble line don't apply
                for t in day_talls(p, sid[3:]):
                    chunks = p["talls"][t]["chunks"]
                    line += (f'<p><a class=btn href="/settings/tall?d={quote(dkey)}&t={t}">🧱 Edit the chunks ({len(chunks)}, '
                             f'{tall.total(chunks)} px tall)</a> '
                             + (f'<button name=action value="aitall:{t}" class=alt>✨ Write remarks</button>' if ai_on else "")
                             + '</p>')
            elif sid.startswith("day") and day_style(p, sid[3:]) == "tall":
                line += '<p class=help>No streams on this day, so it keeps the classic picture.</p>'
            elif sid.startswith("day") and p.get("day_look", "host") == "host":
                mine = (p.get("day_layouts") or {}).get(sid[3:], "")
                lay = "".join(f'<option value="{v}"{" selected" if v == mine else ""}>{_e(n)}</option>'
                              for v, n in [("", "Layout: same as the article")] + list(host_cards.DAY_LAYOUTS.items()))
                line += (f'<label>Layout <select name="daylayout_{sid[3:]}">{lay}</select></label> ' + _day_picture_menus(p, sid[3:])
                        + _line_choices(p, sid, f'{hosts.HOSTS[p["host"]]["name"]}\'s line on this picture', ai_on,
                                        none="no line (no bubble)"))
            body = line + f'<div class=box>{section_html(dkey, p, s)}</div>'
        elif kind == "host":
            buttons += f'<button name=action value="regen:{sid}">↻ New lines</button>'
            body = _host_controls(dkey, p, sid, ai_on) + f'<div class=box>{section_html(dkey, p, s)}</div>'
        elif kind == "tall":
            n = len(p["talls"][sid]["chunks"])
            buttons += ((f'<button name=action value="aitall:{sid}" class=alt>✨ Write remarks</button> '
                         if ai_on and any(c["type"] in recipes.LINE_TYPES for c in p["talls"][sid]["chunks"]) else "")
                        + f'<button name=action value="copy:{sid}" class=alt>Copy</button> '
                        f'<button name=action value="remove:{sid}" class=alt>Remove</button>')
            body = (f'<p><a class=btn href="/settings/tall?d={quote(dkey)}&t={sid}">🧱 Edit the chunks ({n}, '
                    f'{tall.total(p["talls"][sid]["chunks"])} px tall)</a> {_scheme_menu(p, sid)}</p>'
                    f'<div class=box>{section_html(dkey, p, s)}</div>')
        else:
            buttons += f'<button name=action value="remove:{sid}" class=alt>Remove</button>'
            body = (f'<textarea name="text_{sid}" rows=4 maxlength={MAX_TEXT} placeholder="Your own words. '
                    f'A blank line starts a new paragraph.">{_e(p["texts"][sid])}</textarea>')
        # a folding card: the bar (drag it to reorder; ↑ ↓ still work) and, inside, the part that is swapped in
        # again after a live save when its HTML changed (panel.SCRIPT: data-swap)
        secs.append(f'<details class="card sec" id="s-{sid}" open><summary><span class=grip title="drag to reorder">⠿</span>'
                    f'<input type=checkbox name="on_{sid}" value=1{" checked" if s.get("on") else ""} title="in the article">'
                    f'<b>{_e(s["title"])}</b> <small class=kind>{kind}</small><span class=acts>{buttons}</span></summary>'
                    f'<div class=inner data-swap=rebuild data-swap-id="sec-{sid}">{body}</div></details>')
    hopts = "".join(f'<option value="{k}"{" selected" if k == p["host"] else ""}>{_e(x["emoji"])} {_e(x["name"])}</option>'
                    for k, x in hosts.HOSTS.items())
    ai_note = (f'<p class=ai>✨ KoboldCpp: {_e(host_picker.AI_STATES.get(p.get("ai_state") or "", "ready"))}</p>'
               + (f'<pre class=help style="white-space:pre-wrap">{_e(p.get("ai_raw"))}</pre>'
                  if p.get("ai_state") == "nolines" and p.get("ai_raw") else "")
               if ai_on else '<p class=help>Set a KoboldCpp address on <a href="/settings#kobold">Settings</a> for ✨ lines.</p>')
    # when the calendar sections were last built, in the bot's time zone and with the day (a draft can be days old)
    built = f"{datetime.fromtimestamp(float(p.get('built_at') or 0), getattr(poster, 'tz', None)):%a %b %d, %H:%M}"
    look = p.get("day_look", "host")
    lopts = "".join(f'<option value="{v}"{" selected" if v == look else ""}>{_e(n)}</option>'
                    for v, n in (("host", "In the host's look (with their line)"), ("board", "Board look")))
    alls = "".join(f'<option value="{v}"{" selected" if v == p.get("day_layout", "wall") else ""}>{_e(n)}</option>'
                   for v, n in host_cards.DAY_LAYOUTS.items())
    dsty = "".join(f'<option value="{v}"{" selected" if v == p.get("day_style", "classic") else ""}>{_e(n)}</option>'
                   for v, n in (("classic", "Classic pictures"), ("tall", "Tall pictures (each day in detail)")))
    dseam = "".join(f'<option value="{v}"{" selected" if v == p.get("day_seams", "") else ""}>{_e(n)}</option>'
                    for v, n in recipes.SEAMS.items())      # used when a day's tall picture is built (Regen rebuilds it)
    dlook = "".join(f'<option value="{v}"{" selected" if v == p.get("day_stream_look", "") else ""}>{_e(n)}</option>'
                    for v, n in tall.LOOKS.items())         # used when a day's tall picture is built too
    cov = p.get("cover_look", "host")
    copts = "".join(f'<option value="{v}"{" selected" if v == cov else ""}>{_e(n)}</option>'
                    for v, n in (("host", "In the host's look"), ("board", "Board look")))
    fig = p.get("cover_figure", "happy")
    fopts = "".join(f'<option value="{k}"{" selected" if k == fig else ""}>{_e(k.replace("_", " "))}</option>'
                    for k, v in hosts.pictures(p["host"]).items() if v and k not in ("head", "chibi_head"))
    sch = p.get("scheme") or ""
    sopts = "".join(f'<option value="{v}"{" selected" if v == sch else ""}>{_e(n)}</option>' for v, n in
                    [("", f"{hosts.HOSTS[p['host']]['name'].split()[0]}'s own colours")] + schemes.names(p["host"])
                    + [(schemes.RANDOM, "🎲 Surprise me (one scheme for this article)"),
                       (schemes.MIX, "🎨 Mix (a different scheme for each picture)")])
    # the dots show what the cover is drawn in (with Mix every picture has its own, shown on its card)
    colours = (f'<p class=inline>Colours <select name=scheme>{sopts}</select> {_swatch(schemes.of(p, ""), p["host"])} '
               f'<small>For every picture in the host\'s look: cards, day pictures, tall pictures and the cover. '
               f'Each picture\'s card has its own Colours menu too.'
               + (" 🎲 Re-roll below also picks new colours." if sch in (schemes.RANDOM, schemes.MIX) else "")
               + '</small></p>')
    cover = (f'<div class=covrow><p class=inline>Cover <select name=cover_look>{copts}</select> '
             + (f'<select name=cover_figure>{fopts}</select> ' if cov == "host" else "")
             + f'</p>'
             f'<img class=cov src="{_e(_cover_url(dkey, p))}" alt="cover" loading=lazy></div>')
    # two folding cards on top: the look (live: the cover and the menus are swapped in again after a save) and
    # what can be added (data-nolive: these menus only matter with their own button)
    head = (f'<details class=card id=look open><summary><b>🎨 Look</b> <span class=what>host, colours, day pictures, cover, '
            f'which pool pictures</span></summary><div class=inner>'
            f'<p class=inline data-nolive>Host <select name=host>{hopts}</select> <button name=action value=host class=alt>'
            f'Change host</button> <small>Changing the host gives new lines for both host sections and the day pictures.</small></p>'
            f'<div data-swap=rebuild data-swap-id=look><p class=inline>Day pictures <select name=day_look>{lopts}</select> '
            f'<select name=day_layout>{alls}</select> <label>Day style <select name=day_style>{dsty}</select></label> <label>tall seams <select name=day_seams>{dseam}</select></label> <label>tall streams <select name=day_stream_look>{dlook}</select></label></p>{colours}{cover}{ai_note}{_variation_picker(p)}</div></div></details>'
            f'<details class=card id=add open><summary><b>➕ Add to the article</b> <span class=what>tall sections, your own '
            f'text, a fresh calendar</span></summary><div class=inner data-nolive>{_recipe_row(week, poster.store)}'
            f'<p class=help>Calendar sections are as of {built}. <button name=action value=regen_all class=alt>↻ Regen every '
            f'calendar section</button> <button name=action value=add_text class=alt>+ Add a text section</button> '
            f'<button name=action value=reset class=alt>Start over</button></p></div></details>')
    view = f'/settings/article/view?d={quote(dkey)}'
    # which dates this draft covers, right under the picker (the week the pictures are drawn from)
    dates = f'<p class=help>This article covers <b>{_e(week.range_text)}</b>.</p>' if week is not None else ""
    body = (_picker(poster.store, p["group"], p["which"]) + dates
            + f'<form method=post action=/settings/article data-live data-foldkey="{_e(dkey)}">'
              f'<input type=hidden name=d value="{_e(dkey)}"><input type=hidden name=order value="">{head}'
            + f'<div class=secs data-draglist>{"".join(secs)}</div>'
            + f'<p class=bar><button name=action value=save>Save</button> <span class=livestatus>Changes save on their own.</span> <button type=button class=link data-foldall=close>Fold all</button><button type=button class=link data-foldall=open>Open all</button> '
              f'<a class=btn href="{view}" target=_blank>Open the finished article ↗</a></p></form>')
    style = (".variations{border:1px solid #3d2a3b;border-radius:10px;padding:6px 12px;margin:10px 0}"
             ".varrow{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:4px 0}.varrow b{width:110px}"
             ".var{display:inline-flex;align-items:center;gap:3px;margin:0}.var img{width:56px;height:56px;object-fit:contain;"
             "background:#0e0f14;border-radius:6px}"
             ".row{display:flex;gap:12px;flex-wrap:wrap;align-items:end}.row label{margin:0}.row select{width:auto}"
             "details.sec:has(>summary input[type=checkbox]:not(:checked)){opacity:.55}"
             ".kind{display:inline;color:#889}.recipe select,.recipe input{width:auto}.recipe label{display:inline-block;margin:0 6px}"
             ".box{background:#fff;color:#111;border-radius:8px;"
             "padding:10px 16px;margin-top:8px}.box a{color:#1d9bf0}.box img{max-width:100%;border-radius:6px}"
             ".box .nocopy{font-size:13px;color:#667}.two{display:grid;grid-template-columns:3fr 2fr;gap:14px}"
             "@media(max-width:800px){.two{grid-template-columns:1fr}}.hostpic{width:100%;border-radius:8px;margin-top:8px;"
             "background:#0e0f14}fieldset{border:1px solid #555;border-radius:8px;margin:8px 0}"
             "fieldset label{margin:4px 0}.ai{color:#b7ef33}a.btn{background:#2a2d3a;color:#fff;padding:8px 12px;"
             "border-radius:8px;text-decoration:none;font-weight:bold}.bar{position:sticky;bottom:0;background:#1b1018;"
             "padding:10px 0;margin:0}button[disabled]{opacity:.35}legend .mini{padding:2px 9px;margin-left:4px;font-size:14px}"
             ".cov{width:min(600px,100%);border-radius:8px;display:block}"
             # the five colour dots beside a Colours menu (``_swatch``)
             ".sw{display:inline-flex;vertical-align:middle;border-radius:6px;overflow:hidden;border:1px solid #fff4}"
             ".sw i{display:block;width:15px;height:15px}")
    # ✨ waits for KoboldCpp (one request): show that it's working instead of a page that looks stuck
    body += ("<script>document.querySelector('form[data-live]').addEventListener('submit',e=>{const b=e.submitter;"
             "if(b&&/^(ask|ai):/.test(b.value)){b.textContent='✨ writing… (up to a minute)';"
             "setTimeout(()=>document.querySelectorAll('button').forEach(x=>x.disabled=true),0)}});</script>")
    return frame("Article editor", "📰 Article editor", body, saved, style)


def _recipe_row(week: Any, store: Any = None) -> str:
    """"+ Add a tall section": pick a recipe (flavrpromo/recipes.py), the day or the person it needs and
    straight or diagonal seams; the menus for the other recipes are ignored."""
    if week is None:
        return ""
    o = lambda items: "".join(f'<option value="{_e(v)}">{_e(n)}</option>' for v, n in items)  # noqa: E731
    days = [(str(i), f"{week.date_of(i).strftime('%A')} ({len(week.days[i])})") for i in range(len(week.days))]
    return (f'<p class=recipe><b>+ Add a tall section</b> <select name=recipe>{o(recipes.RECIPES.items())}</select> '
            f'<label>day <select name=recipe_day>{o(days)}</select></label> '
            f'<label>person <select name=recipe_person>{o((n, n) for n in recipes.people(week))}</select></label> '
            f'<select name=recipe_seams>{o(recipes.SEAMS.items())}</select> '
            f'<label>streams <select name=recipe_look>{o(tall.LOOKS.items())}</select></label> '
            f'<button name=action value=add_recipe class=alt>Build it</button> '
            f'<small>(day / person only matter for that recipe; edit the chunks afterwards)</small></p>'
            # a tall picture from a stack: a built-in one or one you saved in the builder (this week's streams / games go in)
            f'<p class=recipe><b>+ Add a tall picture</b> <select name=tall_stack>'
            + o([(f"b:{n}", f"{n} (built-in)") for n in tall.BUILTIN]
                + [(f"t:{n}", n) for n in sorted((store.get(tall.TEMPLATES_KEY) if store else None) or {})])
            + '</select> <button name=action value=add_tall class=alt>Add it</button> '
            '<small>(save your own stacks in the builder with "Save stack")</small></p>')


def _fig_boxes(fig: Dict[str, Any], name: Any) -> str:
    """The host picture's size % / turn / move / mirror boxes (the tall builder's, tall.PIC_NUMBERS) for ``fig`` (its
    saved values); ``name(field)`` gives each input's form name, ``name("on")`` a hidden marker that the boxes were on
    the page. Read back by ``_fig_read``."""
    num = lambda f, label, unit: (  # noqa: E731
        f'<label>{label} <input type=number name="{name(f)}" value="{tall._num(fig, f)}" min={tall.PIC_NUMBERS[f][0]} '
        f'max={tall.PIC_NUMBERS[f][1]} step={5 if f != "pscale" else 10} style="width:5.5em"> {unit}</label> ')
    return (num("pscale", "Size", "%") + num("prot", "Turn", "°") + num("px", "Move right", "px") + num("py", "Move down", "px")
            + f'<input type=hidden name="{name("on")}" value=1><label class=tick><input type=checkbox name="{name("pflip")}" value=1'
              f'{" checked" if fig.get("pflip") else ""}> Mirror</label>')


def _fig_read(form: Any, name: Any) -> Any:
    """The values ``_fig_boxes`` posted, clamped like the chunks' (tall._num); None when the boxes were not on the page."""
    if name("on") not in form:
        return None
    return {**{f: tall._num({f: form.get(name(f))}, f) for f in tall.PIC_NUMBERS}, "pflip": bool(form.get(name("pflip")))}


def _day_picture_menus(p: Dict[str, Any], i: str) -> str:
    """The host picture of a classic day picture: its pose / kind (chibi happy is the default) and which picture of
    that kind's pool (main, built-in extras, uploads), with a small preview. Saved by ``_save_form`` as
    ``daykind_<i>`` / ``dayvar_<i>`` into p["day_kinds"] / p["day_vars"]; ``day_picture`` reads them."""
    key = p["host"]
    have = hosts.pictures(key)
    kind = (p.get("day_kinds") or {}).get(i, "")
    kinds = [("", "Chibi happy (default)")] + [(k, k.replace("_", " ")) for k in hosts.POOLED if have.get(k) and k != "chibi_happy"]
    var = (p.get("day_vars") or {}).get(i, "")
    shown = kind or "chibi_happy"
    vars_ = [("", "auto (the draft's pick)")] + [
        (v, "main" if v == "main" else f"built-in {v[1:]}" if v.startswith("b") else f"#{v}") for v, _ in hosts.variants(key, shown)]
    o = lambda opts, cur: "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{_e(n)}</option>' for v, n in opts)  # noqa: E731
    pin = (p.get("pins") or {}).get(shown, "")
    thumb = (f'<img src="/settings/picture/{key}/{shown}?v={var or pin or "main"}" alt="" style="height:64px;vertical-align:middle">'
             if hosts.exact(key, shown, var or pin or "main") else "")
    fig = (p.get("day_figs") or {}).get(i) or {}
    return (f'<label>Host picture <select name="daykind_{i}">{o(kinds, kind)}</select></label> '
            f'<label>Which one <select name="dayvar_{i}">{o(vars_, var)}</select></label> {thumb}<br>'
            + _fig_boxes(fig, lambda f: f"dayfig_{f}_{i}"))


def _variation_picker(p: Dict[str, Any]) -> str:
    """The "Picture variations" box: for each picture kind of the host with a pool (more than one
    picture, Hosts > Pictures), small thumbnails to pin one by hand, "automatic" = the draft's seed
    picks, and 🎲 to re-roll the automatic ones. Empty when no kind has a pool."""
    rows = []
    for kind in hosts.POOLED:
        opts = hosts.variants(p["host"], kind)
        if len(opts) < 2:
            continue
        cur = (p.get("pins") or {}).get(kind, "")
        cells = [f'<label class=var><input type=radio name="pin_{kind}" value=""{" checked" if not cur else ""}> '
                 f'<span>auto</span></label>']
        for vid, _ in opts:
            img = (f'<img src="/settings/picture/{p["host"]}/{kind}?v={vid}" loading=lazy alt="">'
                   if hosts.exact(p["host"], kind, vid) else "")
            cells.append(f'<label class=var><input type=radio name="pin_{kind}" value="{vid}"'
                         f'{" checked" if cur == vid else ""}>{img}</label>')
        rows.append(f'<div class=varrow><b>{_e(kind.replace("_", " "))}</b> {"".join(cells)}</div>')
    if not rows:
        return ""
    return ('<div class=variations><p><b>🖼️ Picture variations</b> <small>auto = the system picks one of the '
            'pictures from the pool and keeps it for this draft</small> '
            '<button name=action value=reroll_pics class=alt>🎲 Re-roll the automatic ones</button> '
            '<button name=action value=save class=alt>Apply picks</button></p>' + "".join(rows) + '</div>')


def _cover_url(dkey: str, p: Dict[str, Any]) -> str:
    """The cover picture for the page and the copy page: the host's look, or the board's."""
    if p.get("cover_look", "host") == "host":
        return f"/settings/article/cover?d={quote(dkey)}&t={stamp(p)}"
    return "/calendar/cover.png" + article_query(p["group"], p.get("label") or "", int(p.get("off") or 0))


def _save_form(p: Dict[str, Any], form: Any) -> None:
    """Every field of the editor form into the draft (each button saves first, then acts)."""
    for s in p["sections"]:
        s["on"] = bool(form.get(f"on_{s['id']}"))
    for sid in HOST_SECTIONS:
        v = str(form.get(f"pic_{sid}") or "")
        if v in CARD_PICS or (v.startswith("pic:") and v[4:] in hosts.KINDS):
            p.setdefault("pics", {})[sid] = v
    picks = dict(p.get("picks") or {})
    for slot in p.get("candidates") or {}:
        if f"{slot}" not in form:
            continue
        v = str(form.get(slot) or "")
        if v == "__none":
            picks[slot] = ""                    # a day picture without a bubble
            continue
        if v == "__custom":
            v = " ".join(str(form.get(f"{slot}__text") or "").split())[:kobold.MAX_CHARS]
        if v:
            picks[slot] = v
        else:
            picks.pop(slot, None)
    p["picks"] = picks
    for card in ("opener", "desk"):                 # the cards' picture boxes (``_host_controls``)
        fig = _fig_read(form, lambda f, card=card: f"cardfig_{card}_{f}")
        if fig is not None:
            p.setdefault("figs", {})[card] = fig
    for kind in hosts.POOLED:                       # the pool pictures pinned by hand (variation picker)
        if f"pin_{kind}" in form:
            v = str(form.get(f"pin_{kind}") or "")
            if v and v in [vid for vid, _ in hosts.variants(p["host"], kind)]:
                p.setdefault("pins", {})[kind] = v
            else:
                p.setdefault("pins", {}).pop(kind, None)       # "" = automatic (the draft's seed)
    if str(form.get("cover_look") or "") in ("host", "board"):
        p["cover_look"] = str(form.get("cover_look"))
    if str(form.get("cover_figure") or "") in hosts.KINDS:
        p["cover_figure"] = str(form.get("cover_figure"))
    if str(form.get("opener_kind") or "") in ("pose", "chibi"):
        p["opener_kind"] = str(form.get("opener_kind"))
    if str(form.get("desk_kind") or "") in ("desk", "chibi_desk"):
        p["desk_kind"] = str(form.get("desk_kind"))
    if "pose" in form:
        v = str(form.get("pose") or "")
        p["pose"] = v if v in hosts.POSES else ""
    if str(form.get("day_look") or "") in ("host", "board"):
        p["day_look"] = str(form.get("day_look"))
    if str(form.get("day_layout") or "") in host_cards.DAY_LAYOUTS:
        p["day_layout"] = str(form.get("day_layout"))
    if "day_seams" in form and str(form.get("day_seams") or "") in recipes.SEAMS:
        p["day_seams"] = str(form.get("day_seams") or "")
    if "day_stream_look" in form and str(form.get("day_stream_look") or "") in tall.LOOKS:
        p["day_stream_look"] = str(form.get("day_stream_look") or "")
    if str(form.get("day_style") or "") in DAY_STYLES:
        p["day_style"] = str(form.get("day_style"))
    for i in range(7):
        v = str(form.get(f"daystyle_{i}") or "")
        if f"daystyle_{i}" in form and (v in DAY_STYLES or not v):
            p.setdefault("day_styles", {})[str(i)] = v
    for i in range(7):
        v = str(form.get(f"daylayout_{i}") or "")
        if f"daylayout_{i}" in form and (v in host_cards.DAY_LAYOUTS or not v):
            p.setdefault("day_layouts", {})[str(i)] = v
        if f"daykind_{i}" in form:              # the host picture of the day (menus: _day_picture_menus)
            k = str(form.get(f"daykind_{i}") or "")
            k = k if k in hosts.POOLED else ""
            p.setdefault("day_kinds", {})[str(i)] = k
            v = str(form.get(f"dayvar_{i}") or "")
            p.setdefault("day_vars", {})[str(i)] = v if v in [x for x, _ in hosts.variants(p["host"], k or "chibi_happy")] else ""
        fig = _fig_read(form, lambda f, i=i: f"dayfig_{f}_{i}")        # size / turn / move / mirror of that picture
        if fig is not None:
            p.setdefault("day_figs", {})[str(i)] = fig
    if "scheme" in form:                            # the article's colour scheme (flavrpromo/schemes.py)
        v = str(form.get("scheme") or "")
        if v in ("", schemes.RANDOM, schemes.MIX) or (schemes.get(v) and v != p["host"]):
            p["scheme"] = v
    for sid in list(HOST_SECTIONS) + [f"day{i}" for i in range(7)] + list(p.get("talls") or {}):
        if f"scheme_{sid}" in form:                 # one picture's own choice ("" = the article's)
            v = str(form.get(f"scheme_{sid}") or "")
            if v == "host" or (schemes.get(v) and v != p["host"]):
                p.setdefault("schemes", {})[sid] = v
            else:
                p.setdefault("schemes", {}).pop(sid, None)
    for sid in list(p.get("texts") or {}):
        if f"text_{sid}" in form:
            p["texts"][sid] = str(form.get(f"text_{sid}") or "").replace("\r\n", "\n").strip()[:MAX_TEXT]
    p["saved_at"] = time.time()


def _move(p: Dict[str, Any], sid: str, step: int) -> None:
    secs = p["sections"]
    i = next((n for n, s in enumerate(secs) if s["id"] == sid), None)
    if i is not None and 0 <= i + step < len(secs):
        secs[i], secs[i + step] = secs[i + step], secs[i]


def add_routes(app: web.Application, poster: Any) -> None:
    store = poster.store

    async def get(request: web.Request) -> web.Response:
        group = groups.find(request.query.get("group", "")) or "flavr"
        which = _which(request.query.get("which", ""))[0]
        dkey, p, rolled = await current(poster, group, which)       # never an earlier week's draft
        week, _ = await _article(poster, p)
        return web.Response(text=page(poster, dkey, p, rolled or request.query.get("saved", ""), week),
                            content_type="text/html")

    def _back(p: Dict[str, Any], note: str, anchor: str = "") -> web.HTTPSeeOther:
        return web.HTTPSeeOther(f"/settings/article?group={quote(p['group'])}&which={quote(p['which'])}"
                                f"&saved={quote(note)}" + (f"#s-{anchor}" if anchor else ""))

    async def post(request: web.Request) -> web.Response:
        """Every button and the page's own saves. One at a time per draft (host_picker.draft_lock): some
        buttons wait for the calendar or KoboldCpp between reading the draft and saving it."""
        form = await request.post()
        dkey = str(form.get("d") or "")
        if not dkey.startswith(PREFIX):         # (not a draft's key: no lock is made for it)
            raise web.HTTPSeeOther("/settings/article?saved=" + quote("That draft is gone; here's a fresh one."))
        async with host_picker.draft_lock(dkey):
            return await _act(form, dkey)

    async def _act(form: Any, dkey: str) -> web.Response:
        """``post`` with the draft's lock held: save the form into the draft, then do the button's action."""
        p = store.get(dkey) if dkey.startswith(PREFIX) else None
        if not p:
            raise web.HTTPSeeOther("/settings/article?saved=" + quote("That draft is gone; here's a fresh one."))
        migrate(p)
        if is_stale(poster, p):                 # the page was open while the week changed: nothing of it is saved,
            raise _back(p, "")                  # the editor page puts the new week's draft there and says so
        action = str(form.get("action") or "save")
        verb, _, sid = action.partition(":")
        _save_form(p, form)
        note, anchor = "Saved.", sid
        if verb == "reset":
            store.delete(dkey)
            raise _back(p, "Started over: a fresh draft from the calendar.")
        if verb in ("up", "down"):
            _move(p, sid, -1 if verb == "up" else 1)
            note = "Moved."
        elif verb == "remove" and sid in (p.get("texts") or {}):
            p["texts"].pop(sid)
            p["sections"] = [s for s in p["sections"] if s["id"] != sid]
            note, anchor = "Text section removed.", ""
        elif verb == "remove" and sid in (p.get("talls") or {}):
            p["talls"].pop(sid)
            p["sections"] = [s for s in p["sections"] if s["id"] != sid]
            note, anchor = "Tall picture removed.", ""
        elif verb == "add_tall":
            n = 1 + max([int(k[4:]) for k in (p.get("talls") or {}) if k[4:].isdigit()] or [0])
            sid = f"tall{n}"
            kind, _, name = str(form.get("tall_stack") or "b:Week overview").partition(":")
            src = (tall.BUILTIN.get(name) if kind == "b" else (store.get(tall.TEMPLATES_KEY) or {}).get(name)) \
                or tall.BUILTIN["Week overview"]
            week, _ = await _article(poster, p)
            p.setdefault("talls", {})[sid] = {"chunks": tall.renumber(src)}
            recipes.fill(p["talls"][sid]["chunks"], p, week)
            at = next((i for i, s in enumerate(p["sections"]) if s["id"] == "outro"), len(p["sections"]))
            p["sections"].insert(at, {"id": sid, "title": f"Tall picture {n}" if not name or name == "Week overview" else name, "on": True})
            note, anchor = "Added a tall picture (before the outro). Open its chunks to build it.", sid
        elif verb == "order":                   # cards dragged into a new order (panel.SCRIPT): "s-intro,s-day1,..."
            ids = [x[2:] for x in str(form.get("order") or "").split(",") if x.startswith("s-")]
            by = {x["id"]: x for x in p["sections"]}
            if sorted(ids) == sorted(by):
                p["sections"] = [by[x] for x in ids]
                note = "Moved."
        elif verb == "copy" and sid in (p.get("talls") or {}) and any(x["id"] == sid for x in p["sections"]):      # a second copy of a tall section, to vary
            new_id = recipes.next_tall_id(p)
            p["talls"][new_id] = {"chunks": json.loads(json.dumps(p["talls"][sid]["chunks"]))}
            at = next(i for i, x in enumerate(p["sections"]) if x["id"] == sid)
            title = next(x["title"] for x in p["sections"] if x["id"] == sid)
            p["sections"].insert(at + 1, {"id": new_id, "title": f"{title} (copy)", "on": True})
            note, anchor = "Copied; the copy sits right under it.", new_id
        elif verb == "add_recipe":
            week, _ = await _article(poster, p)
            which_recipe = str(form.get("recipe") or "")
            arg = str(form.get("recipe_day") if which_recipe == "day" else form.get("recipe_person") or "")
            built, err = recipes.build(which_recipe, p, week, arg, str(form.get("recipe_seams") or ""), str(form.get("recipe_look") or ""))
            if err:
                note = err
            else:
                ids = recipes.add_to_draft(p, built)
                note = (f"Added {len(ids)} tall section{'' if len(ids) == 1 else 's'} (before the outro). "
                        f"Open the chunks to change them; ✨ writes the remarks.")
                anchor = ids[0]
        elif verb == "aitall" and sid in (p.get("talls") or {}):
            week, _ = await _article(poster, p)
            store.put(dkey, p)                  # keep this page's edits; the writer re-reads the draft
            if recipes.start_lines(poster, dkey, sid, week):
                p["talls"][sid]["ai_state"] = "writing"     # the save below must not wipe what start_lines set
            note = ("KoboldCpp is writing the empty remarks; refresh in a minute or two."
                    if p["talls"][sid].get("ai_state") == "writing" else
                    "KoboldCpp isn't set up." if getattr(poster, "kobold", None) is None else
                    "KoboldCpp is still writing; refresh in a minute.")
        elif verb == "add_text":
            n = 1 + max([int(k[4:]) for k in (p.get("texts") or {}) if k[4:].isdigit()] or [0])
            sid = f"text{n}"
            p.setdefault("texts", {})[sid] = ""
            at = next((i for i, s in enumerate(p["sections"]) if s["id"] == "outro"), len(p["sections"]))
            p["sections"].insert(at, {"id": sid, "title": f"Your text {n}", "on": True})
            note, anchor = "Added a text section (before the outro; move it with ↑ ↓).", sid
        elif verb == "host":
            new = str(form.get("host") or "")
            if new in hosts.HOSTS and new != p["host"]:
                p["host"], p["ai"], p["picks"] = new, [], {}
                # picked pool pictures are the OLD host's ("b2" is another picture in the new host's pool)
                p["pins"], p["day_vars"] = {}, {}
                p["candidates"] = {}
                _host_lines(p)
                week, _ = await _article(poster, p)
                _day_lines(p, week)                 # the day pictures' lines in the new host's voice
                note = f"{hosts.HOSTS[new]['name']} presents this one now."
        elif verb == "reroll_pics":             # 🎲: every automatic pool pick changes (pinned ones stay)
            p["seed"] = int(p.get("seed") or 0) + 1
            note = "Re-rolled the automatic pictures."
        elif verb == "reroll" and sid in (p.get("candidates") or {}):
            note, anchor = reroll(p, sid), slot_section(sid)
        elif verb == "ask" and sid in (p.get("candidates") or {}):
            note, anchor = await ask_slot(poster, p, sid), slot_section(sid)
        elif verb == "redo":                    # "redo:<slot>:<index>": one line rewritten
            slot, _, idx = sid.rpartition(":")
            if slot in (p.get("candidates") or {}) and idx.isdigit():
                note, anchor = await redo_line(poster, p, slot, int(idx)), slot_section(slot)
        elif verb == "regen" and sid in HOST_SECTIONS:
            _host_lines(p, shuffle=True, only=SLOTS[sid])
            note = "New lines."
        elif verb in ("regen", "regen_all"):
            week, a = await _article(poster, p)
            note = _refresh(p, a, sid if verb == "regen" else "")
            if sid.startswith("day") or verb == "regen_all":
                _day_lines(p, week, sid[3:] if verb == "regen" else "")
                _drop_day_talls(p, sid[3:] if verb == "regen" else "")     # tall day pictures are built anew below
            if verb == "regen_all" and _new_numbers(p, hosts.facts(store, week)):
                # the facts moved, so the host lines got the new numbers too (``_new_numbers``)
                note += " The week's numbers changed, so the host lines are new too (lines you typed stay)."
        await ensure_day_talls(poster, p)       # a day just switched to the tall style gets its picture
        p["saved_at"] = time.time()
        store.put(dkey, p)
        if verb == "ai" and sid in HOST_SECTIONS:
            if host_picker.start_ai(poster, dkey, SLOTS[sid]):
                note = "KoboldCpp is writing new lines; refresh in a minute or two."
            else:
                note = "KoboldCpp isn't set up." if getattr(poster, "kobold", None) is None else \
                    "KoboldCpp is still writing; refresh in a minute."
        raise _back(p, note, anchor)

    async def picture(request: web.Request) -> web.StreamResponse:
        """A host section's picture: a card drawn with Chromium, or one of the host's pictures as it is."""
        dkey = request.query.get("d", "")
        p = store.get(dkey) if dkey.startswith(PREFIX) else None
        sec = request.query.get("sec", "")
        if not p or sec not in HOST_SECTIONS:
            raise web.HTTPNotFound()
        pic = (p.get("pics") or {}).get(sec, "none")
        if pic in ("opener", "desk"):
            if poster.shooter is None:
                raise web.HTTPServiceUnavailable(text="No Chromium for pictures.")
            migrate(p)
            with _looks(p):
                png = await poster.shooter.png(schemes.recolour(host_picker.card_html(p, pic), scheme_for(p, sec)))
            return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})
        kind = pic[4:] if pic.startswith("pic:") else ""
        migrate(p)
        with _looks(p):
            path: Optional[Any] = hosts.picture(p["host"], kind) if kind in hosts.KINDS else None
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def day_picture(request: web.Request) -> web.Response:
        """A day picture in the host's look (host_cards.day), with the draft's line for that day."""
        dkey = request.query.get("d", "")
        p = store.get(dkey) if dkey.startswith(PREFIX) else None
        if p:
            migrate(p)
        try:
            i = int(request.query.get("day", ""))
        except ValueError:
            raise web.HTTPNotFound()
        if not p or not 0 <= i <= 6:
            raise web.HTTPNotFound()
        if poster.shooter is None:
            raise web.HTTPServiceUnavailable(text="No Chromium for pictures.")
        week, _ = await _article(poster, p)
        if i >= len(week.days):                     # a review has 3 or 4 days, not 7
            raise web.HTTPNotFound()
        await poster.images.fetch_all(week)         # the stream thumbnails, cached like the board's
        kind = (p.get("day_kinds") or {}).get(str(i), "")
        pins = dict(p.get("pins") or {})
        if (p.get("day_vars") or {}).get(str(i)):       # the day's own pick of the pool overrides the draft's pin for its kind
            pins[kind or "chibi_happy"] = p["day_vars"][str(i)]
        with hosts.look(p.get("seed"), pins):
            png = await poster.shooter.png(schemes.recolour(host_cards.day(
                p["host"], week, i, poster.images.data_url, host_picker.chosen(p, f"day{i}"), chibi_kind=kind,
                fx=tall.picture_fx((p.get("day_figs") or {}).get(str(i)) or {}),
                layout=(p.get("day_layouts") or {}).get(str(i)) or p.get("day_layout", "wall")), scheme_for(p, f"day{i}")))
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})

    async def cover_picture(request: web.Request) -> web.Response:
        """The X Article cover in the host's look (host_cards.cover), 5:2 like the board's cover."""
        dkey = request.query.get("d", "")
        p = store.get(dkey) if dkey.startswith(PREFIX) else None
        if not p:
            raise web.HTTPNotFound()
        migrate(p)
        if poster.shooter is None:
            raise web.HTTPServiceUnavailable(text="No Chromium for pictures.")
        week, _ = await _article(poster, p)
        await poster.images.fetch_all(week)
        heading = host_picker.heading_of(p, "Week in Review")
        with _looks(p):
            page_ = host_cards.cover(p["host"], week, poster.images.data_url, heading, p.get("cover_figure") or "happy")
            png = await poster.shooter.png(schemes.recolour(page_, scheme_for(p)), size=(COVER_W, COVER_H))
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})

    async def view(request: web.Request) -> web.Response:
        """The finished article on the copy page (flavrpromo/web.py ``article_html``)."""
        dkey = request.query.get("d", "")
        p = store.get(dkey) if dkey.startswith(PREFIX) else None
        if not p:
            raise web.HTTPNotFound()
        migrate(p)
        week, a = await _article(poster, p)
        out = finished(dkey, p)
        out["title"], out["pictures"] = a["title"], a["pictures"]
        q = article_query(p["group"], p.get("label") or "", int(p.get("off") or 0))
        back = (f'<p class="tip"><a style="color:#2ae0d4" href="/settings/article?group={quote(p["group"])}'
                f'&which={quote(p["which"])}">← back to the article editor</a></p>')
        # the zip holds the board-look day pictures, so it's only offered when the article uses those
        zip_url = "/calendar/article.zip" + q if p.get("day_look", "host") == "board" else ""
        return web.Response(text=article_html(out, "/calendar.png" + q, zip_url,
                                              _cover_url(dkey, p), top=back),
                            content_type="text/html", charset="utf-8")

    app.router.add_get("/settings/article", get)
    app.router.add_post("/settings/article", post)
    app.router.add_get("/settings/article/picture", picture)
    app.router.add_get("/settings/article/view", view)
    app.router.add_get("/settings/article/day", day_picture)
    app.router.add_get("/settings/article/cover", cover_picture)


__all__ = ["add_routes", "new_draft", "finished", "section_html", "draft_key"]
