"""
Start FlaVR Promo: ``python -m flavrpromo`` (the Docker image's command).

Builds, in order: settings (environment), the database (copied once from FlaVR Bot's on the first
start, flavrpromo/import_old.py; changed to the master list with a safety copy, flavrpromo/store.py), the web server (calendar pages, /live.json), the owner's DMs, the
go-live watcher with its platform checkers, the Discord client, the weekly calendar (its posts and
its pages), the community calendar (flavrpromo/promo.py, streams members add from their posts) and
the nightly backup (flavrpromo/backup.py), and runs them all on one event loop until the container stops.

PROMO_ROLE (flavrpromo/link.py) splits that over two containers: "data" builds only the watcher half
(``run_data``), "discord" everything else with a watcher that reads the Data container's answers;
"all" (the default) is everything in one program.

Split from FlaVR Bot on 2026-11-20: Stream Core, Wake-on-LAN, server care and the after-stream recap
stay there; everything about other people's streams, the calendar and the reports lives here.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from zoneinfo import ZoneInfo
from pathlib import Path

import aiohttp
import discord

from . import article_editor, backup_page, card_page, collab_page, command_forms, config, groups, guard, host_picker, hosts, link, settings_page, sitelink, tall_page
from .backup import Backups, restore_pending
from .bot import PromoBot
from .calendar_post import CalendarPoster
from .import_old import maybe_import
from .gameinfo import GameInfo
from .pings import Pinger
from .promo import Promo
from .platforms.kick import Kick
from .platforms.twitch import Twitch
from .platforms.youtube import DEEP_CHECK, YouTube
from . import host_webhooks
from .render import ImageCache, Screenshotter
from .server import Server
from .store import Store
from .watcher import Watcher
from .web import add_routes

log = logging.getLogger("flavrpromo")
DB_NAME = "flavr_promo.db"          # in DATA_DIR (/data in Docker, a named volume)



def _invite_lookup(bot: discord.Client):
    """The fan Discord card's invite look-up for sitelink.SiteLink (website feature "fancard", Sen 2026-12-16):
    Discord's public invite look-up with counts (discord.py fetch_invite, the official API, through the bot's own
    client and its rate-limit handling). Returns {"name", "members", "online", "icon_url"}, or None when Discord
    says the invite doesn't exist or expired (the website then hides the card)."""
    async def lookup(code: str):
        try:
            inv = await bot.fetch_invite(code, with_counts=True)
        except discord.NotFound:
            return None
        g = inv.guild
        icon = getattr(g, "icon", None)
        return {"name": getattr(g, "name", "") or "", "members": inv.approximate_member_count or 0,
                "online": inv.approximate_presence_count or 0,
                "icon_url": str(icon.with_size(128).url) if icon is not None else ""}
    return lookup

