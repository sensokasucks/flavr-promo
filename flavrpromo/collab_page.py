"""
The Collabs page: http://<this PC>:3871/settings/collabs (Calendar > Collabs in the panel menu,
flavrpromo/panel.py NAV). The web side of flavrpromo/collabs.py, for when a phone DM isn't handy.

One week at a time (?week=-1 last week ... 1 next week; WEEKS_BACK weeks back at most), picked with
the arrows at the top, so a collab from last week can still be marked (owner 2026-12-01: "NiiCola and
Cara Malone streamed together but i have no way to mark that"). Sections (each its own form; a save
redirects back to the same week with a note, like the other settings pages):
  Waiting for you   possible collabs (a title @mentions a friend / group): Confirm or Not a collab,
                    the same as the DM buttons (collabs.decide)
  Collabs           one card per collab that gets the highlight: its streams (each with Take out; they
                    may start and end at different times, owner 2026-12-01) and its TAGS, people tagged
                    by hand, one per line with an optional channel link ("TofuIchigo twitch.tv/tofuichigo"),
                    whether the bot follows them or not (collabs.set_tags / parse_tags). A collab its title
                    found (not linked yet) shows the same way; saving tags on it makes it a linked collab.
                    The box also lists the names the streams' titles found (collabs.box_tags), so it is the
                    whole list of people outside the linked streams; saving it replaces that list
                    (set_tags whole_box; owner 2026-12-01, a title's @handle looked like a third person).
  Link streams      every stream of the week as a tick box, by day; tick the ones that were one collab,
                    tag anyone else, and add them to a new collab or to one of the week's
                    (collabs.link_streams)
  Not collabs       ones you said no to; "Confirm" changes your mind
  Spotting          the kv "collab_detect" switch (also /collab detect)

Every change pokes the calendar (CalendarPoster.poke) so the boards redraw with or without the gold.
No password, like the rest of port 3871 (home network only; never forward the port).
Who calls it: flavrpromo/__main__.py (``add_routes`` on the web server).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Tuple
from urllib.parse import quote

from aiohttp import web

from . import collabs
from .panel import _e, frame

HEADING = "🤝 Collabs"          # the label in panel.NAV
WEEKS_BACK = 8                  # how many weeks back the arrows go (older streams are rarely re-marked)
STYLE = (".co{display:flex;gap:10px;align-items:center;flex-wrap:wrap;background:#0e0f14;border-radius:10px;"
         "padding:8px 12px;margin:8px 0;border-left:4px solid #ffc83d}.co b{color:#ffc83d}.co .t{color:#aab;font-size:14px;"
         "flex:1;min-width:200px}.co form{display:flex;gap:6px;margin:0}.co.no{border-left-color:#555;opacity:.8}"
         ".co.no b{color:#ccd}.weeks{display:flex;gap:12px;align-items:center;margin:4px 0 6px}.weeks b{font-size:18px}"
         ".ck{border-left:4px solid #ffc83d;background:#0e0f14;border-radius:10px;padding:8px 12px;margin:10px 0}"
         ".ck .s{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:4px 0;border-bottom:1px solid #2a1f29}"
         ".ck .s b{color:#ffc83d}.ck .s .t{color:#aab;font-size:14px;flex:1;min-width:180px}"
         ".ck textarea{min-height:52px}.ck .acts{display:flex;gap:8px;margin-top:6px;flex-wrap:wrap}"
         ".day{margin:8px 0 2px;font-weight:bold;color:#2ae0d4}.pick{display:flex;gap:8px;align-items:baseline;margin:3px 0}"
         ".pick small{display:inline;color:#aab}")


def _clock(ts: float, tz: Any) -> str:
    d = datetime.fromtimestamp(ts, tz)
    return f"{d.hour % 12 or 12}{':%02d' % d.minute if d.minute else ''} {'AM' if d.hour < 12 else 'PM'}"


def _when(ts: float, tz: Any) -> str:
    """"Thu Nov 26, 7:30 PM" in the bot's time zone (TZ)."""
    d = datetime.fromtimestamp(ts, tz)
    return f"{d:%a %b} {d.day}, {_clock(ts, tz)}"


def _week(poster: Any, off: int) -> Tuple[float, float, datetime]:
    """[start, end) unix s of the Sunday-to-Saturday week ``off`` weeks from this one (CalendarPoster.week_of)."""
    start = poster.week_of(off)
    d = (start + timedelta(days=7)).date()
    end = datetime(d.year, d.month, d.day, tzinfo=start.tzinfo)
    return start.timestamp(), end.timestamp(), start


def _form(week: int, body: str) -> str:
    """A form that posts to this page and comes back to the same week."""
    return f'<form method=post action=/settings/collabs><input type=hidden name=week value={week}>{body}</form>'


