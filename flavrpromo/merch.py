"""
Merch & sponsors per streamer (owner 2026-12-02, plan "Merch & sponsors",
/mnt/project-files/merch-sponsors/MERCH_SPONSORS_PLAN.md section 3).

Each person on the master list keeps a short list of entries (store table ``merch``, shared by every
server that follows them, like sign-off lines):
  * kind "merch": their own product. ``starts`` = the drop day (YYYY-MM-DD), ``ends`` = the last day
    it's on sale ("" = no end). No ad label.
  * kind "sponsor": a paid deal. Always carries an ad label (AD_LABELS; "Ad" when none is given, never
    blank, the same rule as Stream Core's core/promos.py). ``days`` = the streams the person marks as
    sponsored (dates, YYYY-MM-DD). ``hosts_ok`` = Clark and Colette may mention it on that day's
    go-live card (off by default). The sponsor's line is used exactly as typed: nothing rewrites it,
    and no KoboldCpp line is ever asked to describe the product.

Where it shows (``mark`` sets Tile.drop / Tile.sponsor in flavrpromo/calendar.py build_week, and
``drop_days`` fills Week.drops):
  * the calendar: a lime DROP chip on the day's heading and a MERCH DROP tag on that person's stream
    that day; a sponsored stream gets an amber SPONSORED · AD tag. Board picture (render.py), the day
    and tall pictures (render.merch_pill via host_cards.py / tall.py), the post's list
    (calendar_post.line), the copy-ready text (share.py) and the .ics feed (web.py);
  * the go-live card: a "New today" field on drop day, and the sponsor's own line with its label on a
    sponsored stream (``live_fields``, flavrpromo/bot.py live_embed);
  * the host's line on that card: slots merch_drop, merch_last_chance, sponsor_stream
    (flavrpromo/hosts.py ``promo_line``; sponsors only with hosts_ok, and the line always names it an ad).

Commands (``register_friend`` from flavrpromo/bot.py, ``register_me`` from flavrpromo/talent.py):
  /friend promo add name kind item ... | remove name number | list name     owner or Manage Server
  /me promo add kind item ... | remove number | list                         the linked person's own
The website's dashboard (vtuberhq-site, flavrpromo/sitelink.py) edits these same rows: talents add and
remove their own, server managers and the owner can hide one (merch.hidden).

Dates are the bot's TZ (Settings.timezone): a drop "on Dec 5" is that whole local day.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

import discord
from discord import app_commands

from .store import Store

KINDS = ("merch", "sponsor")
AD_LABELS = ("Ad", "Sponsored", "Paid partnership")   # the same list as Stream Core core/promos.py AD_LABELS
MAX_ITEMS = 15            # entries one person can keep
MAX_NAME, MAX_LINE, MAX_CODE = 60, 200, 40            # characters
MAX_DAYS = 31             # sponsored stream dates on one sponsor entry
DROP_COLOUR = "#b6f03c"   # lime: the DROP chip and MERCH DROP tag (mock-up 6)
AD_COLOUR = "#f5a524"     # amber: SPONSORED · AD (the same amber as FlaVR Bot's sponsor embeds)


def today_for(bot: Any) -> date:
    """Today in the bot's time zone (Settings.timezone, env TZ); the plain date when there is none."""
    from zoneinfo import ZoneInfo
    try:
        return datetime.now(ZoneInfo(bot.settings.timezone)).date()
    except Exception:
        return date.today()


# ── tidying what people type ───────────────────────────────────────────
def one_line(text: Any, n: int) -> str:
    """No line breaks, single spaces, at most ``n`` characters."""
    return " ".join(str(text or "").split())[:n]


def safe_link(url: Any) -> str:
    """An http(s) link or "" (anything else, like javascript:, is dropped)."""
    url = str(url or "").strip()
    return url[:500] if url.lower().startswith(("https://", "http://")) else ""


def parse_date(text: Any, today: date) -> Optional[str]:
    """A typed date as YYYY-MM-DD, or None when it can't be read. Takes "2026-12-05", "12/5" or
    "12-05" (month first; the next such date from ``today`` when the year is left out) and "today".
    "" stays "" (no date)."""
    s = str(text or "").strip().lower()
    if not s:
        return ""
    if s == "today":
        return today.isoformat()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})", s)
        if m:
            d = date(today.year, int(m[1]), int(m[2]))
            if d < today and (today - d).days > 31:      # "1/10" typed in December = next January
                d = date(today.year + 1, d.month, d.day)
            return d.isoformat()
    except ValueError:
        return None
    return None


