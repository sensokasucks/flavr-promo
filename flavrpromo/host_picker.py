"""
Hosted reviews and the line picker (owner 2026-11-20: "the bot always waits for my picks").

With hosts on (/host setup on), a Friday / Monday review doesn't post at its time. Instead:
  1. ``ready`` (called by flavrpromo/calendar_post.py at review time) picks the host
     (flavrpromo/hosts.py ``choose``), works out the review's facts and the candidate lines for
     every slot, saves them as a pending review (kv host_review.<label>.<group>, listed in kv
     host_reviews) and DMs the owner a link to the picker page. It keeps answering "not yet".
  2. The owner opens http://<this PC>:3871/hosts/pick, picks a line per slot (or types their own),
     can swap the host, previews the two cards, and presses "Post it".
  3. The next calendar tick finds the picks: the opener card, the normal review board, then the
     desk sign-off card go out in that order, and the pending review is cleared.
  With KOBOLD_URL set, KoboldCpp writes more lines for every slot in the background as soon as the
  review starts waiting (``start_ai``, flavrpromo/kobold.py); they appear first in each slot with a ✨,
  and the page's "Write more" button asks again. KoboldCpp offline = template lines only.
  Banter (owner 2026-11-22: hosts answering each other): slot "reply" holds the OTHER host's short
  answers to the opener (their "reply" template lines, KoboldCpp's real answers in front); the picked
  one is drawn on the opener card (flavrpromo/host_cards.py ``_reply``) and "no reply this time"
  leaves it off (an empty pick). Off for good: settings page, Hosts (flavrpromo/hosts.py ``banter``).
  The Sunday preview (label "preview", owner 2026-11-21) works the same way with the week ahead's
  facts (hosts.preview_facts): an opener card only (no desk card), then the new week's board.
  Unlike a review, the board is the week's main post, so after the owner's wait limit (kv
  host_preview_wait hours, default PREVIEW_WAIT; settings page, Hosts; 0 = wait for ever) it posts
  on its own without the host (flavrpromo/calendar_post.py ``refresh``).
  An hour after the first DM, if nothing is picked, one more DM nudges (NUDGE_AFTER). Nothing ever
  posts without the owner's picks; a review that is never picked simply never posts. /calendar
  post review: (by hand) still posts the plain review at once.

The page has no password, like the rest of port 3871 (home network only; never forward the port).
Who calls it: flavrpromo/calendar_post.py (``ready``, ``post_card``, ``done``),
flavrpromo/__main__.py (``add_routes`` on the bot's web server).
"""

from __future__ import annotations

import asyncio
import html
import logging
import random
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from aiohttp import web

from . import groups, host_cards, hosts, kobold
from .panel import frame

log = logging.getLogger("flavrpromo.host_picker")
NUDGE_AFTER = 3600.0            # seconds after the first DM before the one reminder
INDEX = "host_reviews"          # kv: the pending review keys, for the picker page
HEADINGS = {"week": "Week in Review", "weekend": "Weekend in Review", "preview": "Week Ahead"}
PREVIEW_WAIT = 3                # hours the Sunday board waits for the preview picks (kv host_preview_wait)
PREVIEW_SLOTS = ("opener", "note", "reply")  # the preview's slots (no desk card): what KoboldCpp is asked for
NO_REPLY = "__none"             # the form value of a "reply" slot's "no reply" choice (saved as an empty pick)
_tasks: Dict[str, "asyncio.Task[None]"] = {}     # KoboldCpp writing for a pending review (key → task)
_locks: Dict[str, asyncio.Lock] = {}             # one per draft / pending review key (``draft_lock``)


def draft_lock(k: str) -> asyncio.Lock:
    """The lock of one draft or pending review (kv key ``k``). Everything that reads a draft, waits for
    something (the calendar, KoboldCpp, IGDB) and then saves the WHOLE draft back holds it from the read
    to the save, so a slow save can't write an old copy over what another one saved meanwhile (the
    background ✨ writers' lines, a menu the page saved by itself). Held by: the article editor's and the
    tall builder's POST handlers (flavrpromo/article_editor.py, tall_page.py), ``_write`` below and
    flavrpromo/recipes.py ``_write_all`` (only around their own re-read + save, never while KoboldCpp
    writes). Not re-entrant: code already inside it must not take it again."""
    return _locks.setdefault(k, asyncio.Lock())


def key_of(label: str, group: str) -> str:
    return f"host_review.{label}.{group}"