def _row(r: Dict[str, Any], tz: Any, buttons: str, week: int) -> str:
    """One possible / dismissed collab: who, with whom, when, the title, the buttons."""
    who = collabs.with_text(collabs.names(r["partners"]), 6)
    return (f'<div class="co{" no" if r["state"] == "dismissed" else ""}"><span><b>{_e(r["name"])}</b> {_e(who)}<br>'
            f'<small>{_e(_when(float(r["at"]), tz))}</small></span><span class=t>{_e(r.get("title") or "")}</span>'
            + _form(week, f'<input type=hidden name=id value={int(r["id"])}>{buttons}') + '</div>')


def _card(store: Any, rows: List[Dict[str, Any]], tags: List[Dict[str, str]], link: int, tz: Any, week: int) -> str:
    """One collab: its streams (each with Take out) and its tag box. ``link`` 0 = a title-found collab
    not linked yet (one stream; saving tags links it)."""
    streams = ""
    for r in rows:
        out = (f'<button class=alt name=action value=takeout>Take out</button>' if link else
               '<button class=alt name=action value=dismiss>Not a collab</button>')
        streams += (f'<div class=s><span><b>{_e(r["name"])}</b><br><small>{_e(_when(float(r["at"]), tz))}</small></span>'
                    f'<span class=t>{_e(r.get("title") or "")}</span>'
                    + _form(week, f'<input type=hidden name=id value={int(r["id"])}>{out}') + '</div>')
    first = rows[0]
    hidden = (f'<input type=hidden name=link value={link}>' if link else f'<input type=hidden name=id value={int(first["id"])}>')
    tags = collabs.box_tags(store, rows, tags)      # names its titles found go in the box too, one per line
    tag_form = _form(week, hidden + '<label>Tagged (anyone, followed or not; one per line, a channel link is '
                     f'optional)<textarea name=tags rows=2 placeholder="TofuIchigo twitch.tv/tofuichigo">{_e(collabs.tags_text(tags))}'
                     '</textarea></label><div class=acts><button name=action value=tags>Save tags</button>'
                     + (f'<button class=alt name=action value=delete>Delete collab</button>' if link else "") + '</div>')
    return f'<div class=ck>{streams}{tag_form}</div>'


def page(poster: Any, saved: str = "", week: int = 0) -> str:
    store, tz = poster.store, poster.tz
    week = max(-WEEKS_BACK, min(1, int(week)))
    a, b, start = _week(poster, week)
    rows = store.collabs_between(a, b)
    last = start + timedelta(days=6)
    label = {0: "This week", -1: "Last week", 1: "Next week"}.get(week, f"{-week} weeks ago")
    arrows = (f'<div class=weeks>{f"<a href=?week={week - 1}>◀ earlier</a>" if week > -WEEKS_BACK else ""}'
              f'<b>{label} · {start:%b} {start.day} – {last:%b} {last.day}</b>'
              f'{f"<a href=?week={week + 1}>later ▶</a>" if week < 1 else ""}</div>')
    yes = '<button name=action value=confirm>🤝 Confirm</button>'
    no = '<button class=alt name=action value=dismiss>Not a collab</button>'
    waiting = "".join(_row(r, tz, yes + no, week) for r in rows if r["state"] == "suggested") or \
        "<p class=help>Nothing waiting. Stream titles of this week and next are read for @mentions every minute.</p>"
    # the week's collabs: hand-made ones (whole link, even streams just outside the week) + lone title-found ones
    cards, menu, seen = [], [], set()
    for r in rows:
        if r["state"] != "confirmed":
            continue
        link = int(r.get("link") or 0)
        if link and link not in seen:
            seen.add(link)
            members = store.collabs_in_link(link)
            data = store.link_get(link) or {"tags": []}
            cards.append(_card(store, members, data["tags"], link, tz, week))
            menu.append(f'<option value={link}>Add to: {_e(", ".join(dict.fromkeys(m["name"] for m in members)))}</option>')
        elif not link:
            cards.append(_card(store, [r], [], 0, tz, week))
    confirmed = "".join(cards) or "<p class=help>No collabs this week yet.</p>"
    # every stream of the week as a tick box, by day
    picks, day = "", ""
    for s in collabs.streams_between(store, a, b):
        d = datetime.fromtimestamp(s["at"], tz)
        if f"{d:%a %b %d}" != day:
            day = f"{d:%a %b %d}"
            picks += f'<div class=day>{_e(f"{d:%A %b} {d.day}")}</div>'
        length = "" if s["kind"] == "scheduled" else f' – {_clock(s["end"], tz)}'
        picks += (f'<label class=pick><input type=checkbox name=stream value="{s["pid"]}:{int(s["at"])}">'
                  f'<b>{_e(s["name"])}</b> <small>{_e(_clock(s["at"], tz) + length)}'
                  f'{" (planned)" if s["kind"] == "scheduled" else ""} · {_e(s["title"][:80])}</small></label>')
    link_form = _form(week, picks + '<label>Also tag (people the bot doesn\'t follow too; one per line, a channel link is optional)'
                      '<textarea name=tags rows=2 placeholder="TofuIchigo twitch.tv/tofuichigo"></textarea></label>'
                      f'<label><select name=link><option value=0>A new collab</option>{"".join(menu)}</select></label>'
                      '<p><button name=action value=link>Link as one collab</button></p>') if picks else \
        "<p class=help>Nobody streamed or planned a stream this week.</p>"
    dismissed = "".join(_row(r, tz, yes, week) for r in rows if r["state"] == "dismissed")
    on = collabs.enabled(store)
    spot = _form(week, f'<input type=hidden name=action value=detect>'
                 f'<label><input type=checkbox name=on value=1{" checked" if on else ""}> Read stream titles for @mentions '
                 '(and "w/", "with", "ft." + a name the bot follows)</label>'
                 '<small>A title that @mentions another group or a friend (not the streamer\'s own group or channel) '
                 'becomes a possible collab: you get a DM with Confirm / Not a collab (/pings set collab), and it is '
                 'listed here. Hashtags like #flavr are never read.</small><p><button>Save</button></p>')
    body = (arrows
            + f'<section><h2>Waiting for you</h2>{waiting}</section>'
            + f'<section><h2>Collabs (gold on the calendars)</h2>{confirmed}</section>'
            + '<section><h2>Link streams</h2><p class=help>Tick the streams that were one collab (they can start and end at '
              f'different times) and tag anyone else who was in it.</p>{link_form}</section>'
            + (f'<section><h2>Not collabs</h2>{dismissed}</section>' if dismissed else "")
            + f'<section><h2>Spotting</h2>{spot}</section>')
    return frame("Collabs · FlaVR Promo", HEADING, body, saved, STYLE)