def parse_days(text: Any, today: date) -> Tuple[List[str], List[str]]:
    """A comma list of sponsored stream dates → (sorted dates, the parts that weren't dates)."""
    good, bad = [], []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        d = parse_date(part, today)
        (good if d else bad).append(d or part)
    return sorted(set(good))[:MAX_DAYS], bad


def label_of(row: Dict[str, Any]) -> str:
    """The ad label a sponsor shows (never blank); "" for merch."""
    if row.get("kind") != "sponsor":
        return ""
    label = str(row.get("label") or "")
    return label if label in AD_LABELS else AD_LABELS[0]


def days_of(row: Dict[str, Any]) -> List[str]:
    """A sponsor entry's sponsored stream dates (stored as a comma list)."""
    return [d for d in str(row.get("days") or "").split(",") if d]


# ── what runs when ─────────────────────────────────────────────────────
def on_sale(row: Dict[str, Any], day: str) -> bool:
    """Merch on sale on ``day`` (YYYY-MM-DD): started (or no start) and not ended."""
    return row.get("kind") == "merch" and (not row.get("starts") or row["starts"] <= day) and \
        (not row.get("ends") or day <= row["ends"])


# Entries hidden on the website (merch.hidden: a server manager or the owner took them down there,
# flavrpromo/sitelink.py) stay in the numbered list but show nowhere: every "what runs when" helper
# below skips them.
def drops_on(rows: Iterable[Dict[str, Any]], day: str) -> List[Dict[str, Any]]:
    """Merch whose drop day is ``day``."""
    return [r for r in rows if r.get("kind") == "merch" and r.get("starts") == day and not r.get("hidden")]


def last_day(rows: Iterable[Dict[str, Any]], day: str) -> List[Dict[str, Any]]:
    """Merch whose last day on sale is ``day`` (and that dropped before it: a one-day drop is a drop)."""
    return [r for r in rows if r.get("kind") == "merch" and r.get("ends") == day and r.get("starts") != day
            and not r.get("hidden")]


def sponsored_on(rows: Iterable[Dict[str, Any]], day: str) -> List[Dict[str, Any]]:
    """Sponsor entries that mark ``day``'s streams as sponsored."""
    return [r for r in rows if r.get("kind") == "sponsor" and day in days_of(r) and not r.get("hidden")]


def day_of(ts: float, tz: Any) -> str:
    return datetime.fromtimestamp(ts, tz).date().isoformat()


def mark(store: Store, tiles: Iterable[Any], tz: Any) -> None:
    """Give each tile its person's drop names (``Tile.drop``) and sponsor (``Tile.sponsor`` +
    ``Tile.ad_label``) for the day it starts on. Called by flavrpromo/calendar.py build_week."""
    cache: Dict[int, List[Dict[str, Any]]] = {}
    for t in tiles:
        pid = getattr(t, "person_id", 0)
        if not pid:
            continue
        if pid not in cache:
            cache[pid] = store.merch(pid)
        rows = cache[pid]
        if not rows:
            continue
        day = day_of(t.at, tz)
        t.drop = [r["name"] for r in drops_on(rows, day)]
        sp = sponsored_on(rows, day)
        if sp:
            t.sponsor, t.ad_label = sp[0]["name"], label_of(sp[0])


def drop_days(store: Store, person_ids: Iterable[int], first: date, days: int) -> List[List[str]]:
    """For each of ``days`` days from ``first``: the names of the people (of ``person_ids``) with a merch
    drop that day, for the day heading's DROP chip (Week.drops; also when they don't stream that day)."""
    out: List[List[str]] = [[] for _ in range(days)]
    rows = [r for r in store.merch() if r["person_id"] in set(person_ids)]
    for r in rows:
        if r["kind"] != "merch" or not r.get("starts") or r.get("hidden"):
            continue
        i = (date.fromisoformat(r["starts"]) - first).days
        if 0 <= i < days and r["person_name"] not in out[i]:
            out[i].append(r["person_name"])
    return out