def _index(store: Any) -> List[str]:
    return [k for k in (store.get(INDEX) or []) if store.get(k)]


def waiting(store: Any) -> List[str]:
    """The pending review keys (/host list counts them)."""
    return _index(store)


def post_title(group: str, label: str) -> str:
    """What a pending post is called in DMs and on the picker page: "FlaVR week in review",
    "FlaVR week ahead" (the Sunday preview)."""
    return f"{groups.name(group)} week ahead" if label == "preview" else groups.heading(group, True, label)


def candidates(key: str, p: Dict[str, Any]) -> Dict[str, List[str]]:
    """Every slot's template lines for host ``key``: the preview's (opener + notes) or a review's."""
    f = p.get("facts") or {}
    return hosts.preview_candidates(key, f) if p.get("label") == "preview" else hosts.review_candidates(key, f)


def preview_wait(store: Any) -> float:
    """Hours the Sunday board waits for the preview picks (settings page, Hosts); 0 = for ever."""
    v = store.get("host_preview_wait")
    return float(PREVIEW_WAIT if v is None else v)


def make(store: Any, group: str, label: str, week: Any, start_iso: str, host: str = "") -> Dict[str, Any]:
    """A fresh pending review (or Sunday preview, ``label`` "preview"): host, facts, notes and
    candidate lines (nothing picked)."""
    key = host or hosts.choose(store)
    if label == "preview":
        f = hosts.preview_facts(week)
        return {"group": group, "label": label, "start": start_iso, "host": key, "facts": f,
                "notes": hosts.preview_notes(f), "candidates": hosts.preview_candidates(key, f), "picks": {},
                "ready": False, "asked_at": time.time(), "nudged": False,
                "opener_kind": random.choice(("pose", "chibi"))}
    f = hosts.facts(store, week)
    # regular or chibi picture on each card, picked at random so the two mix (Sen 2026-11-21); the
    # picker page's "opener picture" / "desk picture" switches change them
    return {"group": group, "label": label, "start": start_iso, "host": key, "facts": f,
            "notes": hosts.notes(f), "candidates": hosts.review_candidates(key, f), "picks": {},
            "ready": False, "asked_at": time.time(), "nudged": False,
            "opener_kind": random.choice(("pose", "chibi")), "desk_kind": random.choice(("desk", "chibi_desk"))}


async def ready(poster: Any, group: str, label: str, start_iso: str) -> Optional[Dict[str, Any]]:
    """The picked review when the owner has posted their picks, else None (still waiting; the first
    call makes the pending review and DMs the picker link, a later one may nudge once)."""
    store = poster.store
    k = key_of(label, group)
    p = store.get(k)
    if p and p.get("start") != start_iso:
        p = None                                    # an older review never picked: replaced by this one
    if not p:
        if label == "preview":                      # the new week's board as it stands (nothing to fill in)
            week = poster.build(group, poster.week_of(0))
        else:
            await poster.backfill_review(label)
            week = poster.build_review(group, label)
        p = make(store, group, label, week, start_iso)
        p["asked_at"] = poster.clock()               # the calendar's clock (tests set it)
        store.put(k, p)
        store.put(INDEX, sorted(set(_index(store)) | {k}))
        ai = start_ai(poster, k)
        await _dm(poster, f"🎙️ The {post_title(group, label)} is ready for {hosts.HOSTS[p['host']]['name']}. "
                          f"Pick the lines and it posts: {link(poster)}"
                          + (" (KoboldCpp is writing more lines; they show up on the page in a few minutes)" if ai else ""))
        return None
    if p.get("ready"):
        return p
    if not p.get("nudged") and poster.clock() - float(p.get("asked_at") or 0) >= NUDGE_AFTER:
        p["nudged"] = True
        store.put(k, p)
        await _dm(poster, f"⏰ The {post_title(group, label)} is still waiting for your picks: {link(poster)}")
    return None


def start_ai(poster: Any, k: str, only: tuple = ()) -> bool:
    """Ask KoboldCpp (poster.kobold, None = KOBOLD_URL not set) for lines for pending review ``k`` in
    the background; False when it can't (not set up, or already writing for it). ``k`` can also be
    an article editor draft (flavrpromo/article_editor.py: the same shape), and ``only`` limits the
    slots (kobold.Kobold.write; () = all)."""
    kob = getattr(poster, "kobold", None)
    if kob is None or (k in _tasks and not _tasks[k].done()):
        return False
    p = poster.store.get(k)
    if not p:
        return False
    if not only and p.get("label") == "preview":
        only = PREVIEW_SLOTS                        # no desk card on the preview: don't ask for its lines
    p["ai_state"] = "writing"
    poster.store.put(k, p)
    _tasks[k] = asyncio.get_running_loop().create_task(_write(poster, k, p["host"], only))
    return True