def _back(note: str, week: int = 0) -> web.HTTPSeeOther:
    return web.HTTPSeeOther(f"/settings/collabs?week={week}&saved={quote(note)}")


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(str(v))
    except (TypeError, ValueError):
        return default


def add_routes(app: web.Application, poster: Any) -> None:
    """GET /settings/collabs (the page, ?week=) and POST /settings/collabs (action = confirm | dismiss |
    link | takeout | tags | delete | detect)."""
    store = poster.store

    async def get(request: web.Request) -> web.Response:
        return web.Response(text=page(poster, request.query.get("saved", ""), _int(request.query.get("week"))),
                            content_type="text/html")

    async def post(request: web.Request) -> web.Response:
        form = await request.post()
        action = str(form.get("action") or "")
        week = _int(form.get("week"))
        cid = _int(form.get("id"))
        if action in ("confirm", "dismiss"):
            row = collabs.decide(store, cid, action == "confirm", poster.clock())
            poster.poke()
            if row is None:
                raise _back("That collab is gone.", week)
            raise _back(f"{'Confirmed' if action == 'confirm' else 'Not a collab'}: {row['name']} "
                        f"{collabs.with_text(collabs.names(row['partners']))}.", week)
        if action == "link":
            picked = []
            for v in form.getall("stream", []):
                pid, at = _int(str(v).split(":")[0]), _int(str(v).split(":")[-1])
                if pid and at:
                    title = next((s["title"] for s in collabs.streams_between(store, at - 1, at + 1, pid)), "")
                    picked.append((pid, float(at), title))
            tags = collabs.parse_tags(str(form.get("tags") or ""))
            link = _int(form.get("link"))
            if link and not store.link_get(link):
                link = 0
            if not picked and not link:
                raise _back("Tick the streams that were one collab first.", week)
            if len(picked) < 2 and not tags and not link:
                raise _back("Tick two or more streams, or tag who else was in it.", week)
            link = collabs.link_streams(store, picked, tags, link=link, now=poster.clock())
            poster.poke()
            who = ", ".join(dict.fromkeys(r["name"] for r in store.collabs_in_link(link)))
            raise _back(f"Linked: {who}" + (f" + tagged {', '.join(t['name'] for t in tags)}" if tags else "") + ".", week)
        if action == "takeout":
            collabs.unlink(store, cid)
            poster.poke()
            raise _back("Taken out of the collab.", week)
        if action == "tags":
            tags = collabs.parse_tags(str(form.get("tags") or ""))
            link = _int(form.get("link"))
            if not link:                        # a title-found collab: tagging makes it a linked one
                row = store.collab_get(cid)
                if not row:
                    raise _back("That collab is gone.", week)
                link = collabs.link_streams(store, [(row["person_id"], float(row["at"]), row.get("title") or "")],
                                            now=poster.clock())
            if not store.link_get(link):
                raise _back("That collab is gone.", week)
            collabs.set_tags(store, link, tags, whole_box=True)
            poster.poke()
            raise _back(f"Tags saved ({len(tags)}).", week)
        if action == "delete":
            collabs.delete_link(store, _int(form.get("link")))
            poster.poke()
            raise _back("Collab deleted.", week)
        if action == "detect":
            store.put("collab_detect", bool(form.get("on")))
            raise _back("Spotting on." if form.get("on") else "Spotting off (confirmed collabs keep their highlight).", week)
        raise _back("Nothing changed.", week)

    app.router.add_get("/settings/collabs", get)
    app.router.add_post("/settings/collabs", post)
