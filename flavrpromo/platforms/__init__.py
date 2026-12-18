"""
Platform look-ups for the go-live watcher (flavrpromo/watcher.py). Official, documented APIs only,
asked politely (batched, a few minutes apart), so no platform sees this as a scraper:

  twitch.py   Helix: app sign-in (client credentials), users, streams (100 per call), schedule, videos
  youtube.py  each channel's public RSS feed + one Data API videos.list call (free key, 1 unit per 50 videos)
  kick.py     Kick's public API: app sign-in, channels (up to 50 slugs per call); with KICK_VODS also
              the (unofficial) VOD list of each channel, Sen 2026-12-15

Every checker has the same shape:
  await checker.resolve(handles) -> {handle: {"platform_id", "display", "avatar"} or None}
  await checker.live(accounts)   -> {platform_id: Live}   (only the ones live right now)

``Live`` is a plain dict: title, url, thumb, game, viewers, started_at (unix s).
"""

import re
from typing import Any, Dict

Live = Dict[str, Any]

# What a typed channel name may look like (helper scan 2026-12-17: one handle with a space or a slash made
# Twitch answer 400 for the whole batch, round after round). Twitch / Kick: letters, digits, _ (Kick also - .);
# YouTube: an @handle (letters, digits, _ - . and a middle dot) or a UC... channel id. Loose on purpose:
# it only keeps out what can't be a name at all. Checked by ``handle_ok``.
HANDLE_RE = {
    "twitch": re.compile(r"^[A-Za-z0-9_]{1,40}$"),
    "kick": re.compile(r"^[A-Za-z0-9_.-]{1,40}$"),
    "youtube": re.compile(r"^@?[\w.·-]{1,100}$"),
}


def handle_ok(platform: str, handle: str) -> bool:
    """True when ``handle`` can be a channel name on ``platform``. Called before a channel is saved: bot.py
    /friend add, sitelink.EditApplier._talent_add and _talent_channels. An unknown platform → True (its own
    check decides)."""
    rule = HANDLE_RE.get(platform)
    return rule is None or bool(rule.match(handle or ""))
UA = "FlaVR-Promo/1.0 (+https://github.com/sensokasucks/flavr-promo)"