async def _write(poster: Any, k: str, host: str, only: tuple = ()) -> None:
    """The background half of ``start_ai``: new lines go first in each slot (marked in p["ai"])."""
    store = poster.store
    p = store.get(k) or {}
    try:
        # reply_to: the opener on the page now, for the other host's answers when no new opener is written
        got = await poster.kobold.write(host, p.get("facts") or {}, heading_of(p, "review"),
                                        p.get("notes") or [], reply_to=chosen(p, "opener"),
                                        **({"only": only} if only else {}))
    except Exception:
        log.exception("KoboldCpp lines failed")
        got = {}
    async with draft_lock(k):                       # a save that is waiting for something finishes first
        p = store.get(k)                            # re-read: the owner may have saved picks meanwhile
        if not p or p.get("host") != host:
            return                                  # posted, replaced or host swapped: these lines don't fit
        ai = list(p.get("ai") or [])
        for slot, lines in got.items():
            if slot in (p.get("candidates") or {}):
                new = [x for x in lines if x not in p["candidates"][slot]]
                p["candidates"][slot] = new + p["candidates"][slot]
                ai += new
        p["ai"] = ai
        # nothing usable: unreachable, or it answered in a shape parse couldn't read (shown with its answer)
        raw = str(getattr(poster.kobold, "last_raw", "") or "")
        p["ai_state"] = "done" if got else "nolines" if raw.strip() else "offline"
        p["ai_raw"] = "" if got else raw[:300]
        store.put(k, p)


def link(poster: Any) -> str:
    return f"{poster.web_url or 'http://<this PC>:3871'}/hosts/pick"


async def _dm(poster: Any, text: str) -> None:
    try:
        await poster.discord.dm_owner(text)
    except Exception as e:                          # a DM failing mustn't stop the calendar
        log.info("picker DM failed: %s", e)


def chosen(p: Dict[str, Any], slot: str) -> str:
    """The picked line for a slot, else its first candidate (previews before picking)."""
    if slot in (p.get("picks") or {}):
        return p["picks"][slot]
    c = (p.get("candidates") or {}).get(slot) or []
    return c[0] if c else ""


def heading_of(p: Dict[str, Any], fallback: str = "In Review") -> str:
    """The card heading: an article draft's own (p["heading"], "This Week"), else the review's."""
    return p.get("heading") or HEADINGS.get(p.get("label") or "", fallback)


def _fx(p: Dict[str, Any], card: str) -> str:
    """The card picture's own size / turn / mirror / move as CSS (article drafts only: p["figs"][card], set in the
    article editor; a pending review has none)."""
    from . import tall
    return tall.picture_fx((p.get("figs") or {}).get(card) or {})


def card_html(p: Dict[str, Any], card: str) -> str:
    """The opener or desk card for pending review (or article draft) ``p``. p["pose"] (article
    editor) picks the opener pose by hand; else it follows the facts (hosts.pose)."""
    key, f = p["host"], p.get("facts") or {}
    if card == "opener":
        notes = p.get("notes") or []
        preview = p.get("label") == "preview"
        # the preview points at the week ahead (sleepy when nothing is planned yet)
        pose = p.get("pose") if p.get("pose") in hosts.POSES else \
            ("sleepy" if not f.get("planned") else "pointing") if preview else hosts.pose(f)
        return host_cards.opener(key, heading_of(p), str(f.get("range") or ""),
                                 chosen(p, "opener"), notes, [chosen(p, f"note{i}") for i in range(len(notes))],
                                 pose, p.get("opener_kind") == "chibi", preview=preview,
                                 reply=chosen(p, "reply"), reply_key=hosts.other(key), fx=_fx(p, "opener"))
    return host_cards.desk(key, chosen(p, "desk_highlight"), chosen(p, "desk_nudge"), chosen(p, "desk_signoff"),
                           p.get("desk_kind") or "desk", fx=_fx(p, "desk"))


