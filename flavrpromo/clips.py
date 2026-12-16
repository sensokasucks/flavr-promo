"""
Top clips of the week for the website (Sen 2026-12-16, vtuberhq-site feature "clips", "VTuberHQ next upgrades plan"
part I: "The bot asks Twitch for each talent's most-watched clips of the week; the page shows the thumbnails, each
linking to Twitch (nothing plays on our site)").

``refresh`` (the DATA half: flavrpromo/watcher.py ``refresh_schedules``, every SCHEDULE_EVERY = 6 h) asks Twitch's
documented Get Clips call (platforms/twitch.py ``top_clips``: one call per Twitch account) for the clips made in the
last DAYS days and keeps each person's MAX_CLIPS most viewed in kv CLIPS_KEY ({person id: [clip]}; "site_" keys are
shared by every server, store.SHARED_KEYS). ``for_site`` (the DISCORD half: sitelink.build_snapshot) reads them back
for the push as talent "clips"; the thumbnails go through sitelink's automatic pictures (kind "thumb"), so the
website shows its own copy. Nothing is posted in Discord.

Keep MAX_CLIPS / DAYS / the field names in step with vtuberhq-site clips.py and docs/SYNC.md "Top clips of the week".
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

log = logging.getLogger("flavrpromo.clips")

CLIPS_KEY = "site_clips"    # kv: {"at": unix s of the last refresh, "people": {person id: [clip]}}
MAX_CLIPS = 6               # clips per person in the push (vtuberhq-site clips.MAX_CLIPS)
DAYS = 7                    # "of the week": clips made in the last 7 days (vtuberhq-site clips.DAYS)
ASK = 20                    # clips asked of Twitch per account (most viewed first), then cut to MAX_CLIPS
TITLE_LEN, BY_LEN = 140, 40


async def refresh(store, twitch, now: Optional[float] = None) -> int:
    """Ask Twitch for every followed Twitch account's top clips of the last DAYS days and keep them (kv CLIPS_KEY).
    A person with two Twitch channels gets the best of both. An account whose call fails keeps what it had.
    Returns how many people have clips now. Called by watcher.Watcher.refresh_schedules (data half)."""
    if twitch is None or not getattr(twitch, "ready", True) or not hasattr(twitch, "top_clips"):
        return 0
    now = time.time() if now is None else now
    old = (store.get(CLIPS_KEY) or {}).get("people") or {}
    found: Dict[str, List[Dict[str, Any]]] = {}
    failed = set()
    for a in [a for a in store.accounts("twitch") if a.get("platform_id")]:
        pid = str(a["person_id"])
        try:
            got = await twitch.top_clips(a["platform_id"], now - DAYS * 86400, now, ASK)
        except Exception as err:            # one channel's trouble must not stop the others
            log.info("Twitch clips for %s failed: %s", a.get("handle"), err)
            failed.add(pid)
            continue
        found.setdefault(pid, []).extend(
            {"url": c["url"], "title": (c.get("title") or "")[:TITLE_LEN], "views": int(c.get("views") or 0),
             "at": int(c["at"]), "length": int(float(c.get("length") or 0)), "thumb": c.get("thumb") or "",
             "by": (c.get("by") or "")[:BY_LEN]} for c in got)
    people = {}
    for pid in set(found) | failed:
        # a channel that answered counts; a person whose only answers failed keeps the clips they had
        clips = found.get(pid) or (old.get(pid, []) if pid in failed else [])
        best = sorted({c["url"]: c for c in clips}.values(), key=lambda c: -c["views"])[:MAX_CLIPS]
        if best:
            people[pid] = best
    store.put(CLIPS_KEY, {"at": int(now), "people": people})
    return len(people)


def for_site(store, now: Optional[float] = None) -> Dict[int, List[Dict[str, Any]]]:
    """{person id: their clips} for the push (sitelink.build_snapshot), only clips made in the last DAYS days (the
    kept list may be up to 6 h old). The "thumb" here is Twitch's picture address; build_snapshot turns it into
    an automatic picture name."""
    now = time.time() if now is None else now
    people = (store.get(CLIPS_KEY) or {}).get("people") or {}
    out = {}
    for pid, clips in people.items():
        keep = [c for c in clips if isinstance(c, dict) and int(c.get("at") or 0) >= now - DAYS * 86400]
        if keep and str(pid).isdigit():
            out[int(pid)] = keep
    return out
