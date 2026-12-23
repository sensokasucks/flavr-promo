"""
The link between the two containers of the stack (owner 2026-12-03: "split it in three"; the third
part, the website link, is flavrpromo/sitelink.py and runs inside the Discord container).

PROMO_ROLE picks what one container does (flavrpromo/__main__.py):
  all      everything in one program, as before the split (the default, so a plain
           ``python -m flavrpromo`` and another group's single-container copy keep working)
  data     the go-live watcher: asks Twitch / YouTube / Kick who is live, keeps the master streamer
           list's streams, schedules, uploads and games up to date, fills in past streams. No Discord.
  discord  the Discord bot, the calendar boards and reviews, the settings pages, the community
           calendar and the nightly backup. Never runs the live checks.

Why split: either half can be updated or restarted without the other going down (a page change
doesn't drop the watcher's memory of who is live; a platform hiccup can't take the bot offline in
Discord), and a crash stays in one half.

How the halves talk: through the database they share (DATA_DIR on one volume; flavrpromo/store.py
opens it in WAL mode for this). No network ports between them.

  Data → Discord   EVENTS in the ``outbox`` table. Where the one-container bot calls the bot's
                   post_start / post_change / post_end and the calendar's on_scheduled directly, the
                   Data side writes a row (``EventWriter``) and the Discord side reads the rows
                   oldest first every POLL seconds and makes the same calls (``Dispatcher``).
  Data → Discord   STATE in kv "watcher_state": what the watcher has in memory (who is live where,
                   when each platform last answered, errors), written after every check
                   (``snapshot``). The Discord side's ``RemoteWatcher`` answers /live, /status and
                   "is the owner live" from it. kv "data_heartbeat" (every HEARTBEAT seconds) says
                   the Data container is alive; older than DATA_GONE = treated as "nobody known live".
  Discord → Data   JOBS in the ``jobs`` table: the calendar asks for a week to be filled in from the
                   platforms (Watcher.backfill) and waits for the answer (``Jobs.call`` /
                   ``JobWorker``).
  Discord → Data   SETTINGS the Data side re-reads: kv "youtube_deep_check" before every YouTube
                   check (``run_checks``), so /setup youtube-check works without a restart.

What stays double: both halves make their own platform clients (flavrpromo/platforms). The Discord
side needs them for things a person asks for on the spot (/schedule, the community calendar's links,
game look-ups); only the Data side runs the timed checks, so each channel is still checked once.

If the Discord container was off for a while, go-live events are waiting when it returns. A stream
that already ended by then is not announced late (STALE_START); one still live is.

Also here: ``python -m flavrpromo.link health``, the Data container's Docker health check
(docker-compose.yml), which the Discord container waits for before its first start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from .platforms.youtube import DEEP_CHECK
from .store import PLATFORMS, Store
from .watcher import Watcher

log = logging.getLogger("flavrpromo.link")

ROLES = ("all", "data", "discord")
POLL = 2.0                  # seconds between the Discord side's looks at the outbox
JOB_POLL = 1.0              # seconds between looks at the jobs table (both sides)
HEARTBEAT = 30.0            # seconds between the Data side's "I'm alive" marks
DATA_GONE = 150.0           # no mark for this long = the Data container is down (5 missed marks)
STALE_START = 15 * 60.0     # a go-live event older than this for a stream that already ended is not posted
BACKFILL_WAIT = 30 * 60.0   # how long the calendar waits for the Data side to fill a week in
JOB_KEEP = 24 * 3600.0      # answered jobs are forgotten after this
# what the Discord side itself writes on a stream's row while posting (flavrpromo/bot.py post_start /
# post_change): an event written before those were saved must not hide them
POST_FIELDS = ("post_channel", "post_message", "extra_posts", "host", "host_game")


class LinkError(Exception):
    """The other container didn't do what was asked (down, or the job failed). The text is for the log."""


def _plain(value: Any) -> Any:
    """``value`` as plain JSON data (what the outbox can hold); anything odd becomes its text."""
    return json.loads(json.dumps(value, default=str))


# ── Data side ────────────────────────────────────────────────────────────