async def post_card(poster: Any, channel: str, p: Dict[str, Any], card: str) -> None:
    """Post the opener or desk card in the review's channel (text only without Chromium)."""
    h = hosts.HOSTS[p["host"]]
    png = None
    if poster.shooter is not None:
        try:
            png = await poster.shooter.png(card_html(p, card))
        except Exception as e:
            log.warning("host card picture failed: %s", e)
    text = chosen(p, "opener") if card == "opener" else \
        "\n".join(x for x in (chosen(p, "desk_highlight"), chosen(p, "desk_nudge"), chosen(p, "desk_signoff")) if x)
    if card == "opener" and chosen(p, "reply"):         # banter: the other host's answer (text-only posts)
        o = hosts.HOSTS[hosts.other(p["host"])]
        text += f"\n{o['emoji']} {o['name']}: {chosen(p, 'reply')}"
    data = {"title": f"{h['emoji']} {h['name']} · {HEADINGS.get(p['label'], '')}".strip(" ·"),
            "colour": int(h["accent"].lstrip("#"), 16), "fields": [], "description": text if not png else "",
            "empty": False}
    await poster.discord.cal_send(channel, data, png, f"{p['host']}-{card}-{p['start']}.png")


def done(store: Any, p: Dict[str, Any]) -> None:
    store.delete(key_of(p["label"], p["group"]))
    store.put(INDEX, [k for k in _index(store)])


# ── the picker page ────────────────────────────────────────────────────
def _e(s: Any) -> str:
    return html.escape(str(s or ""))


AI_STATES = {"writing": "writing lines… (refresh in a minute or two)", "done": "its lines are marked ✨",
             "offline": "couldn't be reached, so only the template lines are here",
             "nolines": "answered, but not with lines it could read (its answer is below; try again)"}


def _switch(p: Dict[str, Any], name: str, legend: str, options: Any) -> str:
    """Radio buttons for one of a pending review's picture switches (opener_kind / desk_kind)."""
    cur = p.get(name) or options[0][0]
    return (f"<fieldset><legend>{_e(legend)}</legend>"
            + "".join(f'<label><input type=radio name={name} value={v}{" checked" if cur == v else ""}> {_e(n)}</label>'
                      for v, n in options) + "</fieldset>")


def page(store: Any, saved: str = "", ai_on: bool = False) -> str:
    """The picker page. ``ai_on``: KOBOLD_URL is set (shows KoboldCpp's state and the Write more button)."""
    blocks = []
    for k in _index(store):
        p = store.get(k)
        h = hosts.HOSTS[p["host"]]
        preview = p.get("label") == "preview"       # the Sunday preview: opener card only
        slots = []
        for slot, cands in (p.get("candidates") or {}).items():
            title = slot.replace("_", " ")
            if slot.startswith("note"):
                i = int(slot[4:])
                n = (p.get("notes") or [{}] * (i + 1))[i]
                title = f"note: {n.get('label', '').lower()} ({n.get('value', '')})"
            if slot == "reply":                         # banter: the other host answers the opener
                title = f"{hosts.HOSTS[hosts.other(p['host'])]['name']} answers the opener (on the opener card)"
            cur = chosen(p, slot)
            ai = set(p.get("ai") or [])
            opts = "".join(
                f'<label><input type=radio name="{slot}" value="{_e(c)}"{" checked" if c == cur else ""}> '
                f'{"✨ " if c in ai else ""}{_e(c)}</label>'
                for c in cands)
            custom = cur if cur and cur not in cands else ""
            opts += (f'<label><input type=radio name="{slot}" value="__custom"{" checked" if custom else ""}> your own: '
                     f'<input name="{slot}__text" value="{_e(custom)}" maxlength={kobold.MAX_CHARS}></label>')
            if slot == "reply":
                off = slot in (p.get("picks") or {}) and not p["picks"][slot]
                opts += (f'<label><input type=radio name="{slot}" value="{NO_REPLY}"{" checked" if off else ""}> '
                         f'no reply this time</label>')
            slots.append(f"<fieldset><legend>{_e(title)}</legend>{opts}</fieldset>")
        q = f"key={quote(k)}&t={int(time.time())}"
        blocks.append(
            f'<section><h2>{_e(post_title(p["group"], p["label"]))} · {_e(p["facts"].get("range"))}</h2>'
            f'<form method=post><input type=hidden name=key value="{_e(k)}">'
            f'<p>Host: <b>{_e(h["emoji"])} {_e(h["name"])}</b> <button name=action value=swap>Swap host</button></p>'
            + (f'<p class=ai>✨ KoboldCpp: {_e(AI_STATES.get(p.get("ai_state") or "", "ready"))} '
               f'<button name=action value=ai>Write more</button></p>' if ai_on else "")
            + "".join(slots)
            # each card's picture: regular or chibi (hosts.py kinds; the other one peeks on the opener)
            + _switch(p, "opener_kind", "opener picture", (("pose", "regular"), ("chibi", "chibi")))
            + ("" if preview else _switch(p, "desk_kind", "desk picture", (("desk", "regular"), ("chibi_desk", "chibi"))))
            + f'<p><button name=action value=save>Save and preview</button> '
            f'<button name=action value=post class=go>Post it</button></p></form>'
            f'<div class=prev><img src="/hosts/preview.png?{q}&card=opener" alt="opener preview">'
            + ("" if preview else f'<img src="/hosts/preview.png?{q}&card=desk" alt="desk preview">')
            + '</div></section>')
    body = "".join(blocks) or "<p>Nothing is waiting for picks right now.</p>"
    # drawn in the panel (flavrpromo/panel.py, Articles > Line picker) with a few styles of its own
    return frame("Host line picker", "🎙️ Line picker", body, saved, style=(
        "fieldset{border:1px solid #555;margin:10px 0;border-radius:8px}"
        "input[type=text],input:not([type]){width:60%}.go{background:#2ae0d4!important;color:#000!important}"
        ".ai{color:#b7ef33}.prev img{width:100%;margin-top:10px;border-radius:8px}"))


