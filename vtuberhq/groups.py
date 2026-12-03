"""
Which streamer group a visitor asked for.

On the live site the group comes from the address: flavr.vtuberhq.com -> "flavr" (plan doc "FlaVR
Promo on 5 Discord servers": one subdomain per group, short key = subdomain). The test site has only
one address (test.vtuberhq.com), so there ``?group=flavr`` picks it instead.

Round 1 is a landing page only and the Nanode has no group list yet (the home bot will push it later),
so every page is the same landing page whatever group is asked for. This file exists now so the host
-> group rule lives in ONE place when group pages arrive.

Who calls it: vtuberhq/app.py (the landing page handler). Keep RESERVED in step with any subdomain
that is not a group (www, test, ...).
"""

from __future__ import annotations

import re
from typing import Optional

from aiohttp import web

from .config import Settings

# subdomains that are never a group's key
RESERVED = frozenset({"www", "test", "api", "admin", "static", "mail"})
# a group key: what the bot allows for a group's short code (lower case letters, digits, dashes)
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")


def group_key(host: str, base_host: str) -> Optional[str]:
    """'flavr.vtuberhq.com' with base 'vtuberhq.com' -> 'flavr'. The bare base host, a reserved name,
    a deeper name (a.b.vtuberhq.com) or another domain -> None."""
    name = host.split(":", 1)[0].strip().lower().rstrip(".")
    base = base_host.strip().lower()
    if not base or not name.endswith("." + base):
        return None
    sub = name[: -len(base) - 1]
    if "." in sub or sub in RESERVED or not KEY_RE.match(sub):
        return None
    return sub


def group_for_request(request: web.Request, settings: Settings) -> Optional[str]:
    """The group key this request is for, or None for the main site.

    Test mode: ``?group=<key>`` wins (test.vtuberhq.com has no group subdomains).
    Otherwise: the subdomain of SITE_BASE_URL's host name.
    Not checked against a list of real groups yet (there is none on the Nanode in round 1)."""
    if settings.test_mode:
        asked = request.query.get("group", "").strip().lower()
        if KEY_RE.match(asked) and asked not in RESERVED:
            return asked
    base_host = settings.base_url.split("://", 1)[-1].split("/", 1)[0]
    return group_key(request.host, base_host)