def tag_texts(t: Any) -> List[str]:
    """The tags a stream shows: "MERCH DROP" and / or its sponsor tag ("SPONSORED · AD" for the label Ad,
    else the label itself in capitals)."""
    out = []
    if getattr(t, "drop", None):
        out.append("MERCH DROP")
    if getattr(t, "sponsor", ""):
        # the label decides the words: "SPONSORED · AD", "SPONSORED", "PAID PARTNERSHIP" (always one of them)
        label = (getattr(t, "ad_label", "") or AD_LABELS[0]).upper()
        out.append("SPONSORED · AD" if label == "AD" else label)
    return out


def list_suffix(t: Any, md: bool = True) -> str:
    """The words after a stream in the text lists. ``md`` (the Discord post, calendar_post.line and
    share.py's embed): " *🛍️ merch drop: Hoodie · 💼 Sponsored (Ad): GoFast*". Plain (the .ics feed,
    web.py): " · merch drop: Hoodie · Sponsored (Ad): GoFast". "" when the stream has neither."""
    parts = []
    if getattr(t, "drop", None):
        parts.append(("🛍️ " if md else "") + "merch drop: " + ", ".join(t.drop))
    if getattr(t, "sponsor", ""):
        parts.append(("💼 " if md else "") + f"Sponsored ({getattr(t, 'ad_label', '') or AD_LABELS[0]}): {t.sponsor}")
    if not parts:
        return ""
    text = " · ".join(parts)
    return f" *{discord.utils.escape_markdown(text)}*" if md else " · " + text


# ── the go-live card (flavrpromo/bot.py live_embed) ────────────────────
def live_fields(store: Store, person_id: int, day: str) -> List[Tuple[str, str]]:
    """Fields for a go-live card on ``day``: ("🛍️ New today", merch with links and codes) on drop day
    and ("💼 Sponsored · Ad", the sponsor's line exactly as typed) on a sponsored stream."""
    rows = store.merch(person_id)
    out = []
    drops = drops_on(rows, day)
    if drops:
        out.append(("🛍️ New today", "\n".join(_item_md(r) for r in drops)[:1024]))
    for r in sponsored_on(rows, day)[:1]:
        out.append((f"💼 Sponsored · {label_of(r)}", _item_md(r)[:1024]))
    return out


def _item_md(r: Dict[str, Any]) -> str:
    """One entry for an embed: linked name, its line, its code."""
    esc = discord.utils.escape_markdown
    name = esc(r["name"])
    out = f"[{name}]({r['link']})" if r.get("link") else f"**{name}**"
    if r.get("line"):
        out += f": {esc(r['line'])}"
    if r.get("code"):
        out += f" (code `{r['code'].replace('`', '')}`)"
    return out


def host_promo(store: Store, person_id: int, day: str) -> Tuple[str, Dict[str, str]]:
    """Which promo line the host may add to a go-live card on ``day``: (slot, blanks) or ("", {}).
    Order: a drop today, merch's last day, then a sponsored stream the person let the hosts mention.
    Read by flavrpromo/bot.py _host_say → hosts.promo_line."""
    rows = store.merch(person_id)
    drop = drops_on(rows, day)
    if drop:
        return "merch_drop", {"merch": drop[0]["name"]}
    last = last_day(rows, day)
    if last:
        return "merch_last_chance", {"merch": last[0]["name"]}
    sp = [r for r in sponsored_on(rows, day) if r.get("hosts_ok")]
    if sp:
        return "sponsor_stream", {"sponsor": sp[0]["name"], "ad_label": label_of(sp[0])}
    return "", {}


# ── listing and editing (shared by /friend promo and /me promo) ────────
def describe(r: Dict[str, Any]) -> str:
    """One entry as the list shows it."""
    esc = discord.utils.escape_markdown
    if r["kind"] == "sponsor":
        head = f"💼 **{esc(r['name'])}** [{label_of(r)}]"
        when = ("sponsored streams: " + ", ".join(days_of(r))) if days_of(r) else "no sponsored streams marked"
        when += " · hosts may mention it" if r.get("hosts_ok") else ""
    else:
        head = f"🛍️ **{esc(r['name'])}**"
        when = (f"drops {r['starts']}" if r.get("starts") else "on sale") + (f", until {r['ends']}" if r.get("ends") else "")
    extra = "".join(f" · {x}" for x in (f"code {r['code']}" if r.get("code") else "", "<" + r["link"] + ">"
                                        if r.get("link") else "") if x)
    line = f"\n   {esc(r['line'])}" if r.get("line") else ""
    hidden = " · **hidden** (taken down on the website)" if r.get("hidden") else ""
    return f"{head}: {when}{extra}{hidden}{line}"