def add_routes(app: web.Application, poster: Any) -> None:
    store = poster.store

    async def get(request: web.Request) -> web.Response:
        return web.Response(text=page(store, request.query.get("saved", ""), getattr(poster, "kobold", None) is not None),
                            content_type="text/html")

    async def post(request: web.Request) -> web.Response:
        form = await request.post()
        k = str(form.get("key") or "")
        p = store.get(k) if k in _index(store) else None
        if not p:
            raise web.HTTPSeeOther("/hosts/pick?saved=That+review+isn%27t+waiting+any+more.")
        action = str(form.get("action") or "save")
        if action == "ai":
            msg = ""                                # keeps the page as it is; start_ai below
        elif action == "swap":
            others = [h for h in hosts.HOSTS if h != p["host"]] or [p["host"]]
            p["host"] = others[0]
            p["candidates"] = candidates(p["host"], p)
            p["picks"], p["ai"] = {}, []
            msg = f"Swapped to {hosts.HOSTS[p['host']]['name']}."
        else:
            picks = {}
            for slot in p.get("candidates") or {}:
                v = str(form.get(slot) or "")
                if v == NO_REPLY:
                    picks[slot] = ""                # kept as an empty pick: ``chosen`` then gives no line
                    continue
                if v == "__custom":
                    v = " ".join(str(form.get(f"{slot}__text") or "").split())[:kobold.MAX_CHARS]
                if v:
                    picks[slot] = v
            p["picks"] = picks
            if str(form.get("desk_kind") or "") in ("desk", "chibi_desk"):
                p["desk_kind"] = str(form.get("desk_kind"))
            if str(form.get("opener_kind") or "") in ("pose", "chibi"):
                p["opener_kind"] = str(form.get("opener_kind"))
            msg = "Saved."
            if action == "post":
                p["ready"] = True
                msg = "Posting now: opener, then the board." if p.get("label") == "preview" else \
                    "Posting now: opener, board, then the desk card."
        store.put(k, p)
        if action == "swap" or action == "ai":          # new lines from KoboldCpp for this host
            if start_ai(poster, k):
                msg += " KoboldCpp is writing more lines." if action == "swap" else "KoboldCpp is writing more lines."
            elif action == "ai":
                msg = "KoboldCpp isn't set up (KOBOLD_URL)." if getattr(poster, "kobold", None) is None else \
                    "KoboldCpp is still writing; refresh in a minute."
        poster.poke()
        raise web.HTTPSeeOther(f"/hosts/pick?saved={quote(msg.strip())}")

    async def preview(request: web.Request) -> web.Response:
        k = request.query.get("key", "")
        p = store.get(k) if k in _index(store) else None
        if not p:
            raise web.HTTPNotFound()
        if poster.shooter is None:
            raise web.HTTPServiceUnavailable(text="No Chromium for pictures.")
        png = await poster.shooter.png(card_html(p, "desk" if request.query.get("card") == "desk" else "opener"))
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})

    app.router.add_get("/hosts/pick", get)
    app.router.add_post("/hosts/pick", post)
    app.router.add_get("/hosts/preview.png", preview)