async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = config.load()
    role = s.role                       # PROMO_ROLE: "all" (one container), "data" or "discord" (flavrpromo/link.py)
    does_data, does_discord = role in ("all", "data"), role in ("all", "discord")
    for p in config.problems(s):
        log.error("%s", p)
    if does_discord and (not s.discord_token or not s.owner_id):
        return 2                # nothing works without these; the log says what to set
    log.info("Starting as %s", {"all": "one container (watcher + Discord)", "data": "the DATA container (watcher, no Discord)",
                                "discord": "the DISCORD container (bot + pages, no platform checks)"}[role])
    db_path = Path(s.data_dir) / DB_NAME
    if does_discord:
        # A restore asked for on the Backups page (flavrpromo/backup_page.py): done here, before anything
        # has the database open. This half does it because it has the page, the backup folder and the
        # passphrase. The outcome is shown on that page; a failed one leaves the data as it was.
        restored = restore_pending(s.data_dir, s.backup_dir, s.backup_passphrase)
        if restored:
            if restored.get("ok"):
                log.info("Restored the backup %s (what was here before is in %s)", restored.get("file"), restored.get("aside"))
            else:
                log.error("The restore of %s failed, starting on the data that was here: %s", restored.get("file"), restored.get("error"))
    else:
        # the Data container stays off the database while the Discord one swaps it (link.restore_watch
        # is what made this container restart)
        await link.wait_for_restore(s.data_dir)
    if does_data:
        try:
            maybe_import(db_path, Path(s.import_dir))     # first start only: FlaVR Bot's calendar data
        except Exception:
            log.exception("Couldn't copy FlaVR Bot's data; starting with an empty calendar")
    else:
        # the Data container makes and updates the database; don't race it on a fresh start or an update
        await link.wait_for_data(db_path)
    # GUILD_ID is the HOME server: everyone followed so far belongs to it (the master list, flavrpromo/store.py)
    store = Store(db_path, home_server=s.guild_id)
    if store.safety_copy:
        log.info("Changed the database to the master list (one streamer list, followed per server). "
                 "A copy from before the change is at %s", store.safety_copy)
    if s.test_mode and store.rehome(s.guild_id):
        # the test stack (docs/TEST_STACK.md): a copy of the live bot's data names the live server as
        # home; the test bot lives in its own server, which takes over everything home followed
        log.info("Test stack: the copied data now belongs to the test server %s", s.guild_id)
    else:
        settle_home(store, s)
    groups.init(store)                      # custom groups (/group add) live in this database
    if does_data:
        folded = store.merge_overlaps()         # streams counted twice by an older version (or a long outage)
        if folded:
            log.info("Merged %d stream(s) that had been counted twice", folded)

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
        # Platform clients. With two containers each has its own: only the Data side runs the timed
        # checks; the Discord side uses them for what a person asks for on the spot (/schedule, the
        # community calendar's links, game look-ups).
        checkers = {
            "twitch": Twitch(http, s.twitch_client_id, s.twitch_client_secret),
            "youtube": YouTube(http, s.youtube_api_key),
            "kick": Kick(http, s.kick_client_id, s.kick_client_secret),
        }
        # Kick VODs (KICK_VODS, unofficial list: flavrpromo/platforms/kick.py)
        checkers["kick"].vods_on = s.kick_vods
        checkers["kick"].vod_min_sec = s.kick_vod_min_min * 60.0
        # the YouTube deep check (/setup youtube-check; off unless the owner picked daily / 48h / weekly)
        checkers["youtube"].search_every = DEEP_CHECK.get(str(store.get("youtube_deep_check") or "off"), 0.0)
        every = {"twitch": s.twitch_every, "youtube": s.youtube_every, "kick": s.kick_every}
        # game genres / summary / store link from IGDB with the Twitch keys (flavrpromo/gameinfo.py). It
        # keeps what it learned in the database, so with two containers each one's GameInfo shares it.
        game_info = GameInfo(store, checkers["twitch"])
        if role == "data":
            return await run_data(s, store, checkers, every, game_info)

        if role == "all":
            watcher = Watcher(store, checkers, every)
            watcher.end_grace = s.end_grace_min * 60.0      # END_GRACE_MIN: offline this long = ended
        else:
            # the Discord container: the watcher's answers come from what the Data container wrote
            watcher = link.RemoteWatcher(store, checkers, link.Jobs(store))
        server = Server(store)
        server.link_key, server.data_dir = s.link_key, s.data_dir       # /export for the test stack (LINK_KEY)
        server.owner_live = watcher.owner_live
        # the door check of the pages (flavrpromo/guard.py): PAGE_HOSTS + WEB_ADDRESS, SETTINGS_PASSWORD
        server.page_hosts = guard.hosts_from(s.web_address, s.page_hosts)
        server.settings_password = s.settings_password
        bot: PromoBot

        async def send(text: str) -> None:
            await bot.dm_owner(text)

        # quiet hours don't apply while the watcher sees the owner live (owner_live True)
        pinger = Pinger(store, send, tz=s.timezone, quiet=s.quiet_hours, live=lambda: watcher.owner_live() is True)
        pinger.load_quiet()         # quiet hours changed with /pings quiet win over QUIET_HOURS
        bot = PromoBot(s, store, pinger, watcher)
        # the nightly pack-up of DATA_DIR into BACKUP_DIR (flavrpromo/backup.py); a failed one DMs the owner
        # directly (not through the pings switches or quiet hours: a missing backup should be heard of)
        backups = Backups(store, s.data_dir, s.backup_dir, s.backup_passphrase, keep=s.backup_keep,
                          hour=s.backup_hour, tz=s.timezone, notify=send)
        # the page's Restore button stops the bot this way; Docker ("restart: unless-stopped") starts it
        # again and the restore runs at the top of main()
        backups.restart = bot.close
        if s.test_mode:
            backups.live_url, backups.link_key = s.live_url, s.link_key     # "Copy from the live bot"
        if not s.backup_passphrase:
            log.warning("BACKUP_PASSPHRASE is empty: backups are not locked and leave out the stack's settings "
                        "(tokens, keys). Set it to get a backup a new machine can be rebuilt from (docs/BACKUP.md).")
        shooter = Screenshotter(s.chromium_path)
        images = ImageCache(Path(s.data_dir) / "cache" / "img", http)
        poster = CalendarPoster(store, bot, images, shooter,
                                tz=s.timezone, preview_hour=s.calendar_preview_hour,
                                ping=lambda: pinger.switches().get("calendar", False), quiet=pinger.quiet_now,
                                hold=lambda text: pinger.ping("calendar", text), backfill=watcher.backfill,
                                share_on=lambda: pinger.switches().get("share", False),
                                collab_on=lambda: pinger.switches().get("collab", False))
        bot.calendar = poster

        def other_poster() -> CalendarPoster:
            # The calendar of another server the bot serves (bot.adopt makes one per server and runs it
            # "as" that server, flavrpromo/store.py as_server). Same pictures and time zone; none of
            # the owner's DMs (calendar changes, share text, collab questions): those are home's.
            other = CalendarPoster(store, bot, images, shooter, tz=s.timezone,
                                   preview_hour=s.calendar_preview_hour, backfill=watcher.backfill)
            other.web_url, other.http, other.game_info = poster.web_url, http, game_info
            return other
        bot.poster_factory = other_poster
        # go-live cards posted as the host (flavrpromo/host_webhooks.py): one channel webhook per host,
        # WebP faces drawn to PNG avatars with the same Chromium; kv hosts_webhook (settings page, Hosts)
        bot.host_hooks = host_webhooks.HostWebhooks(bot, store, shooter)
        # community calendar (flavrpromo/promo.py): streams members add from their posts, followed with the
        # same platform clients; settings PROMO_WEEKLY_LIMIT, PROMO_WAIT_HOURS
        bot.promo = Promo(store, checkers, ZoneInfo(s.timezone), weekly_limit=s.promo_weekly_limit,
                          wait_hours=s.promo_wait_hours, poke=poster.poke)
        poster.web_url = s.web_address or web_address(s.listen_port)    # the X Article link in share DMs
        server.extra_routes.append(lambda app: add_routes(app, poster))
        # Colette and Clark (flavrpromo/hosts.py): their pictures in DATA_DIR/hosts, and the review
        # line picker page /hosts/pick on the same web server (flavrpromo/host_picker.py)
        hosts.init(Path(s.data_dir) / "hosts")
        # KoboldCpp's extra lines on the picker page (flavrpromo/kobold.py): KOBOLD_URL / KOBOLD_KEY, unless
        # the settings page (/settings, flavrpromo/settings_page.py) saved its own; also loads edited host lines
        poster.http = http
        poster.kobold_env = {"url": s.kobold_url, "key": s.kobold_key}
        settings_page.apply(poster)
        server.extra_routes.append(lambda app: settings_page.add_routes(app, poster))
        # the other settings pages (same look, linked at the top of each): character cards for KoboldCpp
        # (flavrpromo/card_page.py), the article editor (article_editor.py) and a form for every slash
        # command (command_forms.py, runs them as the owner through poster.discord = the bot)
        server.extra_routes.append(lambda app: card_page.add_routes(app, poster))
        server.extra_routes.append(lambda app: article_editor.add_routes(app, poster))
        server.extra_routes.append(lambda app: tall_page.add_routes(app, poster))     # tall picture builder
        server.extra_routes.append(lambda app: command_forms.add_routes(app, poster))
        server.extra_routes.append(lambda app: collab_page.add_routes(app, poster))   # /settings/collabs
        server.extra_routes.append(lambda app: backup_page.add_routes(app, backups))  # /settings/backup
        bot.game_info = game_info
        poster.game_info = bot.game_info             # the tall picture builder's game picker (tall_page.py, recipes.py)
        server.extra_routes.append(lambda app: host_picker.add_routes(app, poster))

        # go-live posts first, then a nudge so the calendar redraws within seconds
        async def on_start(person, session, live_on):
            out = await bot.post_start(person, session, live_on)
            poster.poke()
            return out

        async def on_end(person, session):
            await bot.post_end(person, session)
            poster.poke()

        await server.start(s.listen_host, s.listen_port)

        async def after_ready(job):
            await bot.ready_event.wait()        # posts need the Discord channels loaded
            await job()

        async def fill_in() -> None:
            # the bot only knows streams it saw live: fill last week and this week from the platforms
            # (after the first checks have found everyone's channel ids)
            await asyncio.sleep(120)
            for off in (-1, 0):
                await poster.ensure_backfill(poster.week_of(off), force=True)

        tasks = [asyncio.create_task(pinger.run(), name="pings"),
                 asyncio.create_task(after_ready(fill_in), name="backfill"),
                 asyncio.create_task(after_ready(poster.run), name="calendar"),
                 asyncio.create_task(after_ready(bot.promo.run), name="community"),
                 asyncio.create_task(after_ready(backups.run), name="backups")]      # after ready: a failure DMs the owner
        # the website link (flavrpromo/sitelink.py, docs/SITE_LINK.md): off while SITE_URL / SITE_SYNC_KEY are empty
        if sitelink.SiteLink.on(s):
            # copies of the website's pictures live in DATA_DIR/site_pictures, the 6-hourly change archive
            # zips in DATA_DIR/site_archive (flavrpromo/archive.py); both packed by the nightly backup
            # (site_auto is not: made again from the platforms and the calendar, backup.SKIP_DIRS)
            from .archive import SiteArchive
            # automatic pictures (Sen 2026-12-10): avatars, stream thumbnails, wrap pictures and the week
            # boards in DATA_DIR/site_auto, fetched with the calendar's picture cache, boards drawn by its poster
            site = sitelink.SiteLink(s, store, sitelink.EditApplier(store, s.owner_id, bot.may_manage),
                                     copies=sitelink.PictureCopies(Path(s.data_dir) / "site_pictures"),
                                     archive=SiteArchive(Path(s.data_dir) / "site_archive"),
                                     auto=sitelink.AutoPictures(Path(s.data_dir) / "site_auto"),
                                     images=images, boards=poster,
                                     game_info=game_info, invite_lookup=_invite_lookup(bot))
            tasks.append(asyncio.create_task(after_ready(site.run), name="website"))
        elif s.site_url or s.site_sync_key:
            log.warning("Website link off: SITE_URL and SITE_SYNC_KEY both need a value (docs/SITE_LINK.md).")
        # The test stack leaves the platforms alone unless TEST_CHECKS is on: its data is a copy of the
        # live bot's, and checking everyone twice would spend the YouTube quota twice (docs/TEST_STACK.md)
        checks_on = not s.test_mode or s.test_checks
        if not checks_on:
            log.info("Test stack: platform checks are off (TEST_CHECKS=1 turns them on). Use the Backups page's "
                     "\"Copy from the live bot\" for data and /test replay for go-live cards.")
        if role == "all":
            # one container: the watcher calls the bot directly
            watcher.guess_game = game_info.guess     # YouTube titles → game (games.py detect_how "igdb")
            watcher.on_start = on_start
            watcher.on_change = bot.post_change
            watcher.on_end = on_end
            watcher.on_scheduled = bot.on_scheduled

            async def watch(platform: str) -> None:
                await bot.ready_event.wait()        # posts need the Discord channels loaded
                await watcher.run_platform(platform)

            if checks_on:
                tasks.append(asyncio.create_task(after_ready(watcher.run_schedules), name="schedules"))
            if checks_on and s.kick_vods:
                tasks.append(asyncio.create_task(watcher.run_kick_vods(s.kick_vods_every_h), name="kick-vods"))
            for platform, checker in checkers.items():
                if not checks_on:
                    continue
                if checker.ready:
                    tasks.append(asyncio.create_task(watch(platform), name=f"watch-{platform}"))
                else:
                    log.info("%s watcher off: its keys aren't set (.env.example)", platform.title())
        else:
            # two containers: the same four calls, made from the events the Data container queued
            dispatcher = link.Dispatcher(store, on_start, bot.post_change, on_end, bot.on_scheduled)
            tasks.append(asyncio.create_task(after_ready(dispatcher.run), name="events"))
        # a task that ends with an error is logged and DMs the owner (link.watch_tasks); before the helper
        # scan of 2026-12-17 a dead one (e.g. the events reader after "database is locked") went unnoticed
        link.watch_tasks(tasks, send)
        try:
            await bot.start(s.discord_token)
        except discord.LoginFailure:
            log.error("Discord refused DISCORD_TOKEN. Copy a fresh one: developer portal → your app → Bot → Reset Token.")
            return 3
        finally:
            for t in tasks:
                t.cancel()
            await server.stop()
            await shooter.close()
            await bot.close()
    return 0