class EventWriter:
    """The Data side's stand-in for the bot: flavrpromo/__main__.py gives its four methods to the
    Watcher as on_start / on_change / on_end / on_scheduled. Each queues one outbox row."""

    def __init__(self, store: Store, clock: Callable[[], float] = time.time):
        self.store, self.clock = store, clock

    def _put(self, kind: str, payload: Dict[str, Any]) -> None:
        self.store.outbox_put(kind, _plain(payload), now=self.clock())

    async def on_start(self, person: Dict[str, Any], session: Dict[str, Any], live_on: Dict[str, Any]) -> Tuple[str, str]:
        self._put("start", {"person": person, "session": session, "live_on": live_on})
        return "", ""               # the Discord side saves where it posted (Dispatcher._start)

    async def on_change(self, person: Dict[str, Any], session: Dict[str, Any], live_on: Dict[str, Any]) -> None:
        self._put("change", {"person": person, "session": session, "live_on": live_on})

    async def on_end(self, person: Dict[str, Any], session: Dict[str, Any]) -> None:
        self._put("end", {"person": person, "session": session})

    async def on_scheduled(self, person: Dict[str, Any], item: Dict[str, Any]) -> None:
        self._put("scheduled", {"person": person, "item": item})


def snapshot(store: Store, watcher: Watcher) -> None:
    """Write what the watcher has in memory to kv "watcher_state" for the Discord side's RemoteWatcher:
    seen (platform → channel id → live info), last_check and errors per platform, last_filled, and
    YouTube's waiting rooms (/schedule reads them). Called after every check and every backfill."""
    yt = watcher.checkers.get("youtube")
    store.put("watcher_state", _plain({
        "at": watcher.clock(), "seen": watcher.seen, "last_check": watcher.last_check,
        "errors": watcher.errors, "last_filled": watcher.last_filled,
        "upcoming": getattr(yt, "upcoming", {}) or {}}))


async def run_checks(store: Store, watcher: Watcher, platform: str) -> None:
    """The Data side's check loop for one platform (in place of Watcher.run_platform): the same check
    every ``watcher.every[platform]`` seconds, plus the state written out after each, and the YouTube
    deep-check setting re-read first (the Discord side's /setup youtube-check saves it). A failed round (e.g.
    "database is locked" while the other container writes) is logged and the loop goes on (helper scan
    2026-12-17: one error used to stop this platform's checks until a restart)."""
    while True:
        try:
            if platform == "youtube" and platform in watcher.checkers:
                watcher.checkers[platform].search_every = DEEP_CHECK.get(str(store.get("youtube_deep_check") or "off"), 0.0)
            await watcher.check(platform)
            snapshot(store, watcher)
        except Exception:
            log.exception("%s check round failed; trying again next round", platform.title())
        await asyncio.sleep(watcher.every.get(platform, 300))


async def heartbeat(store: Store, clock: Callable[[], float] = time.time) -> None:
    """The Data side's "I'm alive" mark, kv "data_heartbeat" (unix s), every HEARTBEAT seconds."""
    while True:
        try:
            store.put("data_heartbeat", clock())
        except Exception:                   # a busy database: the next beat tries again (the health check allows 2.5 min)
            log.exception("heartbeat failed")
        await asyncio.sleep(HEARTBEAT)


class JobWorker:
    """The Data side's end of the jobs table. ``handlers``: kind → async function called with the
    job's args as keywords; what it returns is the answer (must be JSON data)."""

    def __init__(self, store: Store, handlers: Dict[str, Callable[..., Awaitable[Any]]],
                 clock: Callable[[], float] = time.time):
        self.store, self.handlers, self.clock = store, handlers, clock

    async def once(self) -> bool:
        """Do one waiting job; False when there was none."""
        job = self.store.job_claim()
        if not job:
            return False
        handler = self.handlers.get(job["kind"])
        try:
            if handler is None:
                raise LinkError(f"unknown job kind {job['kind']!r} (the two containers run different versions?)")
            self.store.job_finish(job["id"], result=_plain(await handler(**job["args"])), now=self.clock())
        except Exception as e:
            log.exception("job %s (%s) failed", job["id"], job["kind"])
            self.store.job_finish(job["id"], error=f"{type(e).__name__}: {e}", now=self.clock())
        return True

    async def run(self) -> None:
        start = self.clock()
        cleaned = 0.0
        while True:
            try:
                if self.clock() - cleaned > 3600:       # hourly: forget old answers, fail what a dead run left behind
                    self.store.job_clean(self.clock() - JOB_KEEP, stuck_before=start)
                    cleaned = self.clock()
                if await self.once():
                    continue
            except Exception:                       # e.g. "database is locked": log, wait, go on (helper scan 2026-12-17)
                log.exception("jobs round failed; trying again")
            await asyncio.sleep(JOB_POLL)