def listing(rows: List[Dict[str, Any]], who: str, own: bool = False) -> str:
    """The numbered list (the numbers ``remove`` takes)."""
    if not rows:
        return "You have no merch or sponsors yet." if own else f"{who} has no merch or sponsors yet."
    head = "Your merch & sponsors:" if own else f"{who}'s merch & sponsors:"
    return head + "\n" + "\n".join(f"{i}. {describe(r)}" for i, r in enumerate(rows, 1))


def add(store: Store, person: Dict[str, Any], kind: str, name: str, *, line: str = "", link: str = "",
        code: str = "", starts: str = "", ends: str = "", days: str = "", label: str = "",
        hosts_ok: bool = False, picture: str = "", today: Optional[date] = None, by: str = "",
        own: bool = False) -> str:
    """Add one entry after tidying it; the answer to show. ``today`` reads dates without a year."""
    today = today or date.today()
    if kind not in KINDS:
        return "Pick merch or sponsor."
    name = one_line(name, MAX_NAME)
    if not name:
        return "Give it a name."
    if len(store.merch(person["id"])) >= MAX_ITEMS:
        return f"{person['name']} already has {MAX_ITEMS} entries. Remove one first."
    if link and not safe_link(link):
        return "The link has to start with https:// (or http://)."
    s, e = parse_date(starts, today), parse_date(ends, today)
    if s is None or e is None:
        return "I couldn't read a date. Use 2026-12-05 or 12/5."
    if s and e and e < s:
        return "The end date is before the start date."
    day_list, bad = parse_days(days, today) if kind == "sponsor" else ([], [])
    if bad:
        return f"I couldn't read these dates: {', '.join(bad)}. Use 2026-12-05 or 12/5, with commas between."
    store.merch_add(person_id=person["id"], kind=kind, name=name, line=one_line(line, MAX_LINE),
                    link=safe_link(link), code=one_line(code, MAX_CODE), picture=safe_link(picture),
                    starts=s, ends=e, days=",".join(day_list),
                    label=(label if label in AD_LABELS else AD_LABELS[0]) if kind == "sponsor" else "",
                    hosts_ok=1 if (kind == "sponsor" and hosts_ok) else 0, added_by=by)
    note = "" if kind == "merch" or day_list else \
        "\nTip: add the dates of the sponsored streams (sponsored_days) so the calendar marks them."
    return f"Added. {listing(store.merch(person['id']), person['name'], own)}{note}"[:1900]


def remove(store: Store, person: Dict[str, Any], number: int, own: bool = False) -> str:
    row = store.merch_remove(person["id"], number)
    if row is None:
        return f"No entry {number}. {listing(store.merch(person['id']), person['name'], own)}"[:1900]
    return f"Removed {row['name']}."