async def run_data(s, store: Store, checkers, every, game_info: GameInfo) -> int:
    """The DATA container (PROMO_ROLE data): the go-live watcher and nothing of Discord. What the
    one-container bot does by calling the bot directly goes into the database for the Discord container
    to act on (flavrpromo/link.py). Runs until the container stops."""
    watcher = Watcher(store, checkers, every)
    watcher.end_grace = s.end_grace_min * 60.0          # END_GRACE_MIN: offline this long = ended
    events = link.EventWriter(store)
    watcher.guess_game = game_info.guess     # YouTube titles → game (games.py detect_how "igdb")
    watcher.on_start, watcher.on_change = events.on_start, events.on_change
    watcher.on_end, watcher.on_scheduled = events.on_end, events.on_scheduled

    async def backfill(start: float, end: float, everyone: bool = False) -> int:
        # the Discord side's calendar asked for a week to be filled in (link.RemoteWatcher.backfill)
        added = await watcher.backfill(float(start), float(end), bool(everyone))
        link.snapshot(store, watcher)       # last_filled changed
        return added

    tasks = [asyncio.create_task(link.heartbeat(store), name="heartbeat"),
             # ends when the Backups page asked for a restore: this container must let go of the database
             asyncio.create_task(link.restore_watch(s.data_dir), name="restore"),
             asyncio.create_task(link.JobWorker(store, {"backfill": backfill}).run(), name="jobs")]
    checks_on = not s.test_mode or s.test_checks       # the test stack: off unless TEST_CHECKS (see main)
    if checks_on:
        tasks.append(asyncio.create_task(watcher.run_schedules(), name="schedules"))
        if s.kick_vods:     # KICK_VODS: Kick's VOD lists every KICK_VODS_EVERY_H hours
            tasks.append(asyncio.create_task(watcher.run_kick_vods(s.kick_vods_every_h), name="kick-vods"))
    else:
        log.info("Test stack: platform checks are off (TEST_CHECKS=1 turns them on).")
    for platform, checker in checkers.items():
        if not checks_on:
            continue
        if checker.ready:
            tasks.append(asyncio.create_task(link.run_checks(store, watcher, platform), name=f"watch-{platform}"))
        else:
            log.info("%s watcher off: its keys aren't set (.env.example)", platform.title())
    try:
        # a task that stops (it shouldn't) ends the container, so Docker restarts it and the log shows why
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.get_name() == "restore" and not t.exception():
                log.info("A backup is being restored: restarting to open the restored database")
                return 0
            if t.exception():
                log.error("The %s task stopped: %r", t.get_name(), t.exception())
        return 1
    finally:
        for t in tasks:
            t.cancel()


