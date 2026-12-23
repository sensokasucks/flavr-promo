"""
FlaVR Promo settings, read once at start from environment variables.

In Docker these come from the stack's environment (Portainer: Stacks → flavr-promo → Environment
variables, or a .env file next to docker-compose.yml). Every name and its meaning is listed in
.env.example; keep the two in sync. Secrets (tokens, keys, the Core password) only ever live in
the environment, never in the database or the logs.

Who reads it: flavrpromo/__main__.py builds one Settings and hands it to every part.

Split from FlaVR Bot on 2026-11-20 (owner: "this docker stack handles the calendar, stream updates,
and reports"): the Stream Core link, Wake-on-LAN, server care and the after-stream recap stayed in
FlaVR Bot, so their settings (FLAVR_CORE_KEY, STREAM_PC_MAC, BIG_TIP, SCAM_TIMEOUT_MIN, RAID_JOINS,
RECAP_DELAY_MIN, OLLAMA_URL ...) are not read here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    try:
        return int(str(env.get(key, "")).strip() or default)
    except ValueError:
        return default


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = str(env.get(key, "")).strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _hours(raw: str, default: tuple[int, int]) -> tuple[int, int]:
    """"3-11" → (3, 11): quiet hours from 3 AM to 11 AM; "" or "off" → (0, 0) = no quiet hours."""
    raw = (raw or "").strip().lower()
    if not raw:
        return default
    if raw in ("off", "none", "0"):
        return (0, 0)
    try:
        a, b = raw.split("-", 1)
        return (int(a) % 24, int(b) % 24)
    except ValueError:
        return default


@dataclass
class Settings:
    # Which half of the bot this container is (flavrpromo/link.py): "all" = everything in one program,
    # "data" = the go-live watcher only (no Discord), "discord" = the bot and pages (no platform checks)
    role: str = "all"
    # Discord
    discord_token: str = ""
    owner_id: int = 0                   # the streamer's Discord user id: owner-only commands + DM pings
    guild_id: int = 0                   # optional: register slash commands on this server at once
    # This bot's little web server (calendar pages, OBS source, .ics feed, /health). Its own port, so
    # it can run on the same PC as FlaVR Bot (3870): both stacks use host networking.
    listen_host: str = "0.0.0.0"        # home network only: never forward this port on the router. 127.0.0.1 = this
                                        # PC only (phones / OBS on other machines then can't reach the pages)
    # The door check of the pages (flavrpromo/guard.py, helper scan 2026-12-17):
    page_hosts: str = ""                # PAGE_HOSTS: extra names the pages answer to, comma separated (IP addresses,
                                        # localhost, dotless home names and the WEB_ADDRESS host always work)
    settings_password: str = ""         # SETTINGS_PASSWORD: when set, /settings... and /hosts/... ask for it
    listen_port: int = 3871
    web_address: str = ""               # how phones / PCs at home reach this bot's pages ("" = found by itself)
    # Platform look-ups for the go-live watcher (official APIs only)
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    youtube_api_key: str = ""
    kick_client_id: str = ""
    kick_client_secret: str = ""
    # How often each platform is checked (seconds); kept polite on purpose
    twitch_every: int = 120
    youtube_every: int = 600
    kick_every: int = 180
    # Kick VODs (Sen 2026-12-15, flavrpromo/platforms/kick.py): KICK_VODS reads each Kick channel's VOD
    # list, which is NOT part of Kick's official API (the one exception to "official APIs only"), so off
    # unless set. KICK_VODS_EVERY_H: hours between rounds (1-24; Watcher.run_kick_vods). KICK_VOD_MIN_MIN:
    # VODs shorter than this many minutes are left out (0-60).
    kick_vods: bool = False
    kick_vods_every_h: int = 3
    kick_vod_min_min: int = 5
    # END_GRACE_MIN: minutes offline on every platform before a stream counts as ended (flavrpromo/watcher.py
    # Watcher.end_grace; 1-15, default 5). A comeback within 15 min of the end is still the same stream.
    end_grace_min: int = 5
    # The owner's DMs (flavrpromo/pings.py: friends going live, calendar changes, share text)
    timezone: str = "America/New_York"
    quiet_hours: tuple[int, int] = (3, 11)
    # Weekly calendar (flavrpromo/calendar_post.py): Sunday preview hour (TZ, 0-23); the Friday / Monday
    # reviews' times are set in Discord (/setup review-times)
    calendar_preview_hour: int = 10
    chromium_path: str = ""             # blank = Playwright's own Chromium (the Docker image has it)
    # Community calendar (flavrpromo/promo.py): streams people add from their self-promo posts
    promo_weekly_limit: int = 7         # posts one person can add in 7 days (mods have no limit)
    promo_wait_hours: int = 6           # a channel link added while offline (no time given) waits this long to go live
    # KoboldCpp (flavrpromo/kobold.py): more host lines on the review picker page; "" = templates only
    kobold_url: str = ""                # e.g. http://192.168.1.50:5001 (KoboldCpp on its own PC)
    kobold_key: str = ""                # only when KoboldCpp was started with --password
    # Storage
    data_dir: str = "/data"
    # Backups (flavrpromo/backup.py): a dated pack-up of DATA_DIR every night, checked after it is made
    backup_dir: str = "/backup"         # where the files go: a volume, or a folder on another PC (docs/BACKUP.md)
    backup_passphrase: str = ""         # locks the files and lets them hold these settings; "" = plain, no settings inside
    backup_hour: int = 4                # hour of the night (TZ, 0-23) the backup runs
    backup_keep: int = 14               # how many backups stay in BACKUP_DIR (older ones are removed)
    # The test stack (docs/TEST_STACK.md): a second copy of the whole stack, with its own Discord
    # application, for trying a branch on real data without touching the live bot.
    link_key: str = ""                  # LINK_KEY: shared by the live and the test stack; lets the test one ask the
                                        # live one for a copy of its data. "" = the live stack hands nothing out
    test_mode: bool = False             # TEST_MODE: this is the test stack (posts only in its own server, checks off)
    test_channel: int = 0               # TEST_CHANNEL: the channel in the test server every post lands in
    test_checks: bool = False           # TEST_CHECKS: let the test stack run its own platform checks too
    live_url: str = ""                  # LIVE_URL: the live stack's pages, e.g. http://127.0.0.1:3871
    # The website link (flavrpromo/sitelink.py, docs/SITE_LINK.md): the Discord half sends the website
    # (vtuberhq-site) the servers, groups, talents and promos, and picks up the changes made there.
    # Off unless SITE_URL and SITE_SYNC_KEY are both set. The connection always starts here.
    site_url: str = ""                  # SITE_URL: e.g. https://test.vtuberhq.com (no slash at the end)
    site_sync_key: str = ""             # SITE_SYNC_KEY: the same 32+ characters as on the website's stack. Secret
    site_access_id: str = ""            # SITE_ACCESS_ID / SITE_ACCESS_SECRET: the Cloudflare Access service token,
    site_access_secret: str = ""        # only for the TEST website (it sits behind Cloudflare Access). Secret
    site_every: int = 60                # SITE_EVERY_SEC: seconds between looks for website changes (min 30)
    # One-time move of FlaVR Bot's calendar data (flavrpromo/import_old.py): the folder holding FlaVR
    # Bot's flavr_bot.db, mounted read-only. Used only while this bot has no database of its own yet.
    import_dir: str = "/import"
    extra: Dict[str, str] = field(default_factory=dict)

    @property
    def watcher_ready(self) -> Dict[str, bool]:
        """Which platforms the go-live watcher can ask (their keys are set)."""
        return {"twitch": bool(self.twitch_client_id and self.twitch_client_secret),
                "youtube": True,      # RSS needs no key; the API key only makes live checks exact
                "kick": bool(self.kick_client_id and self.kick_client_secret)}


def load(env: Optional[Mapping[str, str]] = None) -> Settings:
    """Settings from ``env`` (default: os.environ)."""
    env = os.environ if env is None else env
    g = lambda k, d="": str(env.get(k, d) or d).strip()  # noqa: E731
    role = g("PROMO_ROLE", "all").lower()
    return Settings(
        role=role if role in ("all", "data", "discord") else "all",
        discord_token=g("DISCORD_TOKEN"),
        owner_id=_int(env, "OWNER_ID", 0),
        guild_id=_int(env, "GUILD_ID", 0),
        listen_host=g("LISTEN_HOST", "0.0.0.0"),
        listen_port=_int(env, "LISTEN_PORT", 3871),
        page_hosts=g("PAGE_HOSTS"),
        settings_password=str(env.get("SETTINGS_PASSWORD", "") or ""),     # not stripped, like BACKUP_PASSPHRASE
        web_address=g("WEB_ADDRESS").rstrip("/"),
        twitch_client_id=g("TWITCH_CLIENT_ID"),
        twitch_client_secret=g("TWITCH_CLIENT_SECRET"),
        youtube_api_key=g("YOUTUBE_API_KEY"),
        kick_client_id=g("KICK_CLIENT_ID"),
        kick_client_secret=g("KICK_CLIENT_SECRET"),
        twitch_every=max(60, _int(env, "TWITCH_EVERY_SEC", 120)),
        youtube_every=max(300, _int(env, "YOUTUBE_EVERY_SEC", 600)),
        kick_every=max(120, _int(env, "KICK_EVERY_SEC", 180)),
        kick_vods=_bool(env, "KICK_VODS", False),
        kick_vods_every_h=min(24, max(1, _int(env, "KICK_VODS_EVERY_H", 3))),
        kick_vod_min_min=min(60, max(0, _int(env, "KICK_VOD_MIN_MIN", 5))),
        end_grace_min=min(15, max(1, _int(env, "END_GRACE_MIN", 5))),
        timezone=g("TZ", "America/New_York"),
        quiet_hours=_hours(g("QUIET_HOURS"), (3, 11)),
        calendar_preview_hour=_int(env, "CALENDAR_PREVIEW_HOUR", 10) % 24,
        chromium_path=g("CHROMIUM_PATH"),
        promo_weekly_limit=max(1, _int(env, "PROMO_WEEKLY_LIMIT", 7)),
        promo_wait_hours=max(1, min(48, _int(env, "PROMO_WAIT_HOURS", 6))),
        kobold_url=g("KOBOLD_URL").rstrip("/"),
        kobold_key=g("KOBOLD_KEY"),
        data_dir=g("DATA_DIR", "/data"),
        backup_dir=g("BACKUP_DIR", "/backup"),
        backup_passphrase=str(env.get("BACKUP_PASSPHRASE", "") or ""),     # not stripped: spaces can be part of it
        backup_hour=_int(env, "BACKUP_HOUR", 4) % 24,
        backup_keep=max(1, _int(env, "BACKUP_KEEP", 14)),
        link_key=g("LINK_KEY"),
        test_mode=_bool(env, "TEST_MODE", False),
        test_channel=_int(env, "TEST_CHANNEL", 0),
        test_checks=_bool(env, "TEST_CHECKS", False),
        live_url=g("LIVE_URL").rstrip("/"),
        site_url=g("SITE_URL").rstrip("/"),
        site_sync_key=g("SITE_SYNC_KEY"),
        site_access_id=g("SITE_ACCESS_ID"),
        site_access_secret=g("SITE_ACCESS_SECRET"),
        site_every=max(30, _int(env, "SITE_EVERY_SEC", 60)),
        import_dir=g("IMPORT_DIR", "/import"),
    )


# Every setting the stack takes, in .env.example's order. flavrpromo/backup.py writes the ones that are
# set into a LOCKED backup (settings.env), so a new machine's stack can be filled in from it. Keep in
# step with ``load`` above, .env.example and docker-compose.yml. BACKUP_FOLDER and IMPORT_DIR are
# docker-compose.yml's own (which host folders get mounted); the container never sees them, so they
# can't be listed here: docs/BACKUP.md tells the owner to note them. PROMO_ROLE is set per container
# by docker-compose.yml itself, not by the owner, so it isn't a stack setting either.
ENV_NAMES = (
    "DISCORD_TOKEN", "OWNER_ID", "GUILD_ID", "LISTEN_HOST", "LISTEN_PORT", "WEB_ADDRESS",
    "PAGE_HOSTS", "SETTINGS_PASSWORD",
    "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YOUTUBE_API_KEY", "KICK_CLIENT_ID", "KICK_CLIENT_SECRET",
    "TWITCH_EVERY_SEC", "YOUTUBE_EVERY_SEC", "KICK_EVERY_SEC",
    "KICK_VODS", "KICK_VODS_EVERY_H", "KICK_VOD_MIN_MIN", "END_GRACE_MIN", "TZ", "QUIET_HOURS",
    "KOBOLD_URL", "KOBOLD_KEY", "CALENDAR_PREVIEW_HOUR", "CHROMIUM_PATH",
    "PROMO_WEEKLY_LIMIT", "PROMO_WAIT_HOURS",
    "BACKUP_PASSPHRASE", "BACKUP_HOUR", "BACKUP_KEEP",
    "LINK_KEY", "TEST_MODE", "TEST_CHANNEL", "TEST_CHECKS", "LIVE_URL",
    "SITE_URL", "SITE_SYNC_KEY", "SITE_ACCESS_ID", "SITE_ACCESS_SECRET", "SITE_EVERY_SEC",
)


def problems(s: Settings) -> list[str]:
    """Plain-words setup problems; the bot refuses to start while the first one is there."""
    out = []
    if s.role == "data":
        return out                  # the Data container never talks to Discord
    if not s.discord_token:
        out.append("DISCORD_TOKEN is empty: paste the bot token from the Discord developer portal.")
    if s.test_mode and not s.guild_id:
        out.append("TEST_MODE is on but GUILD_ID is empty: put your test server's id in GUILD_ID, so the test "
                   "bot knows the one server it may post in.")
    if not s.owner_id:
        out.append("OWNER_ID is empty: your own Discord user id (Discord → Settings → Advanced → "
                   "Developer Mode, then right-click your name → Copy User ID).")
    return out