async def _say(inter: discord.Interaction, msg: str) -> None:
    await inter.response.send_message(msg[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
                                      suppress_embeds=True)


_KIND_CHOICES = [app_commands.Choice(name="Merch (my own product)", value="merch"),
                 app_commands.Choice(name="Sponsor (a paid deal, always labelled as an ad)", value="sponsor")]
_LABEL_CHOICES = [app_commands.Choice(name=x, value=x) for x in AD_LABELS]
_DESCRIBE = dict(item="Shown on the calendar and cards", line="One short line (sponsors: exactly as the sponsor approved it)",
                 link="Shop or sponsor link (https://)", code="Discount code, if any",
                 starts="Merch drop day: 2026-12-05 or 12/5", ends="Last day on sale (merch)",
                 sponsored_days="Sponsors: dates of the sponsored streams, comma between",
                 label="Sponsors: the ad label (Ad by default)",
                 hosts_may_mention="Sponsors: Clark and Colette may mention it on that day's go-live card",
                 picture="Picture link (https://), for later use on cards")


def register_friend(friend: app_commands.Group, bot: Any,
                    managers_only: Callable[[discord.Interaction], Awaitable[bool]], person_auto: Any = None) -> None:
    """Adds /friend promo (anyone's entries; owner or Manage Server). Called by flavrpromo/bot.py
    before it adds the /friend group to the command tree; ``person_auto`` suggests names.
    "friend promo add" / "remove" are in bot.SHARED_FACTS: the entries belong to the streamer."""
    store: Store = bot.store

    async def find(inter: discord.Interaction, name: str) -> Optional[Dict[str, Any]]:
        if not await managers_only(inter):
            return None
        p = store.person(name)
        if not p:
            await _say(inter, f"No one called {name}. Add them with /friend add first.")
        return p

    group = app_commands.Group(name="promo", description="Someone's merch drops and sponsors, for the calendar",
                               parent=friend)

    @group.command(name="add", description="Add merch or a sponsor for someone")
    @app_commands.describe(**_DESCRIBE)
    @app_commands.choices(kind=_KIND_CHOICES, label=_LABEL_CHOICES)
    async def friend_add(inter: discord.Interaction, name: str, kind: app_commands.Choice[str], item: str,
                         line: Optional[str] = None, link: Optional[str] = None, code: Optional[str] = None,
                         starts: Optional[str] = None, ends: Optional[str] = None,
                         sponsored_days: Optional[str] = None, label: Optional[app_commands.Choice[str]] = None,
                         hosts_may_mention: bool = False, picture: Optional[str] = None):
        p = await find(inter, name)
        if p:
            await _say(inter, add(store, p, kind.value, item, line=line or "", link=link or "", code=code or "",
                                  starts=starts or "", ends=ends or "", days=sponsored_days or "",
                                  label=label.value if label else "", hosts_ok=hosts_may_mention,
                                  picture=picture or "", today=today_for(bot), by=str(inter.user.id)))

    @group.command(name="remove", description="Remove one of someone's entries (number from list)")
    async def friend_remove(inter: discord.Interaction, name: str, number: app_commands.Range[int, 1, MAX_ITEMS]):
        p = await find(inter, name)
        if p:
            await _say(inter, remove(store, p, number))

    @group.command(name="list", description="Someone's merch and sponsors, numbered")
    async def friend_list(inter: discord.Interaction, name: str):
        p = await find(inter, name)
        if p:
            await _say(inter, listing(store.merch(p["id"]), p["name"]))

    if person_auto is not None:
        for cmd in (friend_add, friend_remove, friend_list):
            cmd.autocomplete("name")(person_auto)


def register_me(me: app_commands.Group, bot: Any,
                mine: Callable[[discord.Interaction], Awaitable[Optional[Dict[str, Any]]]]) -> None:
    """Adds /me promo (the linked person's own entries). Called by flavrpromo/talent.py with its ``me``
    group and ``mine`` (the person linked to whoever typed the command, or None)."""
    store: Store = bot.store
    own = app_commands.Group(name="promo", description="Your merch drops and sponsors, for the calendar", parent=me)

    @own.command(name="add", description="Add your merch or a sponsor")
    @app_commands.describe(**_DESCRIBE)
    @app_commands.choices(kind=_KIND_CHOICES, label=_LABEL_CHOICES)
    async def me_add(inter: discord.Interaction, kind: app_commands.Choice[str], item: str,
                     line: Optional[str] = None, link: Optional[str] = None, code: Optional[str] = None,
                     starts: Optional[str] = None, ends: Optional[str] = None,
                     sponsored_days: Optional[str] = None, label: Optional[app_commands.Choice[str]] = None,
                     hosts_may_mention: bool = False, picture: Optional[str] = None):
        p = await mine(inter)
        if p:
            await _say(inter, add(store, p, kind.value, item, line=line or "", link=link or "", code=code or "",
                                  starts=starts or "", ends=ends or "", days=sponsored_days or "",
                                  label=label.value if label else "", hosts_ok=hosts_may_mention,
                                  picture=picture or "", today=today_for(bot), by=str(inter.user.id), own=True))

    @own.command(name="remove", description="Remove one of your entries (number from list)")
    async def me_remove(inter: discord.Interaction, number: app_commands.Range[int, 1, MAX_ITEMS]):
        p = await mine(inter)
        if p:
            await _say(inter, remove(store, p, number, own=True))

    @own.command(name="list", description="Your merch and sponsors, numbered")
    async def me_list(inter: discord.Interaction):
        p = await mine(inter)
        if p:
            await _say(inter, listing(store.merch(p["id"]), p["name"], own=True))