# ── Discord side ─────────────────────────────────────────────────────────

class Jobs:
    """The Discord side's end of the jobs table."""

    def __init__(self, store: Store, clock: Callable[[], float] = time.time):
        self.store, self.clock = store, clock

    async def call(self, kind: str, args: Dict[str, Any], timeout: float = 60.0) -> Any:
        """Ask the Data side for ``kind`` and wait up to ``timeout`` seconds for its answer.
        LinkError when it failed there or nothing answered in time (the Data container is down)."""
        job_id = self.store.job_put(kind, args, now=self.clock())
        waited = 0.0
        while waited <= timeout:
            row = self.store.job_get(job_id)
            if row is None:
                raise LinkError(f"job {kind} disappeared")
            if row["state"] == "done":
                return row["result"]
            if row["state"] == "failed":
                raise LinkError(f"{kind} failed in the data container: {row['error']}")
            await asyncio.sleep(JOB_POLL)
            waited += JOB_POLL
        self.store.job_drop(job_id)
        raise LinkError(f"the data container didn't answer {kind} in {int(timeout)} s (is it running?)")


class RemoteWatcher(Watcher):
    """The Discord side's Watcher: the same reading methods (live_on, owner_live, status, schedule),
    answered from what the Data side last wrote (``snapshot``) instead of from its own checks. It
    never checks a platform itself. ``checkers``: the Discord side's own platform clients, used by
    ``schedule`` (Twitch's schedule is asked on the spot) and for which platforms have keys.

    The four attributes the base class keeps in memory (seen, last_check, errors, last_filled) are
    read-only views of the snapshot here; the base class's writes to them are ignored."""

    FRESH = 2.0             # seconds one read of the snapshot is reused (a command reads it many times)

    def __init__(self, store: Store, checkers: Dict[str, Any], jobs: Jobs, clock: Callable[[], float] = time.time):
        self._snap_at, self._snap_data = 0.0, {}
        self.jobs = jobs
        super().__init__(store, checkers, every={}, clock=clock)

    def data_age(self) -> Optional[float]:
        """Seconds since the Data container last said it was alive; None = it never has."""
        beat = self.store.get("data_heartbeat")
        return None if not beat else max(0.0, self.clock() - float(beat))

    def data_alive(self) -> bool:
        age = self.data_age()
        return age is not None and age < DATA_GONE

    def _snap(self) -> Dict[str, Any]:
        now = time.monotonic()
        if now - self._snap_at > self.FRESH or not self._snap_at:
            data = dict(self.store.get("watcher_state") or {})
            if not self.data_alive():
                # nobody is checking: better "nobody known live" than a stream shown live for hours
                data = {**data, "seen": {}}
            yt = self.checkers.get("youtube")
            if yt is not None:
                yt.upcoming = data.get("upcoming") or {}     # Watcher.schedule reads the waiting rooms from here
            self._snap_at, self._snap_data = now, data
        return self._snap_data

    @property
    def seen(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        got = self._snap().get("seen") or {}
        return {p: dict(got.get(p) or {}) for p in PLATFORMS}

    @seen.setter
    def seen(self, value: Any) -> None:
        pass

    @property
    def last_check(self) -> Dict[str, float]:
        return {k: float(v) for k, v in (self._snap().get("last_check") or {}).items()}

    @last_check.setter
    def last_check(self, value: Any) -> None:
        pass

    @property
    def errors(self) -> Dict[str, str]:
        return dict(self._snap().get("errors") or {})

    @errors.setter
    def errors(self, value: Any) -> None:
        pass

    @property
    def last_filled(self) -> int:
        return int(self._snap().get("last_filled") or 0)

    @last_filled.setter
    def last_filled(self, value: Any) -> None:
        pass

    def status(self) -> Dict[str, Any]:
        """Watcher.status plus "data": is the Data container alive, and how long since it said so
        (flavrpromo/bot.py /status shows a warning line when it isn't)."""
        out = super().status()
        out["data"] = {"alive": self.data_alive(), "age": self.data_age()}
        return out

    async def schedule(self, person: Dict[str, Any]) -> List[Dict[str, Any]]:
        self._snap()                    # puts YouTube's waiting rooms where the base class looks for them
        return await super().schedule(person)

    async def backfill(self, start: float, end: float, everyone: bool = False) -> int:
        """The calendar's "fill this week in from the platforms" (CalendarPoster.ensure_backfill), done by
        the Data side. Raises LinkError when it can't be (the caller logs it and carries on)."""
        self._snap_at = 0.0             # last_filled changes with it: read the state again afterwards
        added = await self.jobs.call("backfill", {"start": start, "end": end, "everyone": bool(everyone)},
                                     timeout=BACKFILL_WAIT)
        self._snap_at = 0.0
        return int(added or 0)

    async def check(self, platform: str) -> None:           # the timed checks belong to the Data side
        raise LinkError("the Discord container doesn't run platform checks")


class Dispatcher:
    """The Discord side's reader of the outbox. The four handlers are the same calls
    flavrpromo/__main__.py gives the Watcher when the bot is one container:
      on_start(person, session, live_on) -> (channel id, message id)   post the go-live card
      on_change(person, session, live_on)                               edit it
      on_end(person, session)                                           "was live"
      on_scheduled(person, item)                                        a new upcoming stream
    Events are handled one at a time, oldest first, so a card is posted before it is edited. An event
    whose handler fails is logged and dropped (the same as a failed post in the one-container bot);
    it is never retried forever."""

    def __init__(self, store: Store, on_start: Callable[..., Awaitable[Tuple[str, str]]],
                 on_change: Callable[..., Awaitable[None]], on_end: Callable[..., Awaitable[None]],
                 on_scheduled: Callable[..., Awaitable[None]], clock: Callable[[], float] = time.time):
        self.store, self.clock = store, clock
        self.on_start, self.on_change, self.on_end, self.on_scheduled = on_start, on_change, on_end, on_scheduled

    def _session(self, sent: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The event's stream as the Data side saw it, with the post ids / host as the database has
        them NOW (POST_FIELDS). None when the stream's row is gone (merged into another, person removed)."""
        row = self.store.session(int(sent.get("id") or 0))
        if row is None:
            return None
        return {**sent, **{k: row[k] for k in POST_FIELDS if k in row}}

    async def handle(self, event: Dict[str, Any]) -> str:
        """Handle one outbox row; returns what was done ("posted" / "edited" / "ended" / "scheduled" /
        "skipped: why"), for the log and the tests."""
        kind, p = event["kind"], event["payload"]
        if kind == "scheduled":
            await self.on_scheduled(p["person"], p["item"])
            return "scheduled"
        session = self._session(p.get("session") or {})
        if session is None:
            return "skipped: that stream is gone"
        if kind == "start":
            row = self.store.session(int(session["id"])) or {}
            if row.get("ended_at") is not None and self.clock() - float(event["created_at"]) > STALE_START:
                return "skipped: it ended while the Discord container was off"
            channel, message = await self.on_start(p["person"], session, p.get("live_on") or {})
            if message:
                self.store.update_session(int(session["id"]), post_channel=str(channel), post_message=str(message))
            return "posted"
        if kind == "change":
            await self.on_change(p["person"], session, p.get("live_on") or {})
            return "edited"
        if kind == "end":
            await self.on_end(p["person"], session)
            return "ended"
        return f"skipped: unknown event kind {kind!r} (the two containers run different versions?)"

    async def once(self) -> int:
        """Handle everything waiting; returns how many events that was."""
        done = 0
        while True:
            events = self.store.outbox_next()
            if not events:
                return done
            for event in events:
                try:
                    what = await self.handle(event)
                    if what.startswith("skipped"):
                        log.info("event %s (%s) %s", event["id"], event["kind"], what)
                except Exception:
                    log.exception("event %s (%s) failed", event["id"], event["kind"])
                finally:
                    self.store.outbox_done(event["id"])
                done += 1

    async def run(self) -> None:
        """Background task of the Discord container (flavrpromo/__main__.py). One failed look at the outbox
        (e.g. "database is locked") is logged and tried again; before the helper scan of 2026-12-17 it ended
        this task and no go-live card was posted again until a restart."""
        while True:
            try:
                await self.once()
            except Exception:
                log.exception("outbox round failed; trying again")
            await asyncio.sleep(POLL)


def watch_tasks(tasks: List["asyncio.Task[Any]"], tell: Callable[[str], Awaitable[None]]) -> None:
    """Never let a background task die quietly (helper scan 2026-12-17). Called by flavrpromo/__main__.py for
    the Discord container's tasks (calendar, community, website, events ...): when one ends with an error,
    it is logged and the owner gets a DM (``tell`` = bot.dm_owner) saying which part stopped and that a
    restart of the stack brings it back. The loops themselves catch their own round errors; this is for
    anything that still gets through. Cancelled tasks (a normal shutdown) say nothing."""

    def done(task: "asyncio.Task[Any]") -> None:
        if task.cancelled() or task.exception() is None:
            return
        err = task.exception()
        log.error("The %s task stopped: %r", task.get_name(), err)

        async def dm() -> None:
            try:
                await tell(f"⚠️ FlaVR Promo's **{task.get_name()}** part stopped after an error "
                           f"({type(err).__name__}). Restart the stack in Portainer to bring it back; "
                           "the log has the details.")
            except Exception:
                log.exception("couldn't DM the owner about the stopped %s task", task.get_name())

        try:
            asyncio.get_running_loop().create_task(dm())
        except RuntimeError:                # the loop is closing: the log line is all we can do
            pass

    for t in tasks:
        t.add_done_callback(done)


# ── start-up and health ──────────────────────────────────────────────────

def data_beat(db_path: Path | str) -> Optional[float]:
    """When the Data container last marked itself alive (unix s), read straight from the database
    file without opening it the normal way (no tables made, nothing changed). None = no database yet,
    no mark yet, or the file is busy being set up."""
    if not Path(db_path).is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
        try:
            row = con.execute("SELECT value FROM kv WHERE key='data_heartbeat'").fetchone()
        finally:
            con.close()
        return float(json.loads(row[0])) if row else None
    except (sqlite3.Error, ValueError, TypeError):
        return None


# ── a restore from the Backups page (flavrpromo/backup.py) ───────────────
# The Discord container has the page, the backup folder and the passphrase, so it unpacks (at its own
# start-up, backup.restore_pending). The Data container only has to let go of the database and come
# back on the restored one. No table can carry this (the database itself is what gets swapped), so the
# signal is the note files in DATA_DIR, which both containers see.

async def restore_watch(data_dir: Path | str, every: float = 3.0) -> None:
    """The Data container's look-out (a task in flavrpromo/__main__.py run_data): returns when a restore
    is asked for or has just happened, which ends the container so Docker restarts it. ``every``:
    seconds between looks. Also catches a restore it slept through (the result's time changed)."""
    from .backup import restore_result, restore_waiting
    seen = restore_result(data_dir).get("at")
    while True:
        if restore_waiting(data_dir) or restore_result(data_dir).get("at") != seen:
            return
        await asyncio.sleep(every)


async def wait_for_restore(data_dir: Path | str, every: float = 2.0) -> None:
    """The Data container's first step at start-up: wait while a restore is asked for or going on, so
    it never opens a database that is about to be moved aside. It waits as long as it takes (the
    Discord container does the unpack when it starts; if that one is stopped, start it)."""
    from .backup import restore_waiting
    waited = 0.0
    while restore_waiting(data_dir):
        if waited % 30 == 0:
            log.info("A backup is being restored by the flavr-promo container; waiting for it to finish...")
        await asyncio.sleep(every)
        waited += every

async def wait_for_data(db_path: Path | str, patience: float = 180.0) -> bool:
    """The Discord container's first step: wait until the Data container is up (it makes and updates
    the database, so the two don't both try to on a fresh start or right after an update). True when it
    is; False after ``patience`` seconds, and the bot then starts anyway (commands and pages work; nobody
    shows as live until the Data container runs)."""
    waited = 0.0
    while waited < patience:
        beat = data_beat(db_path)
        if beat is not None and time.time() - beat < DATA_GONE:
            return True
        if waited % 30 == 0:
            log.info("Waiting for the data container (flavr-promo-data) to come up...")
        await asyncio.sleep(5)
        waited += 5
    log.warning("The data container hasn't come up in %d s. Starting without it: nobody will show as live "
                "until it runs (Portainer: Containers → flavr-promo-data).", int(patience))
    return False


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m flavrpromo.link health``: exit 0 when the Data container marked itself alive in the
    last DATA_GONE seconds, else 1 (docker-compose.yml's health check for flavr-promo-data)."""
    from . import config
    from .backup import DB_NAME         # the database's file name, without importing the whole bot
    args = sys.argv[1:] if argv is None else argv
    if args[:1] != ["health"]:
        print("usage: python -m flavrpromo.link health", file=sys.stderr)
        return 2
    beat = data_beat(Path(config.load().data_dir) / DB_NAME)
    return 0 if beat is not None and time.time() - beat < DATA_GONE else 1


if __name__ == "__main__":
    sys.exit(main())
