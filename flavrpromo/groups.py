"""
Groups of people: FlaVR, Friends and Community are built in, more can be added with /group add (owner or
Manage Server). Each group has its own go-live channel, calendar post, recap and share text, all
keyed by the group's key (a short lower-case slug of its name, e.g. "Art Pals" → "art-pals").

Saved in the database (kv ``groups``): {key: {"name": shown name, "colour": "#rrggbb"}} for the
custom groups only (plus, for any group, what the website's dashboard set: "blurb", and the group page
extras of 2026-12-03 "discord" / "mascot_name" / "mascot_lines" / "mascot_picture" / "scheme", and
"site_hidden" (2026-12-10), see ``update``); the built-in three are in DEFAULTS and can't be removed (their colour and name
can be changed). Removing a custom group moves its people to Friends.

Per server (many servers, 2026-12-03): kv ``groups`` is each server's own (flavrpromo/store.py), so the
functions here answer for the CURRENT server. Other servers start with OTHER_DEFAULTS ("main" under
the server's name, and Friends) instead of FlaVR / Friends / Community.

Who reads it: everything that used to know only "flavr" / "friends": flavrpromo/bot.py (commands,
group autocomplete, go-live colours), calendar.py (board title), calendar_post.py (one post per
group), render.py (the board's colours; only FlaVR gets the logo and its four colours), share.py,
web.py (?group=). ``init(store)`` is called once at start by flavrpromo/__main__.py (and by tests);
before that only the defaults exist.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

DEFAULTS: Dict[str, Dict[str, str]] = {
    "flavr": {"name": "FlaVR", "colour": "#f72ca2"},       # the logo's pink (it also uses lime, yellow, teal)
    "friends": {"name": "Friends", "colour": "#2ae0d4"},   # plain teal
    # streams members add from their self-promo posts (flavrpromo/promo.py); its board only posts once
    # /community report-channel (or /setup calendar-channel) picks a channel. People can be put in it
    # too (/friend group), and are then followed like anyone else.
    "community": {"name": "Community", "colour": "#9b6bff"},   # violet: not one of the FlaVR logo's colours
}
# Every OTHER server the bot serves (many servers, 2026-12-03) starts with these two instead: "main"
# is shown under that server's own name (``_defaults``), and neither gets the FlaVR logo or colours.
# The community calendar (flavrpromo/promo.py) is home-only for now, so there is no "community" here.
OTHER_DEFAULTS: Dict[str, Dict[str, str]] = {
    "main": {"name": "Main", "colour": "#2ae0d4"},
    "friends": {"name": "Friends", "colour": "#9b6bff"},
}
MAX_GROUPS = 20             # Discord autocomplete shows 25 choices; leave room
_store: Any = None


def init(store: Any) -> None:
    global _store
    _store = store


def _defaults() -> Dict[str, Dict[str, str]]:
    """The built-in groups of the CURRENT server (flavrpromo/store.py ``as_server``): DEFAULTS at home,
    OTHER_DEFAULTS elsewhere with "main" named after the server."""
    if _store is None or _store.is_home():
        return DEFAULTS
    row = _store.server_row(_store.current) or {}
    return {**OTHER_DEFAULTS, "main": {**OTHER_DEFAULTS["main"], "name": (row.get("name") or "Main")[:40]}}


def default_key() -> str:
    """The group used when none is named: "flavr" at home, "main" in other servers."""
    return next(iter(_defaults()))


def _saved() -> Dict[str, Dict[str, str]]:
    return dict((_store.get("groups") or {}) if _store is not None else {})


def all_groups() -> Dict[str, Dict[str, Any]]:
    """{key: {name, colour, blurb, discord, mascot_name, mascot_lines, mascot_picture, scheme, builtin}} in order:
    FlaVR, Friends, then custom ones by name. ``blurb`` is the short text the website shows under the
    group's name ("" = none); ``discord`` / ``mascot_*`` are the website group page's "Join our Discord"
    invite link and mascot, ``scheme`` its colour scheme on the website (EXTRAS). All of them are set on the website's dashboard
    (flavrpromo/sitelink.py) and only sent back to the website."""
    saved = _saved()
    out: Dict[str, Dict[str, Any]] = {}
    defaults = _defaults()
    for k, d in defaults.items():
        out[k] = {"blurb": "", **EXTRAS, **d, **saved.get(k, {}), "builtin": True}
    for k in sorted((k for k in saved if k not in defaults), key=lambda k: saved[k].get("name", k).lower()):
        out[k] = {**EXTRAS, **{f: saved[k][f] for f in EXTRAS if f in saved[k]},
                  "name": saved[k].get("name") or k, "colour": saved[k].get("colour") or "#2ae0d4",
                  "blurb": saved[k].get("blurb") or "", "builtin": False}
    return out


def keys() -> List[str]:
    return list(all_groups())


def name(key: str) -> str:
    return all_groups().get(key, {}).get("name") or key.title()


def colour(key: str) -> str:
    """"#rrggbb" for this group (unknown → teal)."""
    return all_groups().get(key, {}).get("colour") or "#2ae0d4"


def colour_int(key: str) -> int:
    return int(colour(key).lstrip("#"), 16)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:30]


def find(text: Optional[str], default: Optional[str] = None) -> Optional[str]:
    """A group's key from what someone typed (its key or its name, any case); ``default`` when blank
    (left out: the server's first group, ``default_key``), None when there's no such group."""
    if not (text or "").strip():
        return default_key() if default is None else default
    g = all_groups()
    t = text.strip().lower()
    for k, info in g.items():
        if t in (k, info["name"].lower(), slug(info["name"])):
            return k
    return None


def parse_colour(text: str) -> Optional[str]:
    """"#ff8800" / "ff8800" / "f80" → "#ff8800" (None when it isn't a colour)."""
    t = (text or "").strip().lstrip("#").lower()
    if re.fullmatch(r"[0-9a-f]{3}", t):
        t = "".join(c * 2 for c in t)
    return "#" + t if re.fullmatch(r"[0-9a-f]{6}", t) else None


def add(display: str, col: str = "#2ae0d4") -> str:
    """Make a custom group; returns its key ("" when the name is empty, taken, or there are too many)."""
    key = slug(display)
    if not key or find(display, default="") or key in all_groups() or len(all_groups()) >= MAX_GROUPS:
        return ""
    saved = _saved()
    saved[key] = {"name": display.strip()[:40], "colour": col}
    _store.put("groups", saved)
    return key


BLURB_MAX = 300             # letters; the website's limit too (vtuberhq/sitedata.py BLURB_MAX)
# The website group page extras (2026-12-03), set on the website's dashboard and only sent back there
# (flavrpromo/sitelink.py checks them before ``update``). Limits = the website's (vtuberhq/sitedata.py
# MASCOT_NAME_MAX, MASCOT_LINE_MAX, MAX_MASCOT_LINES, INVITE_RE): keep them in step.
# "scheme" (2026-12-03): the group's own colour scheme on its website pages (vtuberhq-site
# vtuberhq/themes.py keys, the same names as this bot's article schemes in flavrpromo/schemes.py, e.g.
# "ocean"; "" = the website's own). The bot doesn't use it itself; sitelink.SCHEME_RE checks its shape.
# "site_hidden" (Sen 2026-12-10): True keeps the group off every public website page (the built-in
# Friends / Community can't be removed, and several "friends" groups could show the same people twice).
# Set with /group website here or the website's group page; the bot itself still posts for the group.
EXTRAS: Dict[str, Any] = {"discord": "", "mascot_name": "", "mascot_lines": [], "mascot_picture": "", "scheme": "",
                          "site_hidden": False}
MASCOT_NAME_MAX = 40        # letters
MASCOT_LINE_MAX = 140       # letters per speech bubble line
MAX_MASCOT_LINES = 12
# "Join our Discord": an invite link, https only (empty = no button, the default)
INVITE_RE = re.compile(r"^https://(?:discord\.gg|(?:www\.)?discord(?:app)?\.com/invite)/[A-Za-z0-9-]{2,32}/?$")


def update(key: str, display: Optional[str] = None, col: Optional[str] = None,
           blurb: Optional[str] = None, **extras: Any) -> None:
    """Rename a group, change its colour, its website blurb or a website extra (``extras``: any of
    EXTRAS' names, already checked by the caller); the built-in groups too. The key never changes.
    ``blurb`` "" clears it, None leaves it; an extra left out stays as it is."""
    saved = _saved()
    cur = dict(saved.get(key, {}))
    if display:
        cur["name"] = display.strip()[:40]
    if col:
        cur["colour"] = col
    if blurb is not None:
        cur["blurb"] = blurb.strip()[:BLURB_MAX]
    for f, v in extras.items():
        if f in EXTRAS:
            cur[f] = v
    saved[key] = cur
    _store.put("groups", saved)


def remove(key: str) -> bool:
    """Delete a custom group (False for FlaVR / Friends or an unknown one)."""
    saved = _saved()
    if key in _defaults() or key not in saved:
        return False
    saved.pop(key)
    _store.put("groups", saved)
    return True


def title(key: str, recap: bool, label: str = "") -> str:
    """The board's heading: FlaVR keeps "THIS WEEK" (its logo says the rest). ``label`` "weekend" = the
    weekend review (flavrpromo/calendar.py REVIEWS; "week" reads like the old recap)."""
    what = "WEEKEND IN REVIEW" if label == "weekend" else "WEEK IN REVIEW"
    if key == "flavr":
        return what if recap else "THIS WEEK"
    n = name(key).upper()
    if recap:
        return f"{n}: {what}"
    if key == "community":
        return f"{n} STREAMS THIS WEEK"
    return f"THIS WEEK WITH {n}"


def heading(key: str, recap: bool, label: str = "") -> str:
    """Plain-text heading for posts and share text: "This week in FlaVR", "Art Pals week in review",
    "FlaVR weekend in review" (``label`` "weekend")."""
    n = name(key)
    if recap:
        return f"{n} {'weekend' if label == 'weekend' else 'week'} in review"
    if key == "community":
        return f"{n} streams this week"
    return f"This week in {n}" if key == "flavr" else f"This week with {n}"


__all__ = ["DEFAULTS", "OTHER_DEFAULTS", "default_key", "init", "all_groups", "keys", "name", "colour", "colour_int", "find", "add", "update",
           "remove", "title", "heading", "parse_colour", "slug"]