def settle_home(store: Store, s) -> None:
    """Make the home server the database remembers agree with GUILD_ID (``s.guild_id``). Called by main()
    right after the Store opens, in both containers, never on the test stack (that one re-homes itself).
    Two ways to differ: /server move was run for exactly this id (a real move: Store.move_home), or one
    earlier start had a wrong GUILD_ID (Store.follow_guild_id puts it right and keeps the channels)."""
    if s.test_mode or not s.guild_id or store.server == s.guild_id:
        return
    # The database remembers a different home server than GUILD_ID (one earlier start with a wrong
    # GUILD_ID is enough). The slash commands go to GUILD_ID, so home has to be that server too,
    # or every command there is refused as "not set up" (flavrpromo/bot.py gate).
    old_home = store.server
    move = store.get(Store.MOVE_KEY) or {}
    if int(move.get("to") or 0) == s.guild_id and store.move_home(s.guild_id):
        # /server move was run and GUILD_ID now names the new server: a real move to a new Discord
        # server, so the old server's channels and posts are forgotten too (Store.move_home)
        log.warning("Moved home from server %s to server %s (/server move). The streamer list and settings "
                    "came along; the old server's channels were forgotten. Run /setup live-channel and "
                    "/setup calendar-channel in the new server.", old_home, s.guild_id)
    elif store.follow_guild_id(s.guild_id) == "moved":
        log.warning("The home server was remembered as %s but GUILD_ID is %s. Home is now %s, and "
                    "the streamer list and settings moved with it.", old_home, s.guild_id, s.guild_id)
    else:
        log.error("GUILD_ID is %s, but this bot's home server is %s and %s is already set up as one "
                  "of its other servers, so nothing was changed. Commands in %s will say it isn't "
                  "set up. Put GUILD_ID back to %s, or remove the other server first (/server remove).",
                  s.guild_id, old_home, s.guild_id, s.guild_id, old_home)


def web_address(port: int) -> str:
    """This PC's home network address as "http://192.168.0.20:3871". A UDP "connect" sends nothing; it
    only asks the system which address it would use (the stack uses host networking, so this is the
    Linux PC's own). Falls back to a placeholder the owner can read; WEB_ADDRESS overrides it."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            so.connect(("10.255.255.255", 1))
            return f"http://{so.getsockname()[0]}:{port}"
    except OSError:
        return f"http://<this PC>:{port}"


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
