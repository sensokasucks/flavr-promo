"""
The bot's own database: one SQLite file in DATA_DIR (/data in Docker, a named volume so it
survives redeploys). Small on purpose; nothing here is a secret.

Tables
  kv        key → JSON value. The DM switches ("pings"), the live-post channel per group
            ("live_channel.<group>"), calendar posts and channels, held pings, review times.
  people    who the go-live watcher follows: one row per person, with a group (flavr / friends)
            and the owner flag (the streamer themself, for /schedule).
  accounts  a person's channels: platform (twitch / youtube / kick), handle as typed, the
            platform's own id once looked up, and which one is their main platform.
  sessions  each live stream the watcher saw: when, which platforms (and each one's link), title,
            the Discord post it made (so it can edit it when the stream ends) and the VOD link
            and picture once the stream is over (the calendar's "past" tiles).
  scheduled upcoming streams the platforms told us about (Twitch schedule, YouTube waiting
            rooms), one row per platform item. first_seen is when the bot first saw it, which the
            recap's LATE NOTICE tag needs. Past rows are kept for that; future rows are replaced
            on each refresh (flavrpromo/watcher.py refresh_schedules / YouTube checks).
  manual_schedule  regular weekly times set by hand with /friend schedule (Kick has no schedule
            API; anyone else who doesn't use their platform's schedule).
  signoffs  each person's sign-off lines ("otsu-nuggies", optional emoji), several each; one is
            picked for their "was live" card (flavrpromo/signoff.py, /friend signoff, /me signoff).
  segments  the games of one stream in order (flavrpromo/games.py): a stream that switches from
            Valheim to Schedule I has two rows. tag is the history tag worked out when that game
            started (NEW GAME / PART 8 / STAPLE / BACK AGAIN); ended_at stays empty while it's on.
  promo     the community calendar (flavrpromo/promo.py): streams members added from their self-promo
            posts. One row per stream: platform, what the link points at (item_key: a YouTube video
            id, a Twitch VOD id, or "<channel>@<time>" for a Twitch / Kick channel link), its state
            (waiting / scheduled / live / past), times, title, picture, who posted it and which
            Discord message it came from (so deleting the post drops it).
  uploads   videos that aren't streams (YouTube videos, Shorts, premieres; Twitch uploads and
            highlights), one row per video, for the week / weekend reviews' "Also this week" list.
            kind: "video" / "short" / "premiere" / "highlight". Filled by flavrpromo/watcher.py
            (``record_uploads``) from what the platform checks already fetch. Since 2026-12-10 also the
            website's "Uploads" row on talent pages (flavrpromo/sitelink.py ``_videos``).
  series    (Sen 2026-12-10, the website's "Series": a named set of videos shown as one card with its
            episodes in order) the series a talent made on the website's My series page, one row each.
            key = the website's id ("s-" + 10 hex, made there), kind "playlist" (a YouTube playlist of
            their own channel: playlist = its id, episodes filled by the watcher, flavrpromo/series.py)
            or "manual" (episodes = the links they put in order, [{url, title}]; the watcher fills in
            YouTube titles / times). state "waiting" (not fetched yet) / "ok" / "error" (note says why,
            shown only on My series). Automatic playthroughs (one game's VODs) are NOT rows: they are
            worked out at every push (flavrpromo/series.py ``playthroughs``); the ones a talent hid are
            kept in kv series.HIDDEN_KEY. Master-list facts (shared by every server), like merch.
  collabs   possible and confirmed collab streams (flavrpromo/collabs.py, owner 2026-11-22): one row per
            stream of one person (person_id + start time ``at``; a scheduled item and the live stream
            that replaced it share the row because collabs.py matches within MATCH_WINDOW). partners is
            JSON [{kind, key, name}] (kind "person" / "group" / "handle"); state "suggested" (found in
            the title, waiting for the owner), "confirmed" (highlighted on the calendars) or "dismissed"
            (not a collab: never suggested again for that stream). source "auto" = found in the title,
            "manual" = marked by hand. dm_sent = the owner got the Confirm / Not a collab DM.
            link = the hand-made collab it belongs to (collab_links.id, 0 = none); found = the partners
            its own title named (kept apart so taking a stream out of a link gives them back).
  collab_links  hand-made collabs (owner 2026-12-01: "link multiple streams as part of a collab", "mark
            people outside of who the bot follows"): one row per collab, tags = JSON [{name, url}] of
            people tagged by hand (anyone, followed or not; url optional). Its streams are the collabs
            rows with that link; each keeps its OWN start time, because the streams of one collab can
            start and end at different times (owner 2026-12-01). collabs.py ``refresh_link`` writes
            every member's partners from the other members + the tags.

  merch     each person's merch drops and sponsor deals (flavrpromo/merch.py, owner 2026-12-02): kind "merch" /
            "sponsor", name, line, link, code, picture (an https link), starts / ends (YYYY-MM-DD, "" = none),
            days (a sponsor's sponsored stream dates, comma list), label (a sponsor's ad label, never blank),
            hosts_ok (Clark and Colette may mention the sponsor), who added it and when. Master-list facts:
            shared by every server that follows the person, like signoffs.

  servers   the Discord servers this bot serves (the master list plan, 2026-12-03): one row per server,
            id = the Discord server id. The HOME server is the one in GUILD_ID (0 while GUILD_ID is
            empty); everything that existed before this table belongs to it.
  follows   which server follows which person, in which group, and whether that server hides them
            from its calendar. people / accounts / sessions / scheduled / uploads are the MASTER LIST:
            one row per streamer however many servers follow them, so the watcher checks each channel
            once. follows is what makes a streamer show up in one server and not in another.
            One group per person per server for now (the unique index follows_one).

  live_posts  the go-live card of one stream in a server OTHER than home: where it was posted and which
            host presented it (the same five things sessions keeps for the home server: POST_FIELDS).
            Read and written through the ordinary session calls while that server is current.

WHICH SERVER A CALL MEANS (many servers in Discord, 2026-12-03): a call that isn't given ``server`` means
the CURRENT server, which is home unless the code is running inside ``with store.as_server(id):``
(flavrpromo/bot.py sets it for a slash command used in another server, for each server's go-live card,
and for each server's calendar loop). While another server is current:
  * people / sessions / schedule calls return what THAT server follows, with its groups;
  * kv keys are that server's own (stored as "srv.<id>.<key>"), except SHARED_KEYS, which are facts
    about streamers or settings of the whole bot (game look-ups, host cards, the watcher's snapshot);
  * a stream's post ids and host come from live_posts.
The Data side (the watcher) never sets a current server: it works on the master list (``everyone``).

  outbox    things the DATA container wants the DISCORD container to do (flavrpromo/link.py, the stack
            split in two, 2026-12-03): one row per event, kind "start" / "change" / "end" / "scheduled",
            payload = JSON. The Discord side handles them oldest first and deletes each when done.
            Empty and unused when the bot runs as one container (PROMO_ROLE all).
  jobs      the other direction: work the Discord container asks the Data container to do and waits
            for (kind "backfill": fill a week in from the platforms). state "new" → "running" →
            "done" / "failed", result = JSON. Old rows are cleared by ``job_clean``.

Two containers, one database: with PROMO_ROLE data / discord both open this file. It is in WAL mode
with a 5 s busy wait, which is SQLite's own way for two programs on one PC to share a file. Each
method here commits before it returns, so neither side holds the file for long.

The master list and the old columns: people.grp and people.hidden are where the group and the hidden
flag lived before follows. They are still written for the HOME server (never read), so the database
keeps working if the stack is rolled back to an older version. Read ``grp`` / ``hidden`` only from the
rows this class returns; it fills them in from follows for the server asked about.

Before follows is first filled, the whole database is copied to DATA_DIR/backups/
before-master-list-<date>.db (``Store.__init__``).

Stream Core's chat copy, chat moments and alerts (for /said and the after-stream recap) stayed in
FlaVR Bot's own database when the bots were split (2026-11-20); flavrpromo/import_old.py leaves them
out of the first copy.

people.hidden (set with /friend hide) keeps someone off the calendar and recap; the go-live
watcher still follows them. people.talent_channel / discord_user / live_group / live_own are the
talent channel settings (flavrpromo/talent.py; see ADDED_COLUMNS).

Most reading methods take ``server`` (a Discord server id): None = the home server, which is every
caller today; the many-servers Discord work passes the server a command came from.

All calls are synchronous and quick; async code runs them with ``asyncio.to_thread`` where it
matters (the watcher), or directly for single-row reads (commands).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

# The current server (see "WHICH SERVER A CALL MEANS" above): a Discord server id, 0 = home. A context
# variable, so each slash command and each background task has its own and they can't mix.
CURRENT_SERVER: contextvars.ContextVar[int] = contextvars.ContextVar("flavrpromo_server", default=0)
# kv keys (or their beginnings) that are ONE value for the whole bot, whichever server is current.
# Everything else is per server. A new key that describes a streamer or the bot itself goes here.
SHARED_KEYS = ("home_server", "allowed_servers", "pending_servers", "watcher_state", "data_heartbeat",
               "backup_", "youtube_deep_check", "title_games.", "game_words.", "signoff_last.", "host_cards",
               "host_templates", "host_said", "kobold", "tall_", "article_draft", "collab_detect", "promo.",
               "test_", "site_",
               "end_wait")          # each talent's own stream-end wait (flavrpromo/watcher.py END_WAIT_KEY)
# what a stream's row holds about its Discord post; per server (sessions for home, live_posts for others).
# The same list as flavrpromo/link.py POST_FIELDS.
POST_FIELDS = ("post_channel", "post_message", "extra_posts", "host", "host_game")
_POST_BLANK = {"post_channel": "", "post_message": "", "extra_posts": "[]", "host": "", "host_game": ""}

PLATFORMS = ("youtube", "twitch", "kick")      # also the main-platform fallback order
ACTIVITY_DAYS = 21                         # store.note_activity keeps feed sightings this long (reviews look back 7)
GROUPS = ("flavr", "friends")             # FlaVR + Friends (Community, flavrpromo/promo.py, is the third built-in); more come from flavrpromo/groups.py (/group add)

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS people (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  grp TEXT NOT NULL DEFAULT 'flavr',
  is_owner INTEGER NOT NULL DEFAULT 0,
  main_platform TEXT NOT NULL DEFAULT '',
  added_by TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS people_name ON people(lower(name));
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  handle TEXT NOT NULL,
  platform_id TEXT NOT NULL DEFAULT '',
  display TEXT NOT NULL DEFAULT '',
  avatar TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS accounts_handle ON accounts(platform, lower(handle));
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  started_at REAL NOT NULL,
  ended_at REAL,
  last_seen REAL NOT NULL,
  platforms TEXT NOT NULL DEFAULT '[]',
  title TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  thumb TEXT NOT NULL DEFAULT '',
  game TEXT NOT NULL DEFAULT '',
  viewers INTEGER NOT NULL DEFAULT 0,
  restarts INTEGER NOT NULL DEFAULT 0,
  post_channel TEXT NOT NULL DEFAULT '',
  post_message TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS sessions_person ON sessions(person_id, started_at);
CREATE TABLE IF NOT EXISTS scheduled (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  item_key TEXT NOT NULL,
  at REAL NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  game TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  thumb TEXT NOT NULL DEFAULT '',
  first_seen REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS scheduled_key ON scheduled(platform, item_key);
CREATE INDEX IF NOT EXISTS scheduled_at ON scheduled(at);
CREATE TABLE IF NOT EXISTS promo (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  platform TEXT NOT NULL,
  item_key TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT '',
  platform_id TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL,
  at REAL NOT NULL,
  end_at REAL,
  until REAL,
  last_seen REAL,
  title TEXT NOT NULL DEFAULT '',
  game TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  thumb TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  avatar TEXT NOT NULL DEFAULT '',
  author_id TEXT NOT NULL DEFAULT '',
  added_by TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL,
  post_channel TEXT NOT NULL DEFAULT '',
  post_message TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS promo_key ON promo(platform, item_key);
CREATE INDEX IF NOT EXISTS promo_at ON promo(at);
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  platform TEXT NOT NULL,
  video_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  at REAL NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  thumb TEXT NOT NULL DEFAULT '',
  length REAL NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS uploads_key ON uploads(platform, video_id);
CREATE TABLE IF NOT EXISTS series (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  blurb TEXT NOT NULL DEFAULT '',
  playlist TEXT NOT NULL DEFAULT '',
  episodes TEXT NOT NULL DEFAULT '[]',
  state TEXT NOT NULL DEFAULT 'waiting',
  note TEXT NOT NULL DEFAULT '',
  fetched_at REAL NOT NULL DEFAULT 0,
  added_by TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS series_key ON series(key);
CREATE INDEX IF NOT EXISTS uploads_at ON uploads(at);
CREATE TABLE IF NOT EXISTS manual_schedule (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  weekday INTEGER NOT NULL,
  minute INTEGER NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  platform TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS signoffs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  line TEXT NOT NULL,
  emoji TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS signoffs_person ON signoffs(person_id);
CREATE TABLE IF NOT EXISTS merch (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  line TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '',
  code TEXT NOT NULL DEFAULT '',
  picture TEXT NOT NULL DEFAULT '',
  starts TEXT NOT NULL DEFAULT '',
  ends TEXT NOT NULL DEFAULT '',
  days TEXT NOT NULL DEFAULT '',
  label TEXT NOT NULL DEFAULT '',
  hosts_ok INTEGER NOT NULL DEFAULT 0,
  added_by TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS merch_person ON merch(person_id);
CREATE TABLE IF NOT EXISTS segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  game TEXT NOT NULL,
  tag TEXT NOT NULL DEFAULT '',
  started_at REAL NOT NULL,
  ended_at REAL
);
CREATE INDEX IF NOT EXISTS segments_session ON segments(session_id);
CREATE INDEX IF NOT EXISTS segments_person ON segments(person_id, started_at);
CREATE TABLE IF NOT EXISTS collabs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  at REAL NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  partners TEXT NOT NULL DEFAULT '[]',
  state TEXT NOT NULL DEFAULT 'suggested',
  source TEXT NOT NULL DEFAULT 'auto',
  found_at REAL NOT NULL,
  decided_at REAL,
  dm_sent INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS collabs_at ON collabs(at);
CREATE TABLE IF NOT EXISTS collab_links (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tags TEXT NOT NULL DEFAULT '[]',
  note TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);
"""

