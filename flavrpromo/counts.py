"""
Channel numbers for the website (Sen 2026-12-16, vtuberhq-site features "goals" + "numbers"): Twitch followers,
YouTube subscribers and how much each talent streamed, so a goal ("10,000 followers", "100 hours this month") can
fill itself in and the talent / group / link pages can show a numbers card.

``refresh`` (the DATA half: flavrpromo/watcher.py ``run_schedules``, every SCHEDULE_EVERY = 6 h) asks:
  * Twitch's documented Get Channel Followers (platforms/twitch.py ``follower_total``): one call per Twitch account;
  * YouTube's channels.list part=statistics (platforms/youtube.py ``subscriber_counts``): 1 quota unit per 50
    channels. YouTube rounds the number and leaves it out when a channel hides it.
and keeps the answers in kv COUNTS_KEY ({person id: {...}}; "site_" keys are shared by every server,
store.SHARED_KEYS). A person with two channels on one platform gets the sum. A channel whose call fails keeps the
number it had. Kick has no follower count in its official API, so Kick is not asked. People on a break or graduated
(talent_status.paused_ids) are not asked.

``for_site`` (the DISCORD half: sitelink.build_snapshot) adds the stream totals (store.stream_totals: minutes and
streams this week / month / year / ever, in the bot's TZ, weeks starting Sunday like the calendar) and gives the
push's talent "counts". Nothing is posted in Discord.

Keep the field names in step with vtuberhq-site numbers.py ``clean`` and docs/SYNC.md "Channel numbers".
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

log = logging.getLogger("flavrpromo.counts")

COUNTS_KEY = "site_counts"    # kv: {"at": unix s of the last refresh, "people": {person id: {...}}}
PERIODS = ("week", "month", "year", "all")    # vtuberhq-site numbers.PERIODS


async def refresh(store, twitch=None, youtube=None, now: Optional[float] = None, skip: Optional[set] = None) -> int:
    """Ask Twitch and YouTube for every followed channel's follower / subscriber count and keep them (kv COUNTS_KEY).
    ``skip``: person ids not to ask about (on a break / graduated). Returns how many people have a number now.
    Called by watcher.Watcher.run_schedules (data half) after refresh_schedules."""
    now = time.time() if now is None else now
    skip = skip or set()
    old = (store.get(COUNTS_KEY) or {}).get("people") or {}
    sums: Dict[str, Dict[str, Optional[int]]] = {}

    def add(pid: str, field: str, n: Optional[int]) -> None:
        # one person's channels on one platform add up; None (hidden / failed) never wipes a number already found
        one = sums.setdefault(pid, {})
        if n is None:
            one.setdefault(field, None)
        else:
            one[field] = (one.get(field) or 0) + n

    if twitch is not None and getattr(twitch, "ready", True) and hasattr(twitch, "follower_total"):
        for a in [a for a in store.accounts("twitch") if a.get("platform_id") and a["person_id"] not in skip]:
            pid = str(a["person_id"])
            try:
                add(pid, "twitch_followers", await twitch.follower_total(a["platform_id"]))
            except Exception as err:          # one channel's trouble must not stop the others
                log.info("Twitch followers for %s failed: %s", a.get("handle"), err)
                add(pid, "twitch_followers", (old.get(pid) or {}).get("twitch_followers"))
    if youtube is not None and getattr(youtube, "ready", True) and hasattr(youtube, "subscriber_counts"):
        accs = [a for a in store.accounts("youtube") if str(a.get("platform_id") or "").startswith("UC")
                and a["person_id"] not in skip]
        try:
            got = await youtube.subscriber_counts([a["platform_id"] for a in accs])
        except Exception as err:              # quota or key trouble: keep what we had
            log.info("YouTube subscriber counts failed: %s", err)
            got = None
        for a in accs:
            pid = str(a["person_id"])
            if got is None or a["platform_id"] not in got:
                add(pid, "youtube_subs", (old.get(pid) or {}).get("youtube_subs"))
            else:
                add(pid, "youtube_subs", got[a["platform_id"]])
    people = {pid: dict(v, checked=int(now)) for pid, v in sums.items()
              if any(x is not None for x in v.values())}
    store.put(COUNTS_KEY, {"at": int(now), "people": people})
    return len(people)


def period_starts(now: float, tz_name: str) -> Dict[str, float]:
    """Where this week (Sunday, like the weekly calendar), month and year began in the bot's TZ (unix s); "all" = 0."""
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")
    d = datetime.fromtimestamp(now, tz).date()
    sunday = d - timedelta(days=(d.weekday() + 1) % 7)

    def at(day) -> float:
        return datetime(day.year, day.month, day.day, tzinfo=tz).timestamp()
    return {"week": at(sunday), "month": at(d.replace(day=1)), "year": at(d.replace(month=1, day=1)), "all": 0.0}


def for_site(store, now: Optional[float] = None, tz_name: str = "") -> Dict[int, Dict[str, Any]]:
    """{person id: their "counts"} for the push (sitelink.build_snapshot):
    {"checked": unix s of the platform look-up (0 = never), "twitch_followers": int or None, "youtube_subs": int or
    None, "minutes": {period: n}, "streams": {period: n}} with periods PERIODS. Only people with something to show."""
    now = time.time() if now is None else now
    people = (store.get(COUNTS_KEY) or {}).get("people") or {}
    out: Dict[int, Dict[str, Any]] = {}
    for pid, v in people.items():
        if str(pid).isdigit() and isinstance(v, dict):
            out[int(pid)] = {"checked": int(v.get("checked") or 0),
                             "twitch_followers": v.get("twitch_followers"), "youtube_subs": v.get("youtube_subs")}
    totals = store.stream_totals(period_starts(now, tz_name), now)
    for pid, t in totals.items():
        one = out.setdefault(int(pid), {"checked": 0, "twitch_followers": None, "youtube_subs": None})
        one["minutes"] = {k: int(t["minutes"].get(k, 0)) for k in PERIODS}
        one["streams"] = {k: int(t["streams"].get(k, 0)) for k in PERIODS}
    for one in out.values():
        one.setdefault("minutes", {k: 0 for k in PERIODS})
        one.setdefault("streams", {k: 0 for k in PERIODS})
    return out