# The master list (2026-12-03): made after SCHEMA, and after the safety copy of an older database
# (Store.__init__). server ids are Discord server ids (whole numbers below 2^63, so INTEGER holds them).
MASTER_SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL DEFAULT '',
  owner_id TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS follows (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  server_id INTEGER NOT NULL,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  grp TEXT NOT NULL DEFAULT 'flavr',
  hidden INTEGER NOT NULL DEFAULT 0,
  added_by TEXT NOT NULL DEFAULT '',
  added_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS follows_one ON follows(server_id, person_id);
CREATE INDEX IF NOT EXISTS follows_person ON follows(person_id);
"""

# Many servers in Discord (2026-12-03). Made with MASTER_SCHEMA.
SERVERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS live_posts (
  server_id INTEGER NOT NULL,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  post_channel TEXT NOT NULL DEFAULT '',
  post_message TEXT NOT NULL DEFAULT '',
  extra_posts TEXT NOT NULL DEFAULT '[]',
  host TEXT NOT NULL DEFAULT '',
  host_game TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (server_id, session_id)
);
"""

# The two-container link (flavrpromo/link.py). Made with MASTER_SCHEMA.
LINK_SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  args TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'new',
  result TEXT NOT NULL DEFAULT 'null',
  error TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  done_at REAL
);
"""

# Columns added after round 1. A database made by round 1 gets them on start (Store.__init__);
# a new database gets them the same way, so SCHEMA above stays the round-1 shape.
#   sessions.links      JSON {platform: url} of every platform the stream was on
#   sessions.vod_url    the VOD (Twitch archive, the YouTube stream page) once it ended
#   sessions.vod_thumb  its picture (Twitch VOD thumbnail, YouTube hqdefault)
#   people.hidden       1 = left off the calendar and recap (/friend hide)
ADDED_COLUMNS = (
    ("sessions", "links", "TEXT NOT NULL DEFAULT '{}'"),
    ("sessions", "vod_url", "TEXT NOT NULL DEFAULT ''"),
    ("sessions", "vod_thumb", "TEXT NOT NULL DEFAULT ''"),
    # JSON {platform: VOD link} of EVERY platform a finished stream has a VOD on (Sen 2026-12-16: a stream on
    # Twitch, YouTube and Kick shows all three on the website's VOD card). vod_url stays the one main VOD.
    # Filled by Watcher.find_vods at the stream's end and by backfill / _add_missed / _kick_vod_in.
    ("sessions", "vod_links", "TEXT NOT NULL DEFAULT '{}'"),
    ("people", "hidden", "INTEGER NOT NULL DEFAULT 0"),
    # "" = the watcher saw it live; "vod" = filled in afterwards from the platform's past broadcasts
    # (Watcher.backfill), so it never had a schedule to compare with (no LATE NOTICE tag)
    ("sessions", "source", "TEXT NOT NULL DEFAULT ''"),
    # the person's X / Twitter handle (/friend x), used by the copy-ready X text (flavrpromo/share.py)
    ("people", "x_handle", "TEXT NOT NULL DEFAULT ''"),
    # talent channels (flavrpromo/talent.py, /talent and /me): the person's own Discord channel ("" = none),
    # their linked Discord account (user id as text, "" = none; lets them run /me for themself), and
    # where their go-live card goes: live_group 1 = the group's live channel too (/setup live-channel),
    # live_own 1 = their own channel too. Both default on; either can be switched off (Sen 2026-11-18).
    ("people", "talent_channel", "TEXT NOT NULL DEFAULT ''"),
    ("people", "discord_user", "TEXT NOT NULL DEFAULT ''"),
    ("people", "live_group", "INTEGER NOT NULL DEFAULT 1"),
    ("people", "live_own", "INTEGER NOT NULL DEFAULT 1"),
    # go-live cards beyond the first (post_channel / post_message): JSON [[channel, message], ...], so
    # the card in a talent's own channel is edited and ended with the group one (flavrpromo/bot.py)
    ("sessions", "extra_posts", "TEXT NOT NULL DEFAULT '[]'"),
    # the host who presents this stream's go-live card ("colette" / "clark", "" = none; flavrpromo/hosts.py)
    # and the game their line last spoke about, so a new line comes only when the game changes
    ("sessions", "host", "TEXT NOT NULL DEFAULT ''"),
    ("sessions", "host_game", "TEXT NOT NULL DEFAULT ''"),
    # hand-made collabs (collab_links, flavrpromo/collabs.py): which one a stream belongs to (0 = none), and
    # the partners its own title named, kept apart from the ones the link adds
    ("collabs", "link", "INTEGER NOT NULL DEFAULT 0"),
    ("collabs", "found", "TEXT NOT NULL DEFAULT '[]'"),
    # the website (flavrpromo/sitelink.py, 2026-12-03): a talent's one-line tagline and short bio for their
    # page there (edited on the website's dashboard), and merch.hidden = a server manager or the owner
    # took that promo down on the website (it stays in the list, but no calendar, card or page shows it)
    ("people", "tagline", "TEXT NOT NULL DEFAULT ''"),
    ("people", "bio", "TEXT NOT NULL DEFAULT ''"),
    ("merch", "hidden", "INTEGER NOT NULL DEFAULT 0"),
    # the website's talent pages (2026-12-03, sitelink.py): the talent's own links as JSON
    # [{"label", "url"}] (Ko-fi, Rumble, a shop ... any https site; edited on the website's My page),
    # and x_feed 1 = show their latest X posts on their page (the talent can switch it off there)
    ("people", "links", "TEXT NOT NULL DEFAULT '[]'"),
    ("people", "x_feed", "INTEGER NOT NULL DEFAULT 1"),
    # pictures uploaded on the website (2026-12-03, sitelink.py): the names the website gave them
    # ("<32 hex>.webp"; the website keeps the files, this bot a copy in DATA_DIR/site_pictures) for the
    # talent's picture, banner and weekly schedule picture, and schedule_until = unix seconds after which
    # the schedule picture stops showing (the Sunday night after its week). "" / 0 = none.
    ("people", "picture", "TEXT NOT NULL DEFAULT ''"),
    ("people", "banner", "TEXT NOT NULL DEFAULT ''"),
    ("people", "schedule_pic", "TEXT NOT NULL DEFAULT ''"),
    ("people", "schedule_until", "INTEGER NOT NULL DEFAULT 0"),
    # the website's Fact file (vtuberhq-site feature "facts", Sen 2026-12-12): the talent's debut day, birthday,
    # fan name, hashtag, fan mark and model credits as one JSON object (sitelink.FACT_LIMITS, checked by
    # sitelink.EditApplier._facts), edited on the website's My page and pushed back as talent "facts"
    ("people", "facts", "TEXT NOT NULL DEFAULT '{}'"),
)


# Joined after "JOIN people p": only the people one server follows, with THAT server's group and
# hidden flag as f.grp / f.hidden. Its "?" (the server id) comes first in the query's arguments.
_FOLLOWED = "JOIN follows f ON f.person_id=p.id AND f.server_id=? "
# A collab row with the person's name and their group in the CURRENT server ("" when it doesn't follow
# them). Collab decisions are still one set for the whole bot (only the home server's owner gets asked). Its "?" (the server id) comes first in the arguments.
_COLLAB = ("SELECT c.*, p.name, COALESCE(f.grp, '') AS grp FROM collabs c JOIN people p ON p.id=c.person_id "
           "LEFT JOIN follows f ON f.person_id=p.id AND f.server_id=? ")


def _json_or(text: Any, default: Any) -> Any:
    """``text`` read as JSON, or ``default`` when it isn't (a damaged row never stops a push)."""
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def _jsonable(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Lists / dicts (sessions.platforms, sessions.links) are stored as JSON text."""
    return {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in fields.items()}


class Store:
    """One per bot (``flavrpromo/__main__.py``). Thread-safe: one connection behind a lock."""

    def __init__(self, path: Path | str, home_server: int = 0):
        """``home_server``: the Discord server id in GUILD_ID (flavrpromo/__main__.py), 0 when it isn't
        set. It is the server every call means when it doesn't name one (``self.server``)."""
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            # shared by the Data and Discord containers (see the top): wait up to 5 s for the other
            # one's write instead of failing, and WAL so a reader never blocks the writer. Harmless
            # with one container. WAL keeps two side files next to the database (-wal, -shm);
            # flavrpromo/backup.py copies through SQLite, so a backup never needs them.
            self._db.execute("PRAGMA busy_timeout = 5000")
            try:
                self._db.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError:
                pass                # a folder that can't do WAL (some network shares): the old mode still works
        # where the safety copy went, when this start changed an older database to the master list
        # (None otherwise); flavrpromo/__main__.py logs it
        self.safety_copy: Optional[Path] = self._copy_before_master_list()
        self._db.executescript(SCHEMA)
        for table, col, decl in ADDED_COLUMNS:
            have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
            if col not in have:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self._db.executescript(MASTER_SCHEMA)
        self._db.executescript(SERVERS_SCHEMA)
        self._db.executescript(LINK_SCHEMA)
        self._db.commit()
        self.server = self._settle_home(int(home_server or 0))
        self._adopt_unfollowed()

    # ── the master list: servers + follows ─────────────────────────────
    def _copy_before_master_list(self) -> Optional[Path]:
        """A whole copy of a database from before the master list (it has people but no follows table),
        made before anything is changed: DATA_DIR/backups/before-master-list-<date>.db. Returns where it
        went; None for a new database, one already changed, or the in-memory one the tests use."""
        if str(self.path) == ":memory:":
            return None
        tables = {r["name"] for r in self._db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "people" not in tables or "follows" in tables:
            return None
        folder = self.path.parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"before-master-list-{time.strftime('%Y-%m-%d-%H%M%S')}.db"
        dst = sqlite3.connect(str(out))
        try:
            self._db.backup(dst)            # SQLite's own copy: safe while the file is open
        finally:
            dst.close()
        return out

    def _settle_home(self, wanted: int) -> int:
        """Which server is home, remembered in kv "home_server". The first start with GUILD_ID set
        after running without it moves everything that was filed under server 0 to the real id. A
        GUILD_ID that later CHANGES is not followed (the data stays with the first one; moving a
        group to another server is a command of the many-servers work, not a settings edit).
        ``follow_guild_id`` (below) is what lets a corrected GUILD_ID take over; flavrpromo/__main__.py
        calls it right after the Store is made."""
        row = self._db.execute("SELECT value FROM kv WHERE key='home_server'").fetchone()
        try:
            saved = int(json.loads(row["value"])) if row else None
        except (ValueError, TypeError):
            saved = None
        home = saved if saved else wanted           # a saved real id wins; saved 0 / nothing takes GUILD_ID
        if saved == 0 and wanted:
            self._db.execute("UPDATE OR IGNORE follows SET server_id=? WHERE server_id=0", (wanted,))
            self._db.execute("DELETE FROM follows WHERE server_id=0")       # rows that were already there under the real id
            self._db.execute("DELETE FROM servers WHERE id=0")
        if saved != home:
            self._db.execute("INSERT INTO kv(key, value) VALUES('home_server', ?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(home),))
        self._db.execute("INSERT OR IGNORE INTO servers(id, name, added_at) VALUES(?, '', ?)", (home, time.time()))
        self._db.commit()
        return home

    def rehome(self, new_home: int) -> bool:
        """Make ``new_home`` the home server, moving everything the old home followed to it. ONLY for the
        test stack (flavrpromo/__main__.py, TEST_MODE): a copy of the live bot's data arrives with the
        live server as home, and the test bot lives in a different server. The old home's kv settings
        are already the unprefixed ones, so they simply become the new home's. False = nothing to do."""
        new_home = int(new_home or 0)
        if not new_home or new_home == self.server:
            return False
        with self._lock:
            old = self.server
            self._db.execute("DELETE FROM follows WHERE server_id=?", (new_home,))
            self._db.execute("UPDATE follows SET server_id=? WHERE server_id=?", (new_home, old))
            self._db.execute("DELETE FROM servers WHERE id IN (?, ?)", (old, new_home))
            self._db.execute("INSERT INTO servers(id, name, added_at) VALUES(?, '', ?)", (new_home, time.time()))
            self._db.execute("INSERT INTO kv(key, value) VALUES('home_server', ?) "
                             "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(new_home),))
            self._db.commit()
            self.server = new_home
        return True

    def follow_guild_id(self, wanted: int) -> str:
        """Make the remembered home server (kv "home_server") match GUILD_ID again when the two differ.
        flavrpromo/__main__.py calls this at every start (not on the test stack, which uses ``rehome``
        itself). Why: the home is remembered from the FIRST start with a GUILD_ID, so one start with a
        wrong id (a live and a test stack with crossed settings, Sen 2026-12-03) left the bot calling
        the wrong server home for good: the slash commands went to GUILD_ID, and every command there
        was answered with "this server isn't set up". Returns:
          ""      nothing to do (GUILD_ID empty, or already home)
          "moved" GUILD_ID is home now; everything the old home followed went with it (``rehome``)
          "kept"  GUILD_ID names a server this bot already serves as an OTHER server (it is on the allow
                  list, or has follows / settings of its own). Swapping would throw that server's own
                  list away, so nothing changes and the caller logs it."""
        wanted = int(wanted or 0)
        if not wanted or wanted == self.server:
            return ""
        if self.is_other_server(wanted):
            return "kept"
        return "moved" if self.rehome(wanted) else ""

    def is_other_server(self, server_id: int) -> bool:
        """True when ``server_id`` is already set up as one of this bot's OTHER servers: it is on the allow
        list (/server allow), or has follows or settings of its own. Home can never be moved onto such a
        server (``follow_guild_id``, ``move_home``, /server move), because ``rehome`` would throw its own
        list away. Call it outside any ``as_server`` (it reads the bot-wide allow list)."""
        sid = int(server_id or 0)
        with self._lock:
            follows = self._db.execute("SELECT COUNT(*) AS n FROM follows WHERE server_id=?", (sid,)).fetchone()["n"]
            # the other server's own settings are the kv keys "srv.<id>.<key>" (``_key``)
            own = self._db.execute("SELECT COUNT(*) AS n FROM kv WHERE key LIKE ?", (f"srv.{sid}.%",)).fetchone()["n"]
        allowed = [int(x) for x in self.get("allowed_servers") or []]
        return bool(follows or own or sid in allowed)

    # What of the home server's settings points at things INSIDE that Discord server (channel ids, the
    # ids of posts the bot keeps editing, role ids) and so means nothing in another server. ``move_home``
    # forgets these; everything else (the streamer list, groups, hosts, share style, DM choices, quiet
    # hours, schedules) is kept. A new kv key that holds a channel, message or role id of the home
    # server belongs in this list. Each entry is a key prefix.
    HOME_PLACE_KEYS = ("calendar_channel.", "live_channel.", "calendar_post.", "day_posts.", "talent_post.",
                       "talent_recap.", "preview_opened.", "preview_host.", "promo.roles")
    MOVE_KEY = "home_server_move"       # kv {"to": server id, "asked_at": unix seconds}: /server move was run
    LEFT_KEY = "home_server_left"       # kv: the old home's id, until the bot has taken its commands away there

    def forget_strays(self, channel_here: Any, role_here: Any) -> Dict[str, int]:
        """Forget every place the HOME server's settings name that is not in the home server: left-overs
        of an older home (GUILD_ID changed without /server move), or of a channel deleted since. Called by
        /server move with the home's own id (flavrpromo/bot.py), which passes two checks made from the
        live server: ``channel_here(channel id as text) -> bool`` and ``role_here(role id) -> bool``.
        Settings whose place IS in the home server are left alone, so it is safe to run at any time.
        What goes with a stray channel: a group's calendar channel takes its board, day posts and preview
        notes along; a talent channel takes that person's card and recap notes. Go-live cards of running
        streams posted elsewhere are forgotten too (the next change posts a fresh one). Returns how many
        of each were forgotten: {"live", "calendar", "talent", "roles", "cards"}. Must stay in step with
        HOME_PLACE_KEYS (the same keys, judged one by one)."""
        done = {"live": 0, "calendar": 0, "talent": 0, "roles": 0, "cards": 0}
        with self._lock:
            rows = [(r["key"], r["value"]) for r in self._db.execute(
                "SELECT key, value FROM kv WHERE key LIKE 'live_channel.%' OR key LIKE 'calendar_channel.%'")]
            for key, raw in rows:
                try:
                    channel = str(json.loads(raw) or "")
                except ValueError:
                    channel = ""
                if channel and channel_here(channel):
                    continue
                kind, group = key.split(".", 1)
                self._db.execute("DELETE FROM kv WHERE key=?", (key,))
                if kind == "calendar_channel":
                    for other in ("calendar_post", "day_posts", "preview_opened", "preview_host"):
                        self._db.execute("DELETE FROM kv WHERE key=?", (f"{other}.{group}",))
                done["live" if kind == "live_channel" else "calendar"] += 1
            for r in self._db.execute("SELECT id, talent_channel FROM people WHERE talent_channel != ''").fetchall():
                if not channel_here(str(r["talent_channel"])):
                    self._db.execute("UPDATE people SET talent_channel='' WHERE id=?", (r["id"],))
                    self._db.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"talent_post.{r['id']}", f"talent_recap.{r['id']}"))
                    done["talent"] += 1
            for r in self._db.execute("SELECT id, post_channel FROM sessions WHERE ended_at IS NULL AND post_channel != ''").fetchall():
                if not channel_here(str(r["post_channel"])):
                    self._db.execute("UPDATE sessions SET post_channel='', post_message='', extra_posts='[]' WHERE id=?", (r["id"],))
                    done["cards"] += 1
            self._db.commit()
        roles = [int(x) for x in self.get("promo.roles") or []]          # the community calendar's roles (flavrpromo/promo.py)
        kept = [x for x in roles if role_here(x)]
        if len(kept) != len(roles):
            self.put("promo.roles", kept)
            done["roles"] = len(roles) - len(kept)
        return done

    def move_home(self, new_home: int) -> bool:
        """Move the bot's home to a NEW Discord server (/server move, then GUILD_ID changed in the stack;
        flavrpromo/__main__.py calls this at the next start, before the bot connects). Like ``rehome``
        the streamer list and settings go along, but everything in HOME_PLACE_KEYS, every talent channel
        and the go-live cards of streams still running are forgotten: they name channels and posts of the
        old server, and the bot would otherwise keep posting there. The old posts themselves stay up.
        Leaves the old home's id in kv LEFT_KEY for flavrpromo/bot.py (on_ready) and clears MOVE_KEY.
        False (nothing changed) when ``new_home`` is empty, already home, or one of the other servers."""
        new_home, old = int(new_home or 0), self.server
        if not new_home or new_home == old or self.is_other_server(new_home) or not self.rehome(new_home):
            return False
        with self._lock:
            for prefix in self.HOME_PLACE_KEYS:
                self._db.execute("DELETE FROM kv WHERE key LIKE ?", (prefix + "%",))
            self._db.execute("UPDATE people SET talent_channel=''")
            # a stream that is live right now: its card in the old server is left as it is, and the
            # next change posts a fresh card in the new server once /setup live-channel is done
            self._db.execute("UPDATE sessions SET post_channel='', post_message='', extra_posts='[]' WHERE ended_at IS NULL")
            self._db.execute("DELETE FROM kv WHERE key=?", (self.MOVE_KEY,))
            self._db.commit()
        self.put(self.LEFT_KEY, old)
        return True

    def _adopt_unfollowed(self) -> int:
        """Anyone no server follows gets followed by the home server, with the group / hidden flag from
        the old people columns. That is the one-time move of an older database (everyone, on the first
        start), and it also picks up people added while the stack was rolled back to an older version.
        Returns how many were adopted."""
        cur = self._db.execute(
            "INSERT INTO follows(server_id, person_id, grp, hidden, added_by, added_at) "
            "SELECT ?, id, grp, hidden, added_by, added_at FROM people "
            "WHERE id NOT IN (SELECT person_id FROM follows)", (self.server,))
        self._db.commit()
        return cur.rowcount

    def _srv(self, server: Optional[int]) -> int:
        """The server a call is about: the one given, else the current one (``as_server``), else home."""
        if server is not None:
            return int(server)
        return CURRENT_SERVER.get() or self.server

    def default_group(self, server: Optional[int] = None) -> str:
        """The group a newly followed person lands in when none is named: "flavr" at home, "main" in
        every other server (flavrpromo/groups.py gives "main" that server's own name)."""
        return "flavr" if self.is_home(server) else "main"

    @property
    def current(self) -> int:
        """The server calls mean right now (home unless inside ``as_server``)."""
        return self._srv(None)

    def is_home(self, server: Optional[int] = None) -> bool:
        """True when ``server`` (default: the current one) is the home server."""
        return self._srv(server) == self.server

    @contextlib.contextmanager
    def as_server(self, server: Optional[int]) -> Iterator[None]:
        """``with store.as_server(id):`` every call inside means that server (see the top of this file).
        None, 0 or the home id = home. Tasks started inside inherit it (asyncio copies the context)."""
        sid = int(server or 0)
        token = CURRENT_SERVER.set(0 if sid == self.server else sid)
        try:
            yield
        finally:
            CURRENT_SERVER.reset(token)

    def _key(self, key: str) -> str:
        """The kv key as stored: another server's own keys get "srv.<id>." in front (not SHARED_KEYS)."""
        srv = CURRENT_SERVER.get()
        if not srv or srv == self.server or key.startswith(SHARED_KEYS):
            return key
        return f"srv.{srv}.{key}"

    def server_forget(self, server_id: int) -> None:
        """A server the bot left or was taken off the allow list: its follows, settings and post records
        go (people nobody else follows leave the master list). Never the home server."""
        sid = int(server_id)
        if sid == self.server:
            return
        with self._lock:
            ids = [r[0] for r in self._db.execute("SELECT person_id FROM follows WHERE server_id=?", (sid,))]
        for pid in ids:
            self.unfollow(pid, sid)
        with self._lock:
            self._db.execute("DELETE FROM kv WHERE key LIKE ?", (f"srv.{sid}.%",))
            self._db.execute("DELETE FROM live_posts WHERE server_id=?", (sid,))
            self._db.execute("DELETE FROM servers WHERE id=?", (sid,))
            self._db.commit()

    def server_row(self, server_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            r = self._db.execute("SELECT * FROM servers WHERE id=?", (int(server_id),)).fetchone()
        return dict(r) if r else None

    def server_add(self, server_id: int, name: str = "", owner_id: str = "") -> None:
        """Remember a server the bot serves (or update its name / owner). flavrpromo/bot.py calls this
        when the bot is in an allowed server (``PromoBot.adopt``)."""
        with self._lock:
            self._db.execute("INSERT INTO servers(id, name, owner_id, added_at) VALUES(?,?,?,?) "
                             "ON CONFLICT(id) DO UPDATE SET name=excluded.name, owner_id=excluded.owner_id",
                             (int(server_id), name, str(owner_id), time.time()))
            self._db.commit()

    def servers(self) -> List[Dict[str, Any]]:
        """Every server, home first, each with ``home`` (bool) and ``follows`` (how many people it follows)."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM follows f WHERE f.server_id=s.id) AS follows FROM servers s "
                "ORDER BY s.id != ?, s.added_at", (self.server,))]
        for r in rows:
            r["home"] = r["id"] == self.server
        return rows

    def follow(self, person_id: int, group: str = "", server: Optional[int] = None, added_by: str = "") -> bool:
        """Make ``server`` follow someone on the master list, in ``group`` (already followed: the group
        is changed). True when the follow is new."""
        srv = self._srv(server)
        with self._lock:
            new = self._db.execute("SELECT 1 FROM follows WHERE server_id=? AND person_id=?", (srv, person_id)).fetchone() is None
            self._follow(srv, person_id, group or self.default_group(srv), added_by)
            self._db.commit()
        return new

    def _follow(self, srv: int, person_id: int, group: str, added_by: str = "") -> None:
        """follow() without the lock / commit, for callers that hold them. Keeps the old people.grp
        column in step for the home server (see the note at the top about rolling back)."""
        self._db.execute("INSERT INTO follows(server_id, person_id, grp, added_by, added_at) VALUES(?,?,?,?,?) "
                         "ON CONFLICT(server_id, person_id) DO UPDATE SET grp=excluded.grp",
                         (srv, person_id, group, added_by, time.time()))
        if srv == self.server:
            self._db.execute("UPDATE people SET grp=? WHERE id=?", (group, person_id))

    def unfollow(self, person_id: int, server: Optional[int] = None) -> str:
        """``server`` stops following someone. When no server follows them any more they leave the master
        list (with their channels, streams and schedule), so the watcher stops checking them.
        → "removed" (gone from the master list) | "unfollowed" (others still follow) | "" (wasn't followed)."""
        srv = self._srv(server)
        with self._lock:
            n = self._db.execute("DELETE FROM follows WHERE server_id=? AND person_id=?", (srv, person_id)).rowcount
            if not n:
                return ""
            left = self._db.execute("SELECT COUNT(*) FROM follows WHERE person_id=?", (person_id,)).fetchone()[0]
            if not left:
                self._db.execute("DELETE FROM people WHERE id=?", (person_id,))
            self._db.commit()
        return "unfollowed" if left else "removed"

    def followers(self, person_id: int) -> List[Dict[str, Any]]:
        """Which servers follow this person: [{server_id, grp, hidden}], home first. The many-servers
        Discord work posts one go-live card per row."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT server_id, grp, hidden FROM follows WHERE person_id=? ORDER BY server_id != ?, id",
                (person_id, self.server))]

    # ── kv (per server unless the key is in SHARED_KEYS: see ``_key``) ───
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key=?", (self._key(key),)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute("INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (self._key(key), json.dumps(value)))
            self._db.commit()

    def delete(self, key: str) -> None:
        """Forget a kv key (/group remove clears that group's channels and post)."""
        with self._lock:
            self._db.execute("DELETE FROM kv WHERE key=?", (self._key(key),))
            self._db.commit()

    # ── people + accounts ──────────────────────────────────────────────
    def add_person(self, name: str, group: str = "", is_owner: bool = False, added_by: str = "",
                   server: Optional[int] = None) -> int:
        """Add (or find) a person by name on the master list and make ``server`` follow them in
        ``group``; returns their id. The owner flag is updated. Someone another server already follows
        is found, not added twice."""
        srv = self._srv(server)
        group = group or self.default_group(srv)    # any group key (flavrpromo/groups.py checks it in the commands)
        with self._lock:
            row = self._db.execute("SELECT id FROM people WHERE lower(name)=lower(?)", (name,)).fetchone()
            if row:
                pid = int(row["id"])
                self._db.execute("UPDATE people SET is_owner=MAX(is_owner, ?) WHERE id=?", (int(is_owner), pid))
            else:
                # people.grp here is only the old column (see the note at the top); follows is what counts
                cur = self._db.execute("INSERT INTO people(name, grp, is_owner, added_by, added_at) VALUES(?,?,?,?,?)",
                                       (name, group, int(is_owner), added_by, time.time()))
                pid = int(cur.lastrowid)
            self._follow(srv, pid, group, added_by)
            self._db.commit()
            return pid

    def add_account(self, person_id: int, platform: str, handle: str) -> bool:
        """Link a channel to a person. False when that channel already belongs to someone."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO accounts(person_id, platform, handle) VALUES(?,?,?)",
                                 (person_id, platform, handle))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def change_account(self, person_id: int, platform: str, handle: str) -> str:
        """/friend edit: give a person a new channel on ``platform`` (replacing the one they had, or added
        when they had none). The channel id / name / picture are cleared so the watcher looks it up
        again; upcoming streams from the old channel go. → "changed" | "added" | "taken" (someone else
        already has that channel)."""
        with self._lock:
            mine = self._db.execute("SELECT id FROM accounts WHERE person_id=? AND platform=?",
                                    (person_id, platform)).fetchone()
            try:
                if mine:
                    self._db.execute("UPDATE accounts SET handle=?, platform_id='', display='', avatar='' WHERE id=?",
                                     (handle, mine["id"]))
                    self._db.execute("DELETE FROM scheduled WHERE person_id=? AND platform=? AND at>?",
                                     (person_id, platform, time.time()))
                else:
                    self._db.execute("INSERT INTO accounts(person_id, platform, handle) VALUES(?,?,?)",
                                     (person_id, platform, handle))
                self._db.commit()
            except sqlite3.IntegrityError:
                self._db.rollback()
                return "taken"
            return "changed" if mine else "added"

    def remove_account(self, person_id: int, platform: str) -> bool:
        """/friend drop: stop following one of a person's platforms (the person and their other
        channels stay). Upcoming streams from it go; past streams stay on the calendar. If it was
        their main platform, the main falls back to the default order (flavrpromo/watcher.py)."""
        with self._lock:
            cur = self._db.execute("DELETE FROM accounts WHERE person_id=? AND platform=?", (person_id, platform))
            self._db.execute("DELETE FROM scheduled WHERE person_id=? AND platform=? AND at>?",
                             (person_id, platform, time.time()))
            self._db.execute("UPDATE people SET main_platform='' WHERE id=? AND main_platform=?", (person_id, platform))
            self._db.commit()
            return cur.rowcount > 0

    def set_accounts(self, person_id: int, changed: List[Tuple[int, str]], added: List[Tuple[str, str]],
                     removed: List[int], main: Optional[str] = None) -> bool:
        """The website's Stream channels editor (vtuberhq-site edit ``talent_channels``, sitelink.EditApplier
        ._talent_channels): every change to one person's channels in ONE transaction, so a refused handle
        changes nothing. ``changed``: (accounts.id, new handle) of their own rows, looked up again by the
        watcher like /friend edit (``change_account``); ``added``: (platform, handle); ``removed``: accounts
        ids, like /friend drop (``remove_account``). Upcoming streams of a platform that lost or changed a
        channel go (the watcher finds them again from what is left). ``main``: None = leave main_platform,
        "" = automatic, else a platform; a main platform with no channel left falls back to "".
        False (nothing saved) when a handle already belongs to someone else (index accounts_handle)."""
        now = time.time()
        with self._lock:
            mine = {int(r["id"]): r["platform"] for r in
                    self._db.execute("SELECT id, platform FROM accounts WHERE person_id=?", (person_id,))}
            touched = set()
            try:
                # removals first, so a handle moved from one row to another doesn't hit the unique index
                for aid in removed:
                    if aid in mine:
                        self._db.execute("DELETE FROM accounts WHERE id=? AND person_id=?", (aid, person_id))
                        touched.add(mine[aid])
                for aid, handle in changed:
                    if aid in mine:
                        self._db.execute("UPDATE accounts SET handle=?, platform_id='', display='', avatar='' "
                                         "WHERE id=? AND person_id=?", (handle, aid, person_id))
                        touched.add(mine[aid])
                for platform, handle in added:
                    self._db.execute("INSERT INTO accounts(person_id, platform, handle) VALUES(?,?,?)",
                                     (person_id, platform, handle))
                for platform in touched:
                    self._db.execute("DELETE FROM scheduled WHERE person_id=? AND platform=? AND at>?",
                                     (person_id, platform, now))
                if main is not None:
                    self._db.execute("UPDATE people SET main_platform=? WHERE id=?", (main, person_id))
                left = {r[0] for r in self._db.execute("SELECT platform FROM accounts WHERE person_id=?", (person_id,))}
                row = self._db.execute("SELECT main_platform FROM people WHERE id=?", (person_id,)).fetchone()
                if row and row[0] and row[0] not in left:
                    self._db.execute("UPDATE people SET main_platform='' WHERE id=?", (person_id,))
                self._db.commit()
            except sqlite3.IntegrityError:
                self._db.rollback()
                return False
            return True

    def set_account_info(self, account_id: int, platform_id: str = "", display: str = "", avatar: str = "") -> None:
        with self._lock:
            self._db.execute("UPDATE accounts SET platform_id=COALESCE(NULLIF(?, ''), platform_id), "
                             "display=COALESCE(NULLIF(?, ''), display), avatar=COALESCE(NULLIF(?, ''), avatar) WHERE id=?",
                             (platform_id, display, avatar, account_id))
            self._db.commit()

    def set_x(self, person_id: int, handle: str) -> None:
        """/friend x: their X handle ("" removes it), without the @."""
        with self._lock:
            self._db.execute("UPDATE people SET x_handle=? WHERE id=?", (handle.strip().lstrip("@"), person_id))
            self._db.commit()

    def set_hidden(self, person_id: int, hidden: bool, server: Optional[int] = None) -> None:
        """/friend hide: off ``server``'s calendar and recap (still watched for go-live posts)."""
        srv = self._srv(server)
        with self._lock:
            self._db.execute("UPDATE follows SET hidden=? WHERE server_id=? AND person_id=?", (int(hidden), srv, person_id))
            if srv == self.server:          # the old column, kept in step for a roll-back
                self._db.execute("UPDATE people SET hidden=? WHERE id=?", (int(hidden), person_id))
            self._db.commit()

    def set_group(self, person_id: int, group: str, server: Optional[int] = None) -> None:
        """/friend group: move one person to another group key (flavrpromo/groups.py) in ``server``."""
        srv = self._srv(server)
        with self._lock:
            self._db.execute("UPDATE follows SET grp=? WHERE server_id=? AND person_id=?", (group, srv, person_id))
            if srv == self.server:
                self._db.execute("UPDATE people SET grp=? WHERE id=?", (group, person_id))
            self._db.commit()

    def move_group(self, old: str, new: str, server: Optional[int] = None) -> int:
        """/group remove: everyone ``server`` has in ``old`` moves to ``new``; returns how many moved."""
        srv = self._srv(server)
        with self._lock:
            cur = self._db.execute("UPDATE follows SET grp=? WHERE server_id=? AND grp=?", (new, srv, old))
            if srv == self.server:
                self._db.execute("UPDATE people SET grp=? WHERE grp=?", (new, old))
            self._db.commit()
            return cur.rowcount

    TALENT_FIELDS = ("talent_channel", "discord_user", "live_group", "live_own")

    def set_talent(self, person_id: int, **fields: Any) -> None:
        """/talent and /me (flavrpromo/talent.py): change any of TALENT_FIELDS for one person."""
        fields = {k: v for k, v in fields.items() if k in self.TALENT_FIELDS}
        if not fields:
            return
        with self._lock:
            self._db.execute(f"UPDATE people SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), person_id))
            self._db.commit()

    def set_main(self, person_id: int, platform: str) -> None:
        with self._lock:
            self._db.execute("UPDATE people SET main_platform=? WHERE id=?", (platform, person_id))
            self._db.commit()

    def remove_person(self, name: str, server: Optional[int] = None) -> bool:
        """/friend remove: ``server`` stops following them (``unfollow``: they leave the master list
        when it was the last server following). False when that server didn't follow anyone by that name."""
        with self._lock:
            row = self._db.execute("SELECT id FROM people WHERE lower(name)=lower(?)", (name,)).fetchone()
        return bool(row and self.unfollow(int(row["id"]), server))

    def people(self, group: Optional[str] = None, server: Optional[int] = None) -> List[Dict[str, Any]]:
        """Everyone ``server`` follows (or one of its groups), each with an ``accounts`` list, sorted by
        name. ``grp`` and ``hidden`` in each row are that server's."""
        srv = self._srv(server)
        with self._lock:
            q = ("SELECT p.*, f.grp AS f_grp, f.hidden AS f_hidden FROM people p "
                 "JOIN follows f ON f.person_id=p.id AND f.server_id=?" + (" WHERE f.grp=?" if group else "") +
                 " ORDER BY lower(p.name)")
            rows = [dict(r) for r in self._db.execute(q, (srv, group) if group else (srv,))]
            accs = [dict(r) for r in self._db.execute("SELECT * FROM accounts ORDER BY platform")]
        by: Dict[int, List[Dict[str, Any]]] = {}
        for a in accs:
            by.setdefault(a["person_id"], []).append(a)
        for r in rows:
            r["grp"], r["hidden"] = r.pop("f_grp"), r.pop("f_hidden")      # the server's, not the old columns
            r["accounts"] = by.get(r["id"], [])
        return rows

    def everyone(self) -> List[Dict[str, Any]]:
        """The MASTER LIST: every person any server follows, once, each with ``accounts``; the watcher's
        input (flavrpromo/watcher.py). ``grp`` / ``hidden`` are the HOME server's ("" / 0 when only other
        servers follow them); what a server shows comes from ``people`` while that server is current."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute(
                "SELECT p.*, COALESCE(f.grp, '') AS f_grp, COALESCE(f.hidden, 0) AS f_hidden FROM people p "
                "LEFT JOIN follows f ON f.person_id=p.id AND f.server_id=? "
                "WHERE p.id IN (SELECT person_id FROM follows) ORDER BY lower(p.name)", (self.server,))]
            accs = [dict(r) for r in self._db.execute("SELECT * FROM accounts ORDER BY platform")]
        by: Dict[int, List[Dict[str, Any]]] = {}
        for a in accs:
            by.setdefault(a["person_id"], []).append(a)
        for r in rows:
            r["grp"], r["hidden"] = r.pop("f_grp"), r.pop("f_hidden")
            r["accounts"] = by.get(r["id"], [])
        return rows

    def person_by_id(self, person_id: int, server: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """One followed person as ``server`` (default: the current one) sees them; None when it doesn't follow them."""
        return next((p for p in self.people(server=server) if p["id"] == int(person_id)), None)

    def person_anywhere(self, name: str) -> Optional[Dict[str, Any]]:
        """Someone on the master list by name, whichever servers follow them (/friend add in a second
        server finds the streamer the first one added)."""
        return next((p for p in self.everyone() if p["name"].lower() == name.lower()), None)

    def account_owner(self, platform: str, handle: str) -> Optional[int]:
        """The person id that already has this channel (handle as typed, any case), else None."""
        with self._lock:
            r = self._db.execute("SELECT person_id FROM accounts WHERE platform=? AND lower(handle)=lower(?)",
                                 (platform, handle)).fetchone()
        return int(r[0]) if r else None

    def person(self, name: str, server: Optional[int] = None) -> Optional[Dict[str, Any]]:
        for p in self.people(server=server):
            if p["name"].lower() == name.lower():
                return p
        return None

    def accounts(self, platform: str) -> List[Dict[str, Any]]:
        """Every account on one platform with its person's name / group (watcher input). This is the
        MASTER LIST: every followed person's channel exactly once, whichever servers follow them.
        ``grp`` is the home server's group for them ("" when only other servers follow them)."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT a.*, p.name, COALESCE(f.grp, '') AS grp, p.is_owner FROM accounts a "
                "JOIN people p ON p.id=a.person_id LEFT JOIN follows f ON f.person_id=p.id AND f.server_id=? "
                "WHERE a.platform=?", (self.server, platform))]

    # ── sessions ───────────────────────────────────────────────────────
    def _posts(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Give stream rows the CURRENT server's post ids and host (POST_FIELDS). Home: the rows already
        have them. Another server: from live_posts, blank where it posted nothing. Caller holds no lock."""
        srv = self._srv(None)
        if srv == self.server or not rows:
            return rows
        with self._lock:
            mine = {r["session_id"]: dict(r) for r in self._db.execute(
                "SELECT * FROM live_posts WHERE server_id=?", (srv,))}
        for r in rows:
            got = mine.get(r.get("id")) or _POST_BLANK
            for k in POST_FIELDS:
                r[k] = got[k]
        return rows

    def open_session(self, person_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._db.execute("SELECT * FROM sessions WHERE person_id=? AND ended_at IS NULL "
                                   "ORDER BY started_at DESC LIMIT 1", (person_id,)).fetchone()
        return self._posts([dict(row)])[0] if row else None

    def last_session(self, person_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._db.execute("SELECT * FROM sessions WHERE person_id=? ORDER BY started_at DESC LIMIT 1",
                                   (person_id,)).fetchone()
        return self._posts([dict(row)])[0] if row else None

    def start_session(self, person_id: int, now: float, **fields: Any) -> int:
        cols = {"person_id": person_id, "started_at": now, "last_seen": now, **_jsonable(fields)}
        with self._lock:
            cur = self._db.execute(f"INSERT INTO sessions({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                                   tuple(cols.values()))
            self._db.commit()
            return int(cur.lastrowid)

    def update_session(self, sid: int, **fields: Any) -> None:
        """Change a stream's row. While another server is current, its post ids / host (POST_FIELDS) go
        to live_posts instead, so they never overwrite the home server's."""
        if not fields:
            return
        fields = _jsonable(fields)
        srv = self._srv(None)
        if srv != self.server:
            mine = {k: fields.pop(k) for k in list(fields) if k in POST_FIELDS}
            if mine:
                with self._lock:
                    self._db.execute("INSERT OR IGNORE INTO live_posts(server_id, session_id) VALUES(?,?)", (srv, sid))
                    self._db.execute(f"UPDATE live_posts SET {', '.join(k + '=?' for k in mine)} "
                                     "WHERE server_id=? AND session_id=?", (*mine.values(), srv, sid))
                    self._db.commit()
            if not fields:
                return
        with self._lock:
            self._db.execute(f"UPDATE sessions SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), sid))
            self._db.commit()

    def delete_session(self, sid: int) -> None:
        """Remove one stream's row (and, through the tables' own links, other servers' post records).
        Only the test stack's /test replay uses this, for the stand-in stream it makes."""
        with self._lock:
            self._db.execute("DELETE FROM segments WHERE session_id=?", (sid,))
            self._db.execute("DELETE FROM sessions WHERE id=?", (sid,))
            self._db.commit()

    def session(self, sid: int) -> Optional[Dict[str, Any]]:
        """One stream's row as it is in the database right now (flavrpromo/link.py: the Discord side
        reads the post ids it saved itself before handling an event the Data side wrote earlier)."""
        with self._lock:
            row = self._db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        return self._posts([dict(row)])[0] if row else None

    def sessions_between(self, start: float, end: float, group: Optional[str] = None,
                         server: Optional[int] = None) -> List[Dict[str, Any]]:
        """Streams of the people ``server`` follows that STARTED in [start, end) (unix s), with name /
        group / hidden; the calendar's past and live tiles. A stream past midnight stays on the day it started."""
        with self._lock:
            q = ("SELECT s.*, p.name, f.grp, f.hidden, p.main_platform FROM sessions s JOIN people p ON p.id=s.person_id "
                 + _FOLLOWED + "WHERE s.started_at >= ? AND s.started_at < ?" + (" AND f.grp=?" if group else "") +
                 " ORDER BY s.started_at")
            args = (self._srv(server), start, end)
            rows = [dict(r) for r in self._db.execute(q, args + ((group,) if group else ()))]
        return self._posts(rows) if server is None else rows

    def merge_overlaps(self) -> int:
        """Fold together sessions of one person that overlap in time (a stream counted twice:
        the watcher ended it while a platform hadn't been checked, then saw it again with its
        real, earlier start). The LATER row is kept (its Discord post is the current one) and
        takes the earlier start; the earlier row is deleted. Called once at start-up
        (flavrpromo/__main__.py). Returns how many rows were folded."""
        folded = 0
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM sessions ORDER BY person_id, started_at, id")]
            for a, b in zip(rows, rows[1:]):
                if a["person_id"] != b["person_id"] or a["ended_at"] is None or b["started_at"] >= a["ended_at"]:
                    continue
                self._db.execute("UPDATE sessions SET started_at=?, restarts=MAX(restarts, ?), "
                                 "ended_at=CASE WHEN ended_at IS NULL THEN NULL ELSE MAX(ended_at, ?) END WHERE id=?",
                                 (min(a["started_at"], b["started_at"]), a["restarts"], a["ended_at"], b["id"]))
                # other servers' cards: the kept row takes the dropped one's where it has none of its own
                self._db.execute("UPDATE OR IGNORE live_posts SET session_id=? WHERE session_id=?", (b["id"], a["id"]))
                self._db.execute("DELETE FROM live_posts WHERE session_id=?", (a["id"],))
                self._db.execute("DELETE FROM sessions WHERE id=?", (a["id"],))
                b["started_at"] = min(a["started_at"], b["started_at"])
                folded += 1
            self._db.commit()
        return folded

    def live_now(self, server: Optional[int] = None) -> List[Dict[str, Any]]:
        """Open sessions of the people ``server`` follows, with the person's name / group, newest first (/live)."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute(
                "SELECT s.*, p.name, f.grp FROM sessions s JOIN people p ON p.id=s.person_id " + _FOLLOWED +
                "WHERE s.ended_at IS NULL ORDER BY s.started_at DESC", (self._srv(server),))]
        return self._posts(rows) if server is None else rows

    # ── scheduled streams (calendar) ───────────────────────────────────
    def replace_scheduled(self, person_id: int, platform: str, items: List[Dict[str, Any]],
                          now: Optional[float] = None) -> List[Dict[str, Any]]:
        """The platform's current list of upcoming streams for one person.

        ``items``: [{key, at, title, game, url, thumb}]. Future rows of this person + platform
        that aren't in ``items`` any more are deleted (cancelled); past rows stay (the recap's
        LATE NOTICE check needs them). Returns the rows that are NEW (for "Lulu scheduled Thu
        7 PM" pings). first_seen keeps the time the bot first saw each one."""
        now = time.time() if now is None else now
        new: List[Dict[str, Any]] = []
        with self._lock:
            keys = [str(i["key"]) for i in items]
            old = {r["item_key"] for r in self._db.execute(
                "SELECT item_key FROM scheduled WHERE person_id=? AND platform=?", (person_id, platform))}
            marks = ", ".join("?" * len(keys)) or "''"       # NOT IN () is a syntax error; '' matches nothing
            self._db.execute(f"DELETE FROM scheduled WHERE person_id=? AND platform=? AND at > ? "
                             f"AND item_key NOT IN ({marks})", (person_id, platform, now, *keys))
            for i in items:
                k = str(i["key"])
                self._db.execute(
                    "INSERT INTO scheduled(person_id, platform, item_key, at, title, game, url, thumb, first_seen) "
                    "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(platform, item_key) DO UPDATE SET at=excluded.at, "
                    "title=excluded.title, game=excluded.game, url=excluded.url, thumb=excluded.thumb",
                    (person_id, platform, k, float(i["at"]), i.get("title") or "", i.get("game") or "",
                     i.get("url") or "", i.get("thumb") or "", now))
                if k not in old:
                    new.append(dict(i))
            self._db.commit()
        return new

    def scheduled_between(self, start: float, end: float, group: Optional[str] = None,
                          server: Optional[int] = None) -> List[Dict[str, Any]]:
        """Upcoming streams of the people ``server`` follows that start in [start, end)."""
        with self._lock:
            q = ("SELECT s.*, p.name, f.grp, f.hidden, p.main_platform FROM scheduled s "
                 "JOIN people p ON p.id=s.person_id " + _FOLLOWED + "WHERE s.at >= ? AND s.at < ?" +
                 (" AND f.grp=?" if group else "") + " ORDER BY s.at")
            args = (self._srv(server), start, end)
            return [dict(r) for r in self._db.execute(q, args + ((group,) if group else ()))]

    def add_manual(self, person_id: int, weekday: int, minute: int, title: str = "", platform: str = "") -> int:
        """/friend schedule: every week on ``weekday`` (0 = Sunday ... 6 = Saturday) at ``minute``
        after local midnight (TZ)."""
        with self._lock:
            cur = self._db.execute("INSERT INTO manual_schedule(person_id, weekday, minute, title, platform) "
                                   "VALUES(?,?,?,?,?)", (person_id, weekday % 7, minute % 1440, title, platform))
            self._db.commit()
            return int(cur.lastrowid)

    def clear_manual(self, person_id: int) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM manual_schedule WHERE person_id=?", (person_id,))
            self._db.commit()
            return cur.rowcount

    # ── games within a stream (flavrpromo/games.py) ────────────────────
    def segments(self, session_id: int) -> List[Dict[str, Any]]:
        """One stream's games, in order."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM segments WHERE session_id=? ORDER BY started_at, id", (session_id,))]

    def segment_add(self, session_id: int, person_id: int, game: str, at: float, tag: str = "") -> int:
        with self._lock:
            cur = self._db.execute("INSERT INTO segments(session_id, person_id, game, tag, started_at) VALUES(?,?,?,?,?)",
                                   (session_id, person_id, game, tag, at))
            self._db.commit()
            return int(cur.lastrowid)

    def segment_close(self, session_id: int, at: float) -> None:
        """End the game that's on in this stream (if any) at ``at``."""
        with self._lock:
            self._db.execute("UPDATE segments SET ended_at=? WHERE session_id=? AND ended_at IS NULL", (at, session_id))
            self._db.commit()

    def segment_set(self, seg_id: int, game: str, tag: str = "") -> None:
        """Rename one game of a stream (the owner corrected it by hand: flavrpromo/games.py ``set_stream``)."""
        with self._lock:
            self._db.execute("UPDATE segments SET game=?, tag=? WHERE id=?", (game, tag, seg_id))
            self._db.commit()

    def segment_drop(self, seg_id: int) -> None:
        """Remove one game of a stream (the owner said the stream had no game: games.set_stream)."""
        with self._lock:
            self._db.execute("DELETE FROM segments WHERE id=?", (seg_id,))
            self._db.commit()

    def game_history(self, person_id: int, before: float, skip_session: Optional[int] = None) -> List[Dict[str, Any]]:
        """Every (stream, game) this person played that started before ``before``: one row per game
        per stream, {session_id, game, at}, oldest first. Streams from before games were tracked
        (sessions.game, the last game the platform showed) count too."""
        with self._lock:
            rows = self._db.execute(
                "SELECT session_id, game, MIN(started_at) AS at FROM segments WHERE person_id=? AND started_at < ? "
                "GROUP BY session_id, lower(game) "
                "UNION SELECT s.id, s.game, s.started_at FROM sessions s WHERE s.person_id=? AND s.started_at < ? "
                "AND s.game != '' AND NOT EXISTS (SELECT 1 FROM segments g WHERE g.session_id=s.id) "
                "ORDER BY at", (person_id, before, person_id, before)).fetchall()
        return [dict(r) for r in rows if r["session_id"] != skip_session]

    def known_games(self, person_id: Optional[int] = None) -> List[str]:
        """Game names seen so far (this person's when given, else everyone's), for matching YouTube titles."""
        with self._lock:
            if person_id is None:
                q, args = "SELECT game FROM segments UNION SELECT game FROM sessions WHERE game != ''", ()
            else:
                q = ("SELECT game FROM segments WHERE person_id=? UNION "
                     "SELECT game FROM sessions WHERE person_id=? AND game != ''")
                args = (person_id, person_id)
            return sorted({r["game"] for r in self._db.execute(q, args) if r["game"]})

    # ── sign-off lines (flavrpromo/signoff.py) ─────────────────────────
    def signoff_add(self, person_id: int, line: str, emoji: str = "") -> int:
        """A new sign-off line; returns its id, or 0 when that person already has the same line
        (case doesn't count)."""
        with self._lock:
            have = self._db.execute("SELECT 1 FROM signoffs WHERE person_id=? AND lower(line)=lower(?)",
                                    (person_id, line)).fetchone()
            if have:
                return 0
            cur = self._db.execute("INSERT INTO signoffs(person_id, line, emoji, added_at) VALUES(?,?,?,?)",
                                   (person_id, line, emoji, time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def signoffs(self, person_id: int) -> List[Dict[str, Any]]:
        """One person's sign-off lines, oldest first (the numbers /friend signoff list shows)."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM signoffs WHERE person_id=? ORDER BY id", (person_id,))]

    def signoff_remove(self, person_id: int, number: int) -> Optional[Dict[str, Any]]:
        """Remove line ``number`` (1 = the oldest, as listed); returns it, or None when there's no such number."""
        rows = self.signoffs(person_id)
        if not 1 <= number <= len(rows):
            return None
        row = rows[number - 1]
        with self._lock:
            self._db.execute("DELETE FROM signoffs WHERE id=?", (row["id"],))
            self._db.commit()
        return row

    # ── merch & sponsors (flavrpromo/merch.py) ─────────────────────────
    MERCH_FIELDS = ("kind", "name", "line", "link", "code", "picture", "starts", "ends", "days", "label",
                    "hosts_ok", "added_by", "hidden")

    def merch_add(self, person_id: int, **fields: Any) -> int:
        """A new merch / sponsor entry (fields already tidied by merch.add); returns its id."""
        cols = [k for k in self.MERCH_FIELDS if k in fields]
        with self._lock:
            cur = self._db.execute(
                f"INSERT INTO merch(person_id, {', '.join(cols)}, added_at) VALUES(?, {', '.join('?' * len(cols))}, ?)",
                (person_id, *[fields[k] for k in cols], time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def merch(self, person_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """One person's entries oldest first (the numbers /me promo list shows), or everyone's (None),
        each with ``person_name``. Not per server: entries belong to the streamer."""
        with self._lock:
            q = "SELECT m.*, p.name AS person_name FROM merch m JOIN people p ON p.id=m.person_id"
            rows = self._db.execute(q + (" WHERE m.person_id=? ORDER BY m.id" if person_id is not None else
                                         " ORDER BY m.id"), (person_id,) if person_id is not None else ())
            return [dict(r) for r in rows]

    def merch_remove(self, person_id: int, number: int) -> Optional[Dict[str, Any]]:
        """Remove entry ``number`` (1 = the oldest, as listed); returns it, or None when there's no such number."""
        rows = self.merch(person_id)
        if not 1 <= number <= len(rows):
            return None
        row = rows[number - 1]
        with self._lock:
            self._db.execute("DELETE FROM merch WHERE id=?", (row["id"],))
            self._db.commit()
        return row

    def merch_row(self, row_id: int) -> Optional[Dict[str, Any]]:
        """One entry by its own id (the website calls promos "m<id>"; flavrpromo/sitelink.py)."""
        with self._lock:
            r = self._db.execute("SELECT * FROM merch WHERE id=?", (int(row_id),)).fetchone()
        return dict(r) if r else None

    def merch_update(self, row_id: int, **fields: Any) -> None:
        """Change any of MERCH_FIELDS of one entry (the website's promo edit; sitelink.py)."""
        fields = {k: v for k, v in fields.items() if k in self.MERCH_FIELDS}
        if not fields:
            return
        with self._lock:
            self._db.execute(f"UPDATE merch SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), int(row_id)))
            self._db.commit()

    def merch_delete(self, row_id: int) -> bool:
        """Remove one entry by its own id (the website's Remove; sitelink.py)."""
        with self._lock:
            n = self._db.execute("DELETE FROM merch WHERE id=?", (int(row_id),)).rowcount
            self._db.commit()
        return bool(n)

    def merch_set_hidden(self, row_id: int, hidden: bool) -> None:
        """The website's Hide / Show (a server manager or the owner; sitelink.py)."""
        with self._lock:
            self._db.execute("UPDATE merch SET hidden=? WHERE id=?", (1 if hidden else 0, int(row_id)))
            self._db.commit()

    # ── the website's talent page facts (flavrpromo/sitelink.py) ───────
    def set_profile(self, person_id: int, tagline: Optional[str] = None, bio: Optional[str] = None) -> None:
        """people.tagline / people.bio (None = leave as it is)."""
        fields = {k: v for k, v in (("tagline", tagline), ("bio", bio)) if v is not None}
        if not fields:
            return
        with self._lock:
            self._db.execute(f"UPDATE people SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), person_id))
            self._db.commit()

    PICTURE_COLUMNS = ("picture", "banner", "schedule_pic", "schedule_until")

    def set_pictures(self, person_id: int, **fields: Any) -> None:
        """The website's picture changes (sitelink.py talent_picture): any of PICTURE_COLUMNS."""
        fields = {k: v for k, v in fields.items() if k in self.PICTURE_COLUMNS}
        if not fields:
            return
        with self._lock:
            self._db.execute(f"UPDATE people SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                             (*fields.values(), person_id))
            self._db.commit()

    def set_links(self, person_id: int, links: List[Dict[str, str]]) -> None:
        """people.links: the talent's own links [{"label", "url"}] (website My page, sitelink.py checks them)."""
        with self._lock:
            self._db.execute("UPDATE people SET links=? WHERE id=?", (json.dumps(links), person_id))
            self._db.commit()

    def set_facts(self, person_id: int, facts: Dict[str, str]) -> None:
        """people.facts: the website's Fact file, the whole dict (website My page; sitelink.py checks it)."""
        with self._lock:
            self._db.execute("UPDATE people SET facts=? WHERE id=?", (json.dumps(facts, ensure_ascii=False), person_id))
            self._db.commit()

    def set_x_feed(self, person_id: int, on: bool) -> None:
        """people.x_feed: show the X posts box on their website page (website My page)."""
        with self._lock:
            self._db.execute("UPDATE people SET x_feed=? WHERE id=?", (1 if on else 0, person_id))
            self._db.commit()

    def signoffs_replace(self, person_id: int, lines: List[Dict[str, str]]) -> None:
        """The website's sign-off editor saves the whole list at once: [{"line", "emoji"}] in order.
        A line that was there already keeps its row (and id), so signoff.pick's memory stays right."""
        with self._lock:
            old = {r["line"].lower(): r["id"] for r in self._db.execute(
                "SELECT id, line FROM signoffs WHERE person_id=?", (person_id,))}
            keep = []
            for item in lines:
                rid = old.pop(item["line"].lower(), None)
                if rid:
                    self._db.execute("UPDATE signoffs SET line=?, emoji=? WHERE id=?", (item["line"], item["emoji"], rid))
                    keep.append(rid)
                else:
                    self._db.execute("INSERT INTO signoffs(person_id, line, emoji, added_at) VALUES(?,?,?,?)",
                                     (person_id, item["line"], item["emoji"], time.time()))
            for rid in old.values():
                self._db.execute("DELETE FROM signoffs WHERE id=?", (rid,))
            self._db.commit()

    def stream_totals(self, starts: Dict[str, float], now: float) -> Dict[int, Dict[str, Dict[str, int]]]:
        """Minutes streamed and number of streams per person since each start in ``starts`` ({"week": unix s,
        "month": ..., "year": ..., "all": 0}), for the website's goals and Channel numbers (flavrpromo/counts.py
        ``for_site``, called by sitelink.build_snapshot). A stream counts in a period when it STARTED in it; a stream
        still running counts up to its last sighting (``last_seen``), so a subathon's hours grow while it is live.
        -> {person id: {"minutes": {period: n}, "streams": {period: n}}}. Read-only; one query per period."""
        out: Dict[int, Dict[str, Dict[str, int]]] = {}
        with self._lock:
            for key, since in starts.items():
                rows = self._db.execute(
                    "SELECT person_id, COUNT(*) AS n, SUM(MAX(0, COALESCE(ended_at, MIN(last_seen, ?)) - started_at)) AS secs "
                    "FROM sessions WHERE started_at >= ? GROUP BY person_id", (now, since))
                for r in rows:
                    one = out.setdefault(int(r["person_id"]), {"minutes": {}, "streams": {}})
                    one["minutes"][key] = int((r["secs"] or 0) // 60)
                    one["streams"][key] = int(r["n"] or 0)
        return out

    def site_facts(self, now: float, ahead: float, behind: float, games_since: float) -> Dict[str, Any]:
        """Everything the website's talent and group pages show about streams, for the whole master
        list at once (sitelink.build_snapshot): {"open": [session rows with no end], "planned": scheduled
        rows starting in [now - 6 h, now + ahead), "manual": every hand-set weekly time, "past": streams
        that ended and started after now - behind, newest first, "games": [{person_id, game, streams}]
        counted from games played since ``games_since``, "signoffs": every sign-off row, "played": the past
        streams' game segments in order, "game_vods": finished streams with a VOD per game since
        ``games_since``, newest first, "month" / "month_games": the last 30 days' finished streams and
        seconds per game}. Unix seconds."""
        with self._lock:
            def q(sql: str, args: tuple = ()) -> List[Dict[str, Any]]:
                return [dict(r) for r in self._db.execute(sql, args)]
            return {
                "open": q("SELECT * FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC"),
                "planned": q("SELECT * FROM scheduled WHERE at >= ? AND at < ? ORDER BY at", (now - 6 * 3600, now + ahead)),
                "manual": q("SELECT * FROM manual_schedule ORDER BY weekday, minute"),
                "past": q("SELECT * FROM sessions WHERE ended_at IS NOT NULL AND started_at >= ? "
                          "ORDER BY started_at DESC", (now - behind,)),
                "games": q("SELECT person_id, game, COUNT(DISTINCT session_id) AS streams FROM segments "
                           "WHERE started_at >= ? AND game != '' GROUP BY person_id, lower(game) "
                           "ORDER BY streams DESC", (games_since,)),
                "signoffs": q("SELECT * FROM signoffs ORDER BY id"),
                # what each finished stream of the "past" window played, in order (the website's wrap
                # cards' "Played" line, Sen 2026-12-10)
                "played": q("SELECT g.session_id, g.game, g.started_at, g.ended_at FROM segments g "
                            "JOIN sessions s ON s.id=g.session_id WHERE s.ended_at IS NOT NULL AND s.started_at >= ? "
                            "AND g.game != '' ORDER BY g.started_at", (now - behind,)),
                # the newest finished streams with a VOD per game (the website's "Games": VODs of each game)
                # the website's stats strip (Sen 2026-12-10): every finished stream of the last 30 days,
                # and minutes per game over the same days (top game)
                "month": q("SELECT person_id, started_at, ended_at FROM sessions WHERE ended_at IS NOT NULL "
                           "AND started_at >= ?", (now - 30 * 86400,)),
                "month_games": q("SELECT person_id, game, SUM(COALESCE(ended_at, ?) - started_at) AS secs FROM segments "
                                 "WHERE started_at >= ? AND game != '' GROUP BY person_id, lower(game)",
                                 (now, now - 30 * 86400)),
                "game_vods": q("SELECT DISTINCT s.id, s.person_id, g.game, s.started_at, s.vod_url, s.title FROM segments g "
                               "JOIN sessions s ON s.id=g.session_id WHERE s.ended_at IS NOT NULL AND s.vod_url != '' "
                               "AND g.started_at >= ? AND g.game != '' ORDER BY s.started_at DESC", (games_since,)),
            }

    def rename_person(self, person_id: int, name: str) -> bool:
        """A new display name (from the website). False when another person already has it (names are
        unique, any case: the people_name index)."""
        with self._lock:
            try:
                self._db.execute("UPDATE people SET name=? WHERE id=?", (name, person_id))
            except sqlite3.IntegrityError:
                return False
            self._db.commit()
        return True

    def manual(self, group: Optional[str] = None, server: Optional[int] = None) -> List[Dict[str, Any]]:
        """The hand-set weekly times (/friend schedule) of the people ``server`` follows."""
        with self._lock:
            q = ("SELECT m.*, p.name, f.grp, f.hidden, p.main_platform FROM manual_schedule m "
                 "JOIN people p ON p.id=m.person_id " + _FOLLOWED + ("WHERE f.grp=?" if group else "") +
                 " ORDER BY m.weekday, m.minute")
            return [dict(r) for r in self._db.execute(q, (self._srv(server),) + ((group,) if group else ()))]

    # ── community calendar (flavrpromo/promo.py) ─────────────────────────

    def promo_add(self, **fields: Any) -> int:
        """A new community stream; returns its id, or 0 when that stream is already on (same platform +
        item_key: a duplicate merges into the first one)."""
        cols = ", ".join(fields)
        with self._lock:
            try:
                cur = self._db.execute(f"INSERT INTO promo({cols}) VALUES({', '.join('?' for _ in fields)})",
                                       tuple(fields.values()))
                self._db.commit()
                return int(cur.lastrowid)
            except sqlite3.IntegrityError:
                return 0

    def promo_update(self, pid: int, **fields: Any) -> bool:
        """Change one row. False when the change would make it a twin of another row (same item_key):
        the caller then drops this one (promo.Promo._tick)."""
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            try:
                self._db.execute(f"UPDATE promo SET {sets} WHERE id=?", (*fields.values(), pid))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def promo_get(self, pid: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            r = self._db.execute("SELECT * FROM promo WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None

    def promo_remove(self, pid: int) -> bool:
        with self._lock:
            n = self._db.execute("DELETE FROM promo WHERE id=?", (pid,)).rowcount
            self._db.commit()
        return n > 0

    def promo_for_message(self, message_id: str) -> List[Dict[str, Any]]:
        """Rows added from one Discord post (the Remove menu, and a deleted post)."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM promo WHERE post_message=? AND post_message != ''",
                                                      (str(message_id),))]

    def promo_between(self, a: float, b: float) -> List[Dict[str, Any]]:
        """Rows whose stream starts (or is planned) in [a, b): the community board's week."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM promo WHERE at >= ? AND at < ? ORDER BY at", (a, b))]

    def promo_active(self) -> List[Dict[str, Any]]:
        """Rows still changing (waiting, scheduled, live): the ones promo.Promo checks."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM promo WHERE state != 'past' ORDER BY at")]

    def promo_twin(self, platform: str, channel: str, at: float, window: float) -> Optional[Dict[str, Any]]:
        """A row for the same channel within ``window`` seconds of ``at`` (a channel link added twice, or
        a VOD link for a stream already added from its channel link)."""
        with self._lock:
            r = self._db.execute("SELECT * FROM promo WHERE platform=? AND lower(channel)=lower(?) AND channel != '' "
                                 "AND ABS(at - ?) < ? ORDER BY id LIMIT 1", (platform, channel, at, window)).fetchone()
        return dict(r) if r else None

    def promo_open_for(self, platform: str, channel: str) -> Optional[Dict[str, Any]]:
        """A channel's row that is still waiting or live (one at a time per channel)."""
        with self._lock:
            r = self._db.execute("SELECT * FROM promo WHERE platform=? AND lower(channel)=lower(?) AND channel != '' "
                                 "AND state IN ('waiting', 'live') ORDER BY id LIMIT 1", (platform, channel)).fetchone()
        return dict(r) if r else None

    def promo_added_since(self, author_id: str, since: float) -> int:
        """How many streams this Discord user's posts added since ``since`` (the weekly limit)."""
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM promo WHERE author_id=? AND added_at >= ?",
                                        (str(author_id), since)).fetchone()[0])

    # ── uploads (the reviews' "Also this week") ────────────────────────
    def add_upload(self, person_id: int, platform: str, video_id: str, kind: str, at: float, title: str = "",
                   url: str = "", thumb: str = "", length: float = 0) -> bool:
        """Remember one non-stream video (a second sighting updates it: a premiere's time can move).
        Returns True when it's new."""
        with self._lock:
            new = self._db.execute("SELECT 1 FROM uploads WHERE platform=? AND video_id=?", (platform, video_id)).fetchone() is None
            self._db.execute("INSERT INTO uploads(person_id, platform, video_id, kind, at, title, url, thumb, length) "
                             "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(platform, video_id) DO UPDATE SET kind=excluded.kind, "
                             "at=excluded.at, title=excluded.title, url=excluded.url, thumb=excluded.thumb, "
                             "length=excluded.length", (person_id, platform, video_id, kind, at, title, url, thumb, length))
            self._db.commit()
        return new

    def uploads_between(self, a: float, b: float) -> List[Dict[str, Any]]:
        """Non-stream videos published in [a, b), oldest first, with the person's name."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT u.*, p.name FROM uploads u JOIN people p ON p.id=u.person_id WHERE u.at >= ? AND u.at < ? "
                "ORDER BY u.at", (a, b))]

    def uploads_since(self, since: float, until: float) -> List[Dict[str, Any]]:
        """Every person's non-stream videos published in [since, until), newest first (the website's
        "Uploads" row, sitelink._videos). A premiere still waiting to play (at >= until) is left out:
        it shows as a planned stream instead."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM uploads WHERE at >= ? AND at < ? ORDER BY at DESC", (since, until))]

    def premiere_ids(self) -> set:
        """YouTube video ids the watcher saw as premieres (uploads kind "premiere"). The calendar
        (calendar.build_week) and the website push (sitelink._facts) mark a scheduled / live / finished
        stream with one of these ids as a PREMIERE (Sen 2026-12-10: premieres as their own kind)."""
        with self._lock:
            return {str(r[0]) for r in self._db.execute(
                "SELECT video_id FROM uploads WHERE platform='youtube' AND kind='premiere'")}

    # ── series (the website's "Series", flavrpromo/series.py; table notes at the top) ──
    def series_all(self) -> List[Dict[str, Any]]:
        """Every series row, oldest first, episodes as a list (sitelink._videos, the watcher's refresh)."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM series ORDER BY id")]
        for r in rows:
            r["episodes"] = _json_or(r.get("episodes"), [])
        return rows

    def series_get(self, key: str) -> Optional[Dict[str, Any]]:
        """One series by the website's id, or None."""
        with self._lock:
            r = self._db.execute("SELECT * FROM series WHERE key=?", (key,)).fetchone()
        if not r:
            return None
        out = dict(r)
        out["episodes"] = _json_or(out.get("episodes"), [])
        return out

    def series_count(self, person_id: int) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM series WHERE person_id=?", (person_id,)).fetchone()[0])

    def series_add(self, person_id: int, key: str, kind: str, title: str, blurb: str, playlist: str,
                   episodes: List[Dict[str, Any]], by: str = "", now: Optional[float] = None) -> bool:
        """A new series from the website (sitelink.EditApplier._series_add). False when that key is taken."""
        with self._lock:
            try:
                self._db.execute("INSERT INTO series(person_id, key, kind, title, blurb, playlist, episodes, state, "
                                 "added_by, added_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                                 (person_id, key, kind, title, blurb, playlist, json.dumps(episodes), "waiting",
                                  str(by), now or time.time()))
            except sqlite3.IntegrityError:
                return False
            self._db.commit()
        return True

    def series_update(self, key: str, **fields: Any) -> None:
        """Change one series (title, blurb, playlist, episodes (a list), state, note, fetched_at)."""
        if not fields:
            return
        if "episodes" in fields:
            fields["episodes"] = json.dumps(fields["episodes"])
        cols = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE series SET {cols} WHERE key=?", (*fields.values(), key))
            self._db.commit()

    def series_remove(self, key: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM series WHERE key=?", (key,))
            self._db.commit()

    def playthrough_vods(self, since: float) -> List[Dict[str, Any]]:
        """Finished streams with a VOD and the game(s) they played, since ``since``, oldest first:
        [{id, person_id, game, started_at, ended_at, vod_url, vod_thumb, thumb, title}] (one row per
        stream + game; series.playthroughs turns them into one series per person + game)."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT DISTINCT s.id, s.person_id, g.game, s.started_at, s.ended_at, s.vod_url, s.vod_thumb, "
                "s.thumb, s.title FROM segments g JOIN sessions s ON s.id=g.session_id "
                "WHERE s.ended_at IS NOT NULL AND s.vod_url != '' AND g.game != '' AND s.started_at >= ? "
                "ORDER BY s.started_at", (since,))]

    # ── activity (for the reviews' one-time deep check, owner 2026-11-20) ──────
    # kv "activity": {person id: [unix s, ...]} = when the FREE checks saw a video of theirs appear (each
    # YouTube channel's RSS feed: uploads, Shorts, premieres and finished streams alike). Kept ACTIVITY_DAYS.
    def note_activity(self, person_id: int, times: List[float], now: Optional[float] = None) -> None:
        """Remember when the free checks saw this person post something (flavrpromo/watcher.py)."""
        cutoff = (now or time.time()) - ACTIVITY_DAYS * 86400
        seen = self.get("activity", {}) or {}
        old = [float(t) for t in seen.get(str(person_id), [])]
        seen[str(person_id)] = sorted({t for t in old + [float(t) for t in times] if t >= cutoff})[-100:]
        self.put("activity", seen)

    def last_activity(self, person_id: int, a: float, b: float) -> float:
        """The newest sign that this person did something in [a, b) (unix s), 0 = none: a stream the
        watcher saw, a saved upload, or a feed sighting (note_activity). The reviews deep-check only
        people with one (Watcher.backfill)."""
        times = [float(t) for t in (self.get("activity", {}) or {}).get(str(person_id), []) if a <= float(t) < b]
        with self._lock:
            row = self._db.execute("SELECT MAX(COALESCE(last_seen, started_at)) AS t FROM sessions "
                                   "WHERE person_id=? AND started_at<? AND COALESCE(ended_at, last_seen, started_at)>=?",
                                   (person_id, b, a)).fetchone()
            up = self._db.execute("SELECT MAX(at) AS t FROM uploads WHERE person_id=? AND at>=? AND at<?",
                                  (person_id, a, b)).fetchone()
        times += [float(r["t"]) for r in (row, up) if r and r["t"] is not None]
        return max(times, default=0.0)

    # ── collabs (flavrpromo/collabs.py: found in titles, confirmed by the owner) ──
    def collab_add(self, person_id: int, at: float, partners: List[Dict[str, Any]], title: str = "",
                   state: str = "suggested", source: str = "auto", now: Optional[float] = None) -> int:
        """A new collab row (collabs.scan for a title with a mention, collabs.add for one marked by hand)."""
        with self._lock:
            # found = what the title itself named (auto rows); a hand-made row starts with none
            cur = self._db.execute("INSERT INTO collabs(person_id, at, title, partners, state, source, found_at, decided_at, found) "
                                   "VALUES(?,?,?,?,?,?,?,?,?)",
                                   (person_id, at, title, json.dumps(partners), state, source, now or time.time(),
                                    (now or time.time()) if state != "suggested" else None,
                                    json.dumps(partners if source == "auto" else [])))
            self._db.commit()
            return int(cur.lastrowid)

    def collab_update(self, cid: int, **fields: Any) -> None:
        """Change a collab row (state, partners, title, dm_sent, decided_at)."""
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE collabs SET {sets} WHERE id=?", (*_jsonable(fields).values(), cid))
            self._db.commit()

    def collab_get(self, cid: int) -> Optional[Dict[str, Any]]:
        """One collab row with the person's name, partners decoded; None when it's gone."""
        with self._lock:
            r = self._db.execute(_COLLAB + "WHERE c.id=?", (self._srv(None), cid)).fetchone()
        return _collab_row(r) if r else None

    def collab_near(self, person_id: int, at: float, window: float) -> Optional[Dict[str, Any]]:
        """This person's collab row closest to ``at`` within ``window`` seconds (the same stream)."""
        with self._lock:
            r = self._db.execute(_COLLAB + "WHERE c.person_id=? AND ABS(c.at - ?) < ? ORDER BY ABS(c.at - ?) LIMIT 1",
                                 (self._srv(None), person_id, at, window, at)).fetchone()
        return _collab_row(r) if r else None

    def collabs_between(self, a: float, b: float, state: Optional[str] = None) -> List[Dict[str, Any]]:
        """Collab rows whose stream starts in [a, b) (optionally one state), oldest first."""
        with self._lock:
            q = _COLLAB + "WHERE c.at >= ? AND c.at < ?" + (" AND c.state=?" if state else "") + " ORDER BY c.at"
            args = (self._srv(None), a, b)
            return [_collab_row(r) for r in self._db.execute(q, args + ((state,) if state else ()))]

    def collabs_in_link(self, link: int) -> List[Dict[str, Any]]:
        """The streams (collab rows) of one hand-made collab, oldest first."""
        with self._lock:
            return [_collab_row(r) for r in self._db.execute(
                _COLLAB + "WHERE c.link=? AND c.link != 0 ORDER BY c.at", (self._srv(None), link))]

    def link_add(self, tags: List[Dict[str, Any]], note: str = "", now: Optional[float] = None) -> int:
        """A new hand-made collab (collabs.link_streams); returns its id."""
        with self._lock:
            cur = self._db.execute("INSERT INTO collab_links(tags, note, created_at) VALUES(?,?,?)",
                                   (json.dumps(tags), note, now or time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def link_get(self, link: int) -> Optional[Dict[str, Any]]:
        """One hand-made collab, tags decoded; None when it's gone."""
        with self._lock:
            r = self._db.execute("SELECT * FROM collab_links WHERE id=?", (link,)).fetchone()
        if not r:
            return None
        d = dict(r)
        try:
            d["tags"] = list(json.loads(d.get("tags") or "[]"))
        except ValueError:
            d["tags"] = []
        return d

    def link_update(self, link: int, **fields: Any) -> None:
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            with self._lock:
                self._db.execute(f"UPDATE collab_links SET {sets} WHERE id=?", (*_jsonable(fields).values(), link))
                self._db.commit()

    def link_remove(self, link: int) -> None:
        """Forget a hand-made collab (its streams are let go first by collabs.delete_link)."""
        with self._lock:
            self._db.execute("DELETE FROM collab_links WHERE id=?", (link,))
            self._db.commit()

    def collab_remove(self, cid: int) -> bool:
        with self._lock:
            n = self._db.execute("DELETE FROM collabs WHERE id=?", (cid,)).rowcount
            self._db.commit()
        return n > 0


    # ── the two-container link (flavrpromo/link.py) ────────────────────
    def outbox_put(self, kind: str, payload: Dict[str, Any], now: Optional[float] = None) -> int:
        """Data side: queue one event for the Discord side."""
        with self._lock:
            cur = self._db.execute("INSERT INTO outbox(kind, payload, created_at) VALUES(?,?,?)",
                                   (kind, json.dumps(payload), now or time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def outbox_next(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Discord side: the oldest waiting events, payload decoded: [{id, kind, payload, created_at}]."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM outbox ORDER BY id LIMIT ?", (limit,))]
        for r in rows:
            try:
                r["payload"] = json.loads(r["payload"])
            except ValueError:
                r["payload"] = {}
        return rows

    def outbox_done(self, event_id: int) -> None:
        """Discord side: that event was handled (or given up on); forget it."""
        with self._lock:
            self._db.execute("DELETE FROM outbox WHERE id=?", (event_id,))
            self._db.commit()

    def job_put(self, kind: str, args: Dict[str, Any], now: Optional[float] = None) -> int:
        """Discord side: ask the Data side to do something; returns the job's id (``job_get`` for the answer)."""
        with self._lock:
            cur = self._db.execute("INSERT INTO jobs(kind, args, created_at) VALUES(?,?,?)",
                                   (kind, json.dumps(args), now or time.time()))
            self._db.commit()
            return int(cur.lastrowid)

    def job_claim(self) -> Optional[Dict[str, Any]]:
        """Data side: take the oldest job nobody started (it becomes "running"), args decoded; None = nothing to do."""
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE state='new' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            self._db.execute("UPDATE jobs SET state='running' WHERE id=?", (row["id"],))
            self._db.commit()
        d = dict(row)
        try:
            d["args"] = dict(json.loads(d["args"]))
        except (ValueError, TypeError):
            d["args"] = {}
        return d

    def job_finish(self, job_id: int, result: Any = None, error: str = "", now: Optional[float] = None) -> None:
        """Data side: the job's answer (``result``, anything JSON can hold) or why it failed (``error``)."""
        with self._lock:
            self._db.execute("UPDATE jobs SET state=?, result=?, error=?, done_at=? WHERE id=?",
                             ("failed" if error else "done", json.dumps(result), error, now or time.time(), job_id))
            self._db.commit()

    def job_get(self, job_id: int) -> Optional[Dict[str, Any]]:
        """One job with ``result`` decoded; None when it was cleared."""
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["result"] = json.loads(d["result"])
        except ValueError:
            d["result"] = None
        return d

    def job_drop(self, job_id: int) -> None:
        """Discord side: stop waiting for a job (it is removed if nobody started it yet)."""
        with self._lock:
            self._db.execute("DELETE FROM jobs WHERE id=? AND state='new'", (job_id,))
            self._db.commit()

    def job_clean(self, before: float, stuck_before: Optional[float] = None) -> None:
        """Data side: forget answered jobs older than ``before`` (unix s); jobs left "running" from before
        ``stuck_before`` (this container's start: whatever ran them is gone) are marked failed."""
        with self._lock:
            self._db.execute("DELETE FROM jobs WHERE state IN ('done', 'failed') AND created_at < ?", (before,))
            if stuck_before is not None:
                self._db.execute("UPDATE jobs SET state='failed', error='the data container restarted', done_at=? "
                                 "WHERE state='running' AND created_at < ?", (time.time(), stuck_before))
            self._db.commit()


def _collab_row(r: sqlite3.Row) -> Dict[str, Any]:
    """A collabs row as a dict with ``partners`` as a list (stored as JSON text)."""
    d = dict(r)
    for k in ("partners", "found"):             # JSON lists ("found" only exists once ADDED_COLUMNS ran)
        try:
            d[k] = list(json.loads(d.get(k) or "[]"))
        except ValueError:
            d[k] = []
    return d
