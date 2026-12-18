"""
The Discord side of FlaVR Promo: slash commands, DMs to the owner, and the go-live posts.

FlaVR Promo was split from FlaVR Bot on 2026-11-20. Its commands are the ones FlaVR Bot had for the
watcher, calendar, talent channels and community calendar, with the same names, so nobody has to
learn new ones. The Stream Core ones (/points, /queue, /core, /wake, /said), server care and the
after-stream recap (/setup recap-channel) stayed in FlaVR Bot.

Commands (registered on GUILD_ID at once when it is set, else globally, which Discord can take
up to an hour to show the first time):

  Anyone
    /live               who you follow is live right now
    /schedule [name]    upcoming streams (Twitch schedule + YouTube scheduled streams); default the owner
    /friend list        everyone the watcher follows
    /calendar view [group] [week] [when]   the weekly calendar picture (last week = the recap); when =
                        just today / tomorrow / the weekend / a weekday (the same as /calendar focus)
  Owner (OWNER_ID) or Manage Server
    /friend add name platform handle [group] [owner]   follow a channel (adds the person if new)
    /friend remove name    /friend main name platform   /friend import list
    /friend edit name platform handle   change (or add) one of someone's channels
    /friend drop name platform   stop following one of someone's platforms, keep the rest
    /friend schedule name day time [title]   a regular weekly time by hand (Kick, no-schedule people)
    /friend unschedule name    /friend hide name hidden   (keep someone off the calendar)
    /friend group name group   move someone to another group
    /group add name [colour]   /group edit group [name] [colour]   /group remove group   /group list
                        custom groups next to FlaVR and Friends (flavrpromo/groups.py); group options
                        everywhere are typed with suggestions (autocomplete)
    /setup live-channel group channel                   where go-live posts go for a group
    /setup calendar-channel group channel               where the weekly calendar + recap go
    /setup review-times [week] [weekend]   when the reviews post: Friday (Monday to Thursday) and Monday
                        (Friday to Sunday), a time or "off" (default 10 AM both; flavrpromo/calendar_post.py)
    /calendar view|post|share review:week|weekend   the newest review, any time
    /setup youtube-check off|daily|48h|weekly   the YouTube deep check for streams scheduled far ahead
                        (search.list, 100 quota units per channel a run; off by default; flavrpromo/platforms/youtube.py)
    /calendar post [group] [when]  a fresh calendar post now (when: just today / tomorrow / the weekend /
                        a weekday, as an extra post in the group's calendar channel)
    /calendar focus when [group] [post]   just today / tomorrow / the weekend / a weekday (flavrpromo/focus.py);
                        anyone sees it themselves, post (owner or Manage Server) puts it in the channel
    /setup day-posts group [channel] [today] [tomorrow] [weekend] [weekend_day]   automatic Today / evening
                        Tomorrow / This weekend posts, each time typed ("10am", "8pm") or "off"
    /calendar share ... [when]   the same copy-ready text for just today / tomorrow / the weekend / a weekday
    /calendar refresh [week]  fill a week in again from the channels' past streams (VODs)
    /calendar share [group] [week] [style]   DMs you copy-ready text for other Discords and X (flavrpromo/share.py)
    /setup share-style style [bold_days] [hashtags]   the X text's default layout (post + links reply /
                        one post / 280 thread), bold-looking day headings, a hashtag line
    /friend x name handle   their X handle ("-" removes it); tagged only with /setup share-style tag_people
    /friend game name game   set the game of someone's live stream by hand (YouTube has no category)
    /friend games name      someone's games: streams each and when last (anyone)
    /friend signoff add name line [emoji] | remove name number | list name   the lines someone ends their
                        stream with; one goes on each "was live" card (flavrpromo/signoff.py)
    /friend promo add name kind item [line] [link] [code] [starts] [ends] [sponsored_days] [label]
        [hosts_may_mention] | remove name number | list name   someone's merch drops and sponsors: calendar
                        tags, the go-live card's "New today" field, host lines (flavrpromo/merch.py)
  Hosts Colette and Clark (flavrpromo/hosts.py, host_cards.py, host_picker.py; owner or Manage Server)
    /host setup on [only]   hosts on / off; only = always one host (else turns, never 3 in a row).
                        On: a host line above go-live cards, and reviews wait for picks on /hosts/pick
    /host picture host kind file   upload a pose (happy, pointing, sleepy), desk, head or chibi picture
    /host list | preview host review card [group]   which pictures exist; draw an opener / desk card
  Community calendar (flavrpromo/promo.py): streams members add from their self-promo posts
    message menu (long-press / right-click a post → Apps) "Add to community calendar" and
        "Remove from community calendar": your own posts with an allowed role; moderators any post
    /community schedule link [when] | list [week] | remove number      (the same, typed)
    /community roles add|remove|list role | report-channel channel   (owner or Manage Server)
  Talent channels (flavrpromo/talent.py)
    /talent channel name [channel] | link name [user] | options name [group_channel] [own_channel] | list
                        someone's own channel: go-live cards there too, a pinned week card, their recap;
                        /live, /schedule, /calendar view|share used there show only them
    /me schedule day time [title] | unschedule | main platform | x handle | hide [hidden] |
        posts [group_channel] [own_channel] | share [week] | signoff add|remove|list |
        promo add|remove|list   the linked person's own entry
  Collabs (flavrpromo/collabs.py; owner or Manage Server)
    /collab list        possible (waiting) and confirmed collabs of this week and next, numbered
    /collab confirm number | dismiss number    the same as the DM's Confirm / Not a collab buttons
    /collab add name partners [day] [week]   mark someone's stream (today's / the next one, or on that
                        day, this / last / next week) as a collab with "NiiCola, FlaVR, TofuIchigo twitch.tv/tofuichigo":
                        followed people's streams that overlap it are linked to the same collab (whatever their
                        start), anyone else is tagged (with their channel link when typed)
    /collab remove number   take that stream out of its collab (the whole collab: the web page)
    /collab detect on   spot @mentions in titles at all (default on)
  Owner only (answers only you can see)
    /status             the go-live watcher and this PC
    /pings view | set kind on | quiet start end          DM switches (friends, calendar, share, collab) and quiet hours

Every message sets allowed_mentions to nothing, so a stream title can't ping @everyone.
Commands answer "only you can see this" (ephemeral) unless they are meant for the channel.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import random
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import discord
from discord import app_commands

from . import focus, sysinfo
from .calendar import DAY_NAMES, REVIEW_NAMES
from .config import Settings
from . import collabs, gameinfo, games, host_cards, host_picker, host_webhooks, hosts, merch, promo, signoff, talent
from .pings import KINDS, Pinger, length
from .share import X_STYLES
from . import groups
from .platforms import handle_ok
from .store import CURRENT_SERVER, POST_FIELDS, PLATFORMS, Store
from .watcher import Watcher, main_platform

log = logging.getLogger("flavrpromo.bot")
NO_PINGS = discord.AllowedMentions.none()
# FlaVR brand colours (the logo's pink and teal); the friends group gets teal
ENDED_COLOUR = 0x5B5F66
LOOKUP_WAIT = 5.0                   # seconds a go-live post waits for a game look-up (flavrpromo/gameinfo.py)
PLATFORM_ICONS = {"youtube": "▶️ YouTube", "twitch": "🟣 Twitch", "kick": "🟢 Kick"}


def parse_time(text: str) -> Optional[int]:
    """"7 PM", "7:30pm", "19:30", "9" → minutes after midnight (None when unreadable)."""
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*", (text or "").lower())
    if not m:
        return None
    h, mins, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "")[:1]
    if mins > 59 or h > 23 or (ampm and not 1 <= h <= 12):
        return None
    if ampm == "p" and h != 12:
        h += 12
    elif ampm == "a" and h == 12:
        h = 0
    return h * 60 + mins


def make_embed(data: Dict[str, Any], picture: str = "") -> discord.Embed:
    """flavrpromo/calendar_post.py ``embed()`` data → a discord.Embed (with the attached picture)."""
    e = discord.Embed(title=data["title"][:256], colour=data.get("colour") or groups.colour_int("flavr"))
    for name, value in data.get("fields") or []:
        e.add_field(name=name[:256], value=value[:1024], inline=False)
    if data.get("empty"):
        e.description = "Nothing on the calendar yet this week."
    if data.get("description"):                     # flavrpromo/focus.py: a day with nothing on it
        e.description = data["description"][:4096]
    if data.get("footer"):
        e.set_footer(text=data["footer"][:2048])
    if picture:
        e.set_image(url=f"attachment://{picture}")
    return e


class CollabButton(discord.ui.DynamicItem[discord.ui.Button], template=r"collab:(?P<yes>[01]):(?P<cid>[0-9]+)"):
    """The Confirm / Not a collab buttons on the owner's possible-collab DM (PromoBot.dm_collab). A
    DynamicItem: the row id and the answer are in the button's custom_id, so the buttons still work
    after the bot restarts (registered in setup_hook). Only the owner (OWNER_ID) can press them; the
    answer goes to flavrpromo/collabs.py ``decide`` and the calendar redraws (CalendarPoster.poke)."""

    def __init__(self, cid: int, yes: bool):
        super().__init__(discord.ui.Button(
            label="Confirm collab" if yes else "Not a collab", emoji="🤝" if yes else None,
            style=discord.ButtonStyle.success if yes else discord.ButtonStyle.secondary,
            custom_id=f"collab:{int(yes)}:{cid}"))
        self.cid, self.yes = cid, yes

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match: "re.Match[str]"):
        return cls(int(match["cid"]), match["yes"] == "1")

    async def callback(self, interaction: discord.Interaction) -> None:
        bot = interaction.client
        if not bot.is_owner_id(interaction.user):
            await interaction.response.send_message("Only the streamer can answer this.", ephemeral=True)
            return
        row = collabs.decide(bot.store, self.cid, self.yes)
        old = (interaction.message.content if interaction.message else "") or ""
        if row is None:
            note = "\n*(That stream is gone from the calendar.)*"
        elif self.yes:
            note = "\n✅ **Confirmed:** it gets the collab highlight on the calendars."
        else:
            note = "\n➖ **Not a collab:** it won't be suggested again."
        await interaction.response.edit_message(content=(old + note)[:2000], view=None)
        if bot.calendar is not None:
            bot.calendar.poke()             # redraw the boards with (or without) the highlight


def collab_view(cid: int) -> discord.ui.View:
    """The two buttons for one possible collab (PromoBot.dm_collab, /collab list's newest)."""
    view = discord.ui.View(timeout=None)
    view.add_item(CollabButton(cid, True))
    view.add_item(CollabButton(cid, False))
    return view


def ago(ts: Optional[float]) -> str:
    if not ts:
        return "never"
    sec = int(time.time() - ts)
    if sec < 90:
        return f"{sec} s ago"
    if sec < 5400:
        return f"{sec // 60} min ago"
    return f"{sec // 3600} h ago"


def parse_import(text: str) -> List[Tuple[str, str, str, str]]:
    """``/friend import`` text → [(name, platform, handle, group)].

    One line per channel: ``Name, platform, handle[, group]`` (commas or tabs), e.g.
    ``Lulu, youtube, @luluteala, flavr``. Lines starting with # and blank lines are skipped."""
    out = []
    for line in (text or "").replace("\t", ",").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3 or parts[1].lower() not in PLATFORMS:
            continue
        group = (groups.find(parts[3]) if len(parts) > 3 else None) or "flavr"     # key or name; unknown → FlaVR
        out.append((parts[0], parts[1].lower(), parts[2], group))
    return out


# ── many servers (2026-12-03) ────────────────────────────────────────────
# The bot serves its HOME server (GUILD_ID) and any server on the allow list (kv "allowed_servers",
# /server allow). In another server a command runs "as" that server (flavrpromo/store.py as_server), so
# it sees that server's follows, groups, channels and settings. What other servers do NOT get yet:
# commands that DM the owner or belong to the home server's extras.
HOME_ONLY = ("status", "pings", "collab", "host", "talent", "me", "community", "server",
             "Add to community calendar", "Remove from community calendar",
             "setup youtube-check", "setup share-style", "calendar share")
# commands that change facts about a streamer that every server following them shares (their channels,
# main platform, X handle, games, sign-off lines, weekly times). In another server they only work while
# that server is the only one following the person; otherwise the bot's owner has to do it.
SHARED_FACTS = ("friend edit", "friend drop", "friend main", "friend x", "friend game", "friend signoff add",
                "friend signoff remove", "friend schedule", "friend unschedule", "friend promo add",
                "friend promo remove")


class ServerTree(app_commands.CommandTree):
    """The command tree with one extra step before every command: ``PromoBot.gate`` works out which
    server the command is for and whether it may run there."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.client.gate(interaction)

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        """A command failed. discord.py's own handler only writes the log, and the person in Discord sees
        "The application did not respond" with no reason (Sen 2026-12-03: /setup live-channel with a
        channel the bot could not see). This keeps the log line and also answers, only to the person who
        ran the command, in plain words (``error_words``). Suggestions being typed get no answer."""
        await super().on_error(interaction, error)          # the full traceback still goes to the log
        if interaction.type == discord.InteractionType.autocomplete:
            return
        try:
            if interaction.response.is_done():
                await interaction.followup.send(error_words(error), ephemeral=True, allowed_mentions=NO_PINGS)
            else:
                await interaction.response.send_message(error_words(error), ephemeral=True, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            pass                            # too late to answer (Discord allows 3 seconds); the log has it


def error_words(error: Exception) -> str:
    """What ServerTree.on_error tells the person, for the failures a server owner can fix themself; any
    other error gets a short "look at the log" line with the error's name (never a traceback)."""
    if isinstance(error, app_commands.TransformerError) and error.type in (
            discord.AppCommandOptionType.channel, discord.AppCommandOptionType.role, discord.AppCommandOptionType.user):
        what = error.type.name
        if what == "channel":
            return (f"I can't see the channel **{error.value}**, so I can't use it. Check that I'm a member of this "
                    "server (not only my commands: invite me with both `bot` and `applications.commands` ticked) and "
                    "that I have View Channel and Send Messages in that channel, then run the command again.")
        return (f"I can't find that {what} (**{error.value}**) in this server. Check that I'm a member of this server "
                "(invited with `bot` and `applications.commands`), then run the command again.")
    cause = getattr(error, "original", error)
    if isinstance(cause, discord.Forbidden):
        return ("Discord wouldn't let me do that: I'm missing a permission here. I need View Channel, Send Messages, "
                "Embed Links, Attach Files and Read Message History in the channels I post in.")
    return (f"That command hit an error ({type(cause).__name__}), so nothing was changed by it as far as I can tell. "
            "The bot's log has the details.")


class PromoBot(discord.Client):
    """FlaVR Promo's Discord client. Made once by flavrpromo/__main__.py.

    Needs no privileged intents (Message Content / Server Members): the community calendar's message
    menu gets the post's text from the interaction itself, and nothing else reads messages."""

    def __init__(self, settings: Settings, store: Store, pinger: Pinger, watcher: Watcher):
        super().__init__(intents=discord.Intents.default(), allowed_mentions=NO_PINGS)
        self.settings = settings
        self.store = store
        self.pinger = pinger
        self.watcher = watcher
        self.tree = ServerTree(self)
        # other servers this bot serves right now (allowed AND the bot is in them); home is never in here
        self._served: set = set()
        # Why the slash commands could not be handed to Discord at start-up, in plain words ("" = they
        # were). Set by setup_hook, read by on_ready, which adds the list of servers the bot is in.
        self.sync_problem = ""
        # one calendar poster per other server (the home one is ``calendar``), made by ``poster_factory``
        # (set by flavrpromo/__main__.py) and each running its own loop "as" its server
        self.poster_factory: Optional[Any] = None
        self._posters: Dict[int, Any] = {}
        self._poster_tasks: Dict[int, asyncio.Task] = {}
        self._calendar: Any = None
        # the weekly calendar (flavrpromo/calendar_post.py): ``calendar`` (a property below) is the HOME
        # server's poster, set by flavrpromo/__main__.py, or the current other server's own
        # the community calendar (flavrpromo/promo.py Promo); set by flavrpromo/__main__.py
        self.promo: Any = None
        self.game_info: Any = None          # flavrpromo/gameinfo.py GameInfo (IGDB; needs the Twitch keys)
        # go-live cards posted as the host (flavrpromo/host_webhooks.py HostWebhooks); set by __main__.py
        self.host_hooks: Any = None
        # set once Discord says we're in; the go-live watcher waits for it so its first posts don't get lost
        self.ready_event = asyncio.Event()
        self._register()

    # ── the test stack (TEST_MODE, docs/TEST_STACK.md) ─────────────────
    def get_channel(self, id: int, /) -> Any:       # noqa: A002 (discord.py's own argument name)
        """Every channel look-up of the bot goes through here. On the TEST stack the data is a copy of
        the live bot's, so its channel ids belong to servers the test bot must never post in: any
        channel that isn't in the test server (GUILD_ID) becomes TEST_CHANNEL, or nothing when that
        isn't set. On the live stack this is discord.py's own look-up, unchanged."""
        channel = super().get_channel(id)
        if not self.settings.test_mode:
            return channel
        guild = getattr(channel, "guild", None)
        if channel is not None and guild is not None and guild.id == self.settings.guild_id:
            return channel
        return super().get_channel(self.settings.test_channel) if self.settings.test_channel else None

    # ── many servers ───────────────────────────────────────────────────
    @property
    def calendar(self) -> Any:
        """The calendar poster of the current server (flavrpromo/store.py as_server): home's unless a
        command or a card is being handled for another served server."""
        return self._posters.get(self.store.current, self._calendar)

    @calendar.setter
    def calendar(self, poster: Any) -> None:
        self._calendar = poster

    def allowed(self) -> List[int]:
        """The allow list (kv "allowed_servers", /server allow): servers besides home the bot may serve."""
        return [int(x) for x in self.store.get("allowed_servers") or []]

    def moving_to(self) -> int:
        """The server /server move named as the next home (kv Store.MOVE_KEY), 0 when no move is waiting.
        on_guild_join and sweep_servers use it so the bot may sit in that server before GUILD_ID changes."""
        return int((self.store.get(self.store.MOVE_KEY) or {}).get("to") or 0)

    async def leave_old_home(self) -> None:
        """After a move (Store.move_home left the old home's id in kv Store.LEFT_KEY): take the slash
        commands away from the old server, where they would only answer "not set up". Called once by
        on_ready. The bot stays in that server (the owner removes it, or /server remove <id>)."""
        old = int(self.store.get(self.store.LEFT_KEY) or 0)
        if not old:
            return
        self.store.delete(self.store.LEFT_KEY)
        if self.get_guild(old) is None:
            return                          # already out of the old server: Discord dropped its commands itself
        try:
            gone = discord.Object(id=old)
            self.tree.clear_commands(guild=gone)        # only this server's copy; home's commands are untouched
            await self.tree.sync(guild=gone)
        except discord.HTTPException as e:
            log.warning("couldn't remove the slash commands from the old home %s: %s", old, e)

    def serves(self, guild_id: Optional[int]) -> bool:
        return bool(guild_id) and (guild_id == self.store.server or guild_id in self._served)

    async def gate(self, inter: discord.Interaction) -> bool:
        """Before every command (ServerTree): pick the server it runs as, and refuse what that server
        may not do. A bot without GUILD_ID, the home server and DMs behave exactly as before."""
        gid, home = inter.guild_id or 0, self.store.server
        if not home or not gid or gid == home:
            return True
        typing = inter.type == discord.InteractionType.autocomplete      # suggestions: never answer with text
        if gid not in self._served:
            if not typing:
                await inter.response.send_message("This server isn't set up for this bot yet. Its owner has to allow it first.",
                                                  ephemeral=True)
            return False
        CURRENT_SERVER.set(gid)             # this command's own task: everything it calls now means this server
        if typing or self.is_owner_id(inter.user):
            return True
        cmd = inter.command.qualified_name if inter.command else ""
        if cmd.startswith(HOME_ONLY):
            await inter.response.send_message("That one isn't available on this server yet.", ephemeral=True)
            return False
        if cmd.startswith(SHARED_FACTS):
            person = self.store.person(str(getattr(inter.namespace, "name", "") or ""))
            if person and len(self.store.followers(person["id"])) > 1:
                await inter.response.send_message(
                    f"{person['name']} is followed by another server too, so their channels and details are shared. "
                    "Ask the bot's owner to change them.", ephemeral=True)
                return False
        return True

    async def may_manage(self, server_id: int, user_id: int) -> bool:
        """Has this Discord user Manage Server (or Administrator, or owns it) in that server RIGHT NOW?
        Asked by the website link (flavrpromo/sitelink.py EditApplier) before it saves a change a
        manager made on the website. False when the bot isn't in that server (the test stack is only
        in its own) or the person isn't a member. Reads the member from Discord when it isn't cached
        (no members intent needed for one look-up)."""
        guild = self.get_guild(int(server_id))
        if guild is None:
            return False
        if int(getattr(guild, "owner_id", 0) or 0) == int(user_id):
            return True
        member = guild.get_member(int(user_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(user_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return False
        perms = member.guild_permissions
        return bool(perms.manage_guild or perms.administrator)

    async def adopt(self, guild: Any) -> None:
        """Start serving an allowed server the bot is in: remember it, give it the slash commands (a
        server's own copy shows up at once) and start its calendar loop. Safe to call again."""
        self.store.server_add(guild.id, getattr(guild, "name", "") or "", str(getattr(guild, "owner_id", "") or ""))
        self._served.add(guild.id)
        try:
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        except discord.HTTPException as e:
            log.warning("couldn't give %s its slash commands: %s", guild.id, e)
        self._start_poster(guild.id)

    def _start_poster(self, sid: int) -> None:
        if sid in self._posters or self.poster_factory is None:
            return
        with self.store.as_server(sid):         # the task below inherits this, so its whole loop means ``sid``
            poster = self.poster_factory()
            self._posters[sid] = poster

            async def run() -> None:
                await self.ready_event.wait()
                await poster.run()
            self._poster_tasks[sid] = asyncio.create_task(run(), name=f"calendar-{sid}")

    def drop(self, guild_id: int) -> None:
        """Stop serving a server (the bot left it, or /server remove). Its data stays until /server remove."""
        self._served.discard(guild_id)
        self._posters.pop(guild_id, None)
        task = self._poster_tasks.pop(guild_id, None)
        if task:
            task.cancel()

    async def sweep_servers(self) -> None:
        """At start-up (on_ready): serve every allowed server the bot is in. A server it is in that is
        neither home nor allowed is left alone and reported to the owner once (kv "pending_servers")."""
        if not self.store.server:
            return                          # no GUILD_ID: the old one-list-for-everything behaviour
        if self.settings.test_mode:
            return                          # the test stack serves its one test server and nothing else
        allowed, told = set(self.allowed()), set(self.store.get("pending_servers") or [])
        for guild in self.guilds:
            if guild.id == self.store.server:
                self.store.server_add(guild.id, guild.name, str(guild.owner_id or ""))
            elif guild.id in allowed:
                await self.adopt(guild)
            elif guild.id not in told and guild.id != self.moving_to():
                told.add(guild.id)
                self.store.put("pending_servers", sorted(told))
                try:
                    await self.dm_owner(f"I'm in the server **{guild.name}** (`{guild.id}`), which isn't on my allow list, "
                                        f"so I do nothing there. `/server allow {guild.id}` sets it up; "
                                        f"`/server remove {guild.id}` makes me leave.")
                except discord.HTTPException:
                    pass

    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Someone added the bot to a server. Only servers on the allow list are served; any other one
        is left at once and the owner is told (only the owner adds this bot to servers)."""
        if not self.store.server:
            return
        if guild.id == self.store.server:
            # added to the home server AFTER the bot started (a new home, /server move, or a first
            # install): hand it the slash commands now instead of at the next restart
            try:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                self.sync_problem = ""
            except discord.HTTPException as e:
                log.warning("couldn't give the home server its slash commands: %s", e)
            return
        if guild.id == self.moving_to():
            return                          # the server home is about to move to (/server move): stay, do nothing yet
        try:
            if guild.id in self.allowed() and not self.settings.test_mode:
                await self.adopt(guild)
                await self.dm_owner(f"I joined **{guild.name}** and it is set up. Its managers can now use "
                                    "/setup live-channel, /setup calendar-channel and /friend add there.")
            else:
                await guild.leave()
                await self.dm_owner(f"Someone added me to **{guild.name}** (`{guild.id}`), which isn't on my allow list, "
                                    f"so I left. To serve it: `/server allow {guild.id}`, then add me again.")
        except discord.HTTPException as e:
            log.warning("joining %s: %s", guild.id, e)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self.drop(guild.id)

    def _servers_for(self, person_id: Any) -> List[int]:
        """The served servers that follow this person, home first: one go-live card each."""
        return [int(r["server_id"]) for r in self.store.followers(int(person_id or 0))
                if r["server_id"] == self.store.server or r["server_id"] in self._served]

    async def _each_server(self, person: Dict[str, Any], session: Dict[str, Any], what: str, job: Any) -> Tuple[str, str]:
        """Run ``job(person, session)`` once per served server following ``person``, each "as" that
        server: the person carries that server's group, the stream that server's own post ids and
        host. One server's failure doesn't stop the others. Returns what the HOME run returned (the
        caller saves home's post ids on the stream itself)."""
        first: Tuple[str, str] = ("", "")
        home = self.store.server
        for sid in self._servers_for(person.get("id")):
            with self.store.as_server(sid):
                mine = self.store.person_by_id(person["id"])
                if mine is None:
                    continue
                p = {**person, "grp": mine["grp"], "hidden": mine["hidden"]}
                s = session
                if sid != home and session.get("id"):
                    row = self.store.session(int(session["id"])) or {}
                    s = {**session, **{k: row[k] for k in POST_FIELDS if k in row}}
                try:
                    out = await job(p, s)
                except Exception:
                    log.exception("%s for %s in server %s failed", what, person.get("name"), sid)
                    continue
                if sid == home:
                    first = out or ("", "")
                elif out and out[1] and session.get("id"):
                    self.store.update_session(int(session["id"]), post_channel=str(out[0]), post_message=str(out[1]))
                poster = self._posters.get(sid)
                if poster is not None:
                    poster.poke()           # that server's calendar redraws within seconds
        return first

    async def post_start(self, person, session, live_on) -> Tuple[str, str]:
        """The go-live card in every served server that follows this person (Watcher / Dispatcher call)."""
        return await self._each_server(person, session, "go-live card", lambda p, s: self._start_here(p, s, live_on))

    async def post_change(self, person, session, live_on) -> None:
        await self._each_server(person, session, "card edit", lambda p, s: self._change_here(p, s, live_on))

    async def post_end(self, person, session) -> None:
        # one sign-off line per stream, the same on every server's card
        line = signoff.pick(self.store, person["id"], session.get("id"))
        await self._each_server(person, session, "was-live card", lambda p, s: self._end_here(p, s, line))

    async def on_scheduled(self, person: Dict[str, Any], item: Dict[str, Any]) -> None:
        """A new upcoming stream (Watcher / Dispatcher): nudge the calendar of every server following them."""
        if self._calendar is not None:
            await self._calendar.on_scheduled(person, item)
        for sid in self._servers_for(person.get("id")):
            if sid in self._posters:
                self._posters[sid].poke()

    # ── helpers ────────────────────────────────────────────────────────
    async def dm_owner(self, text: str, png: Optional[bytes] = None) -> None:
        """flavrpromo/pings.py's ``send`` (and the calendar pings, with the picture): one DM to OWNER_ID.
        Only for the home server: other servers' calendars and cards never DM the bot's owner."""
        if not self.store.is_home():
            return
        user = self.get_user(self.settings.owner_id) or await self.fetch_user(self.settings.owner_id)
        files = [discord.File(io.BytesIO(png), filename="calendar.png")] if png else []
        await user.send(text, files=files, allowed_mentions=NO_PINGS)

    async def dm_collab(self, text: str, cid: int) -> None:
        """flavrpromo/calendar_post.py ``collab_tick``: one possible collab, with Confirm / Not a collab."""
        if not self.store.is_home():
            return
        user = self.get_user(self.settings.owner_id) or await self.fetch_user(self.settings.owner_id)
        await user.send(text[:2000], view=collab_view(cid), allowed_mentions=NO_PINGS, suppress_embeds=True)

    async def dm_share(self, messages: List[str], png: Optional[bytes] = None, user_id: int = 0) -> None:
        """flavrpromo/calendar_post.py's share package: the picture with the first message, then one DM
        per text so each copies on its own. No link previews (they'd hide the text on a phone).
        ``user_id``: who gets it (a talent's own share, flavrpromo/talent.py); 0 = the owner."""
        if not self.store.is_home() and not user_id:
            return
        if self.settings.test_mode:
            user_id = 0                     # the test stack DMs nobody but the owner (copied data names real talents)
        uid = int(user_id or self.settings.owner_id)
        user = self.get_user(uid) or await self.fetch_user(uid)
        for i, text in enumerate(messages):
            files = [discord.File(io.BytesIO(png), filename="calendar.png")] if png and i == 0 else []
            await user.send(text[:2000], files=files, allowed_mentions=NO_PINGS, suppress_embeds=True)

    # ── calendar posts (flavrpromo/calendar_post.py calls these) ─────────
    async def cal_send(self, channel_id: str, data: Dict[str, Any], png: Optional[bytes], name: str) -> str:
        """A new calendar / recap post; returns its message id ("" when it couldn't)."""
        channel = self.get_channel(int(channel_id))
        if channel is None:
            return ""
        files = [discord.File(io.BytesIO(png), filename=name)] if png else []
        try:
            msg = await channel.send(embed=make_embed(data, name if png else ""), files=files,
                                     allowed_mentions=NO_PINGS)
        except discord.HTTPException as e:
            log.warning("calendar post failed: %s", e)
            return ""
        return str(msg.id)

    async def cal_edit(self, channel_id: str, message_id: str, data: Dict[str, Any], png: Optional[bytes],
                       name: str) -> bool:
        """Edit a calendar post in place (new picture too). False when the post is gone."""
        channel = self.get_channel(int(channel_id))
        if channel is None:
            return False
        try:
            msg = channel.get_partial_message(int(message_id))
            kw: Dict[str, Any] = {"embed": make_embed(data, name if png else ""), "allowed_mentions": NO_PINGS}
            if png:
                kw["attachments"] = [discord.File(io.BytesIO(png), filename=name)]
            await msg.edit(**kw)
            return True
        except (discord.NotFound, discord.Forbidden):
            # Forbidden: a post another bot made (FlaVR Bot posted the calendar before the split,
            # 2026-11-20); bots can only edit their own messages, so it's treated as gone and
            # flavrpromo/calendar_post.py posts a fresh one
            return False
        except discord.HTTPException as e:
            log.warning("calendar edit failed: %s", e)
            return True         # a hiccup, not a deleted post: keep it and try again next change

    async def cal_pin(self, channel_id: str, message_id: str, on: bool) -> None:
        """Pin (or unpin) a post: a talent's week card (flavrpromo/talent.py). Needs the bot's Pin
        Messages / Manage Messages permission in that channel; without it the card just isn't pinned."""
        channel = self.get_channel(int(channel_id))
        if channel is None:
            return
        try:
            msg = channel.get_partial_message(int(message_id))
            await (msg.pin() if on else msg.unpin())
        except discord.HTTPException as e:
            log.info("couldn't %s a talent card: %s", "pin" if on else "unpin", e)

    def is_owner_id(self, user: discord.abc.User) -> bool:
        return user.id == self.settings.owner_id

    def may_manage(self, inter: discord.Interaction) -> bool:
        perms = getattr(inter.user, "guild_permissions", None)
        return self.is_owner_id(inter.user) or bool(perms and perms.manage_guild)

    async def setup_hook(self) -> None:
        self.add_dynamic_items(CollabButton)        # possible-collab DM buttons, also on DMs sent before a restart
        # Hand Discord the slash commands. Discord can refuse this ("Missing Access", error 50001) when
        # the bot behind DISCORD_TOKEN is not in the server GUILD_ID names, or was invited without the
        # "applications.commands" box ticked. That used to stop the start-up, and Docker's restart rule
        # then started the container again every few seconds for ever. Now the refusal is written to the
        # log in plain words (and kept in ``sync_problem`` for on_ready, below) and the bot carries on:
        # the pages on PORT, the calendar loops and the go-live cards don't need the slash commands.
        guild = discord.Object(id=self.settings.guild_id) if self.settings.guild_id else None
        try:
            if guild is not None:
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            else:
                await self.tree.sync()
        except discord.HTTPException as e:
            self.sync_problem = self.sync_help(e)
            log.error("%s", self.sync_problem)

    def sync_help(self, e: Exception) -> str:
        """The plain-words log line for a refused slash-command hand-over. Called by setup_hook (above)
        only. Names the two settings to check, GUILD_ID and DISCORD_TOKEN (flavrpromo/config.py), and
        never prints the token itself."""
        where = f"server {self.settings.guild_id} (GUILD_ID)" if self.settings.guild_id else "Discord"
        text = f"Slash commands were NOT set up: {where} refused them ({e}). The bot keeps running without them."
        if isinstance(e, discord.Forbidden) and self.settings.guild_id:
            text += (" This nearly always means the bot behind DISCORD_TOKEN is not in that server. Check that this"
                     " stack's GUILD_ID and DISCORD_TOKEN belong together (a live and a test stack are easy to"
                     " cross), or invite the bot again with the 'bot' and 'applications.commands' boxes ticked,"
                     " then restart the container.")
        return text

    async def on_ready(self) -> None:
        log.info("Discord: logged in as %s", self.user)
        first = not self.ready_event.is_set()
        self.ready_event.set()
        if first and self.sync_problem:
            # Logged in now, so the log can also say WHICH bot this token belongs to and which servers
            # it is really in: that is what tells a crossed live / test token apart at a glance.
            names = ", ".join(f"{g.name} ({g.id})" for g in self.guilds) or "none"
            log.error("Logged in as %s, which is in these servers: %s. GUILD_ID is %s.",
                      self.user, names, self.settings.guild_id or "not set")
        if first:                           # on_ready also fires after a reconnect
            await self.leave_old_home()
            await self.sweep_servers()

    # ── Discord events ─────────────────────────────────────────────────
    async def on_raw_message_delete(self, p: discord.RawMessageDeleteEvent) -> None:
        if self.promo is not None:
            self.promo.post_deleted(str(p.message_id))     # a deleted self-promo post leaves the community calendar

    # ── go-live posts (Watcher callbacks) ──────────────────────────────
    def live_embed(self, person: Dict[str, Any], session: Dict[str, Any],
                   live_on: Dict[str, Dict[str, Any]], as_host: bool = False) -> discord.Embed:
        """The go-live card. ``as_host``: posted through the host's webhook (their name and face are
        the post's own, so the card leaves out its "Colette Cappuccino · Marketing" author line)."""
        main = main_platform(person, live_on)
        info = live_on.get(main) or {}
        e = discord.Embed(title=f"{person['name']} is live", description=session.get("title") or info.get("title") or "",
                          url=info.get("url") or session.get("url") or None,
                          colour=groups.colour_int(person.get("grp") or groups.default_key()))
        links = " · ".join(f"[{PLATFORM_ICONS.get(p, p)}]({i.get('url')})" for p, i in live_on.items())
        e.add_field(name="Watch", value=links or "—", inline=False)
        # the game with its history tag, and the games before it in this stream (flavrpromo/games.py)
        now = games.now_playing(self.store, session.get("id"))
        game = now.get("game") or session.get("game")
        if game:
            tag = now.get("tag") if now.get("game") else ""
            # the game's store link and genres when IGDB knew it (flavrpromo/gameinfo.py; looked up in
            # post_start / post_change before the card is drawn, read here from kv only)
            info = gameinfo.cached(self.store, game)
            shown = f"[{game}]({info['link']})" if info.get("link") else game
            genres = f"\n*{' · '.join(info['genres'])}*" if info.get("genres") else ""
            e.add_field(name="Playing", value=(f"{shown} · {tag}" if tag else shown) + genres, inline=True)
        if now.get("earlier"):
            e.add_field(name="Earlier", value=now["earlier"][:1024], inline=False)
        if session.get("restarts"):
            e.add_field(name="Restarts", value=str(session["restarts"]), inline=True)
        # merch & sponsors (flavrpromo/merch.py): "🛍️ New today" on the person's drop day, and the sponsor's
        # own line with its ad label on a stream they marked as sponsored (the day the stream started, bot TZ)
        if person.get("id"):
            day = self._promo_day(session)
            for name, value in merch.live_fields(self.store, int(person["id"]), day):
                e.add_field(name=name, value=value, inline=False)
        if info.get("thumb"):
            e.set_image(url=info["thumb"])
        if info.get("avatar"):
            e.set_thumbnail(url=info["avatar"])
        if session.get("started_at"):
            e.timestamp = datetime.fromtimestamp(float(session["started_at"]))
            e.set_footer(text="Started")
        # the host presenting this card (flavrpromo/hosts.py): name and job on top, their face when
        # a head or chibi picture was uploaded (hosts.face; sent with the first post as host.<ext>, kept on every edit)
        key = self._host_of(session)
        if key and not as_host:
            h, face = hosts.HOSTS[key], hosts.face(key)
            e.set_author(name=f"{h['name']} · {h['role']}", icon_url=f"attachment://host{face.suffix}" if face else None)
        return e

    def _promo_day(self, session: Dict[str, Any]) -> str:
        """The day (YYYY-MM-DD, bot TZ) whose merch drops / sponsored marks a go-live card shows: the day the
        stream started (so a stream past midnight keeps its day), today when it has no start yet."""
        from zoneinfo import ZoneInfo
        try:
            tz = ZoneInfo(self.settings.timezone)
        except Exception:
            tz = None
        at = float(session.get("started_at") or time.time())
        return datetime.fromtimestamp(at, tz).date().isoformat()

    # ── the host's line above go-live cards (flavrpromo/hosts.py; off until /host setup on) ──
    @staticmethod
    def _host_of(session: Dict[str, Any]) -> str:
        """The session's host key ("" = no host: hosts were off when it started)."""
        key = str(session.get("host") or "")
        return key if key in hosts.HOSTS else ""

    @staticmethod
    def _host_face(key: str) -> List[discord.File]:
        """The host's face (head, else chibi) as a fresh attachment (a discord.File can only be sent once)."""
        face = hosts.face(key) if key else None
        return [discord.File(str(face), filename=f"host{face.suffix}")] if face else []

    async def _look_up(self, game: str) -> None:
        """Fetch the game's details into kv before a card shows it (IGDB; at most LOOKUP_WAIT seconds,
        so a slow answer never holds up a go-live post; the next edit picks it up)."""
        if self.game_info is None or not game:
            return
        try:
            await asyncio.wait_for(self.game_info.lookup(game), LOOKUP_WAIT)
        except Exception as e:
            log.info("game look-up for %s skipped: %s", game, e)

    def _host_say(self, key: str, event: str, person: Dict[str, Any], game: str = "", tag: str = "",
                  length_s: float = 0, signoff_text: str = "") -> str:
        """The message text above the card: "☕ **Colette Cappuccino:** <line>" (markdown in names escaped).
        A card posted as the host drops the "☕ **Name:**" part (``_unprefix``): the post shows who speaks."""
        esc = discord.utils.escape_markdown
        genre = gameinfo.genre_word(gameinfo.cached(self.store, game)) if game else ""
        line = hosts.live_line(key, event, esc(person["name"]), esc(game), tag, length_s, signoff_text, genre=genre)
        return f"{hosts.speaker(key)} {line}"[:2000] if line else ""

    @staticmethod
    def _unprefix(content: Optional[str]) -> Optional[str]:
        """A host line without its "☕ **Name:** " speaker part (for posts made as the host)."""
        for k in hosts.HOSTS:
            pre = hosts.speaker(k) + " "
            if content and content.startswith(pre):
                return content[len(pre):]
        return content

    async def _post_as_host(self, channel: Any, key: str, content: Optional[str], person, session,
                            live_on) -> Optional[Any]:
        """Post the card through the host's webhook (flavrpromo/host_webhooks.py); None = couldn't,
        so post_start posts it as the bot instead."""
        if not key or self.host_hooks is None or not host_webhooks.enabled(self.store):
            return None
        wh = await self.host_hooks.get(channel, key)
        if wh is None:
            return None
        try:
            return await wh.send(content=self._unprefix(content) or discord.utils.MISSING,
                                 embed=self.live_embed(person, session, live_on, as_host=True),
                                 allowed_mentions=NO_PINGS, wait=True)
        except discord.HTTPException as e:
            log.info("go-live post as %s in %s failed, posting as the bot: %s", key, channel.id, e)
            return None

    async def _start_here(self, person, session, live_on) -> Tuple[str, str]:
        """One server's go-live card (``post_start`` runs this once per server, "as" that server), in
        every place talent.live_channels picks: the group's live channel and
        the person's own talent channel (either can be switched off per person). Returns the first
        post (the watcher saves it as post_channel / post_message); the others are saved in the
        session's extra_posts, so post_change / post_end update every copy."""
        main = main_platform(person, live_on)
        if not person.get("is_owner") and self.store.is_home():
            self.pinger.friend_live(person["name"], PLATFORM_ICONS.get(main, main))
        segs_now = self.store.segments(session["id"]) if session.get("id") else []
        await self._look_up(segs_now[-1]["game"] if segs_now else str(session.get("game") or ""))
        # the host (when /host setup on): chosen once per stream and saved, so every edit keeps them
        content, key = None, ""
        if hosts.enabled(self.store):
            key = hosts.choose(self.store)
            segs = self.store.segments(session["id"]) if session.get("id") else []
            game = segs[-1]["game"] if segs else str(session.get("game") or "")
            content = self._host_say(key, "start", person, game, segs[-1]["tag"] if segs else "") or None
            # a merch drop / last day / sponsored stream the hosts may mention: one more line from the same host
            # (flavrpromo/merch.py host_promo → hosts.promo_line; sponsors only with "hosts may mention it")
            slot, blanks = merch.host_promo(self.store, int(person.get("id") or 0), self._promo_day(session))
            extra = hosts.promo_line(key, slot, discord.utils.escape_markdown(person["name"]),
                                     {k: discord.utils.escape_markdown(v) for k, v in blanks.items()}) if slot else ""
            if content and extra:
                content = (content + " " + extra)[:2000]
            session = {**session, "host": key, "host_game": game}
            if session.get("id"):
                self.store.update_session(session["id"], host=key, host_game=game)
        posted: List[List[str]] = []
        for channel_id in talent.live_channels(self.store, person):
            channel = self.get_channel(int(channel_id))
            if channel is None:
                continue
            try:
                msg = await self._post_as_host(channel, key, content, person, session, live_on) or \
                    await channel.send(content=content, embed=self.live_embed(person, session, live_on),
                                       files=self._host_face(key), allowed_mentions=NO_PINGS)
            except discord.HTTPException as e:
                log.warning("go-live post in %s failed: %s", channel_id, e)
                continue
            posted.append([str(channel.id), str(msg.id)])
        if not posted:
            return "", ""
        if len(posted) > 1 and session.get("id"):
            self.store.update_session(session["id"], extra_posts=posted[1:])
        return posted[0][0], posted[0][1]

    async def _messages(self, session) -> List[discord.Message]:
        """Every copy of a session's go-live card that still exists (main post + extra_posts)."""
        pairs = [[session.get("post_channel"), session.get("post_message")]]
        try:
            pairs += json.loads(session.get("extra_posts") or "[]") if isinstance(session.get("extra_posts"), str) \
                else list(session.get("extra_posts") or [])
        except ValueError:
            pass
        out = []
        for channel_id, message_id in pairs:
            if not channel_id or not message_id:
                continue
            channel = self.get_channel(int(channel_id))
            if channel is None:
                continue
            try:
                out.append(await channel.fetch_message(int(message_id)))
            except discord.HTTPException:
                continue
        return out

    async def _change_here(self, person, session, live_on) -> None:
        segs_now = self.store.segments(session["id"]) if session.get("id") else []
        await self._look_up(segs_now[-1]["game"] if segs_now else "")
        kw: Dict[str, Any] = {}
        key = self._host_of(session)
        if key and session.get("id"):
            # a new host line only when the game changed since their last line (sessions.host_game)
            segs = self.store.segments(session["id"])
            game = segs[-1]["game"] if segs else ""
            if game and game.lower() != str(session.get("host_game") or "").lower():
                said = self._host_say(key, "change", person, game, segs[-1]["tag"])
                if said:
                    kw["content"] = said
                self.store.update_session(session["id"], host_game=game)
        for msg in await self._messages(session):
            mkw = dict(kw)
            # a stream reopened after its end (flavrpromo/watcher.py: back within RESTART_GRACE) still
            # carries the host's recap picture from _end_here: drop it, keep any other attachment
            att = getattr(msg, "attachments", None) or []
            if any(x.filename == "recap.png" for x in att):
                mkw["attachments"] = [x for x in att if x.filename != "recap.png"]
            await self._edit(msg, embed=self.live_embed(person, session, live_on), **mkw)

    async def _edit(self, msg: discord.Message, **kw: Any) -> None:
        """Edit one go-live card; a card that can't be edited is skipped. That's a card FlaVR Bot posted
        before the split (2026-11-20): bots can only edit their own messages, so a stream that was live
        during the switch keeps its old card as it was. A card posted as the host is edited through that
        host's webhook (only it may), without the speaker part and the card's author line."""
        wh = await self.host_hooks.owner_of(msg) if self.host_hooks is not None else None
        if wh is not None:
            if "content" in kw:
                kw["content"] = self._unprefix(kw["content"])
            if kw.get("embed") is not None:
                kw["embed"].remove_author()
            try:
                await wh.edit_message(msg.id, allowed_mentions=NO_PINGS, **kw)
            except discord.HTTPException as e:
                log.info("couldn't edit a host's go-live card: %s", e)
            return
        if self.user is not None and msg.author.id != self.user.id:
            return
        try:
            await msg.edit(allowed_mentions=NO_PINGS, **kw)
        except discord.HTTPException as e:
            log.info("couldn't edit a go-live card: %s", e)

    async def _recap_png(self, key: str, person: Dict[str, Any], session: Dict[str, Any], said: str,
                         signoff_text: str) -> Optional[bytes]:
        """The host's end-of-stream recap picture (flavrpromo/host_cards.py ``recap``, owner 2026-11-21):
        None when hosts are off for this stream, the setting is off (kv host_recap_card, default on;
        settings page, Hosts), or there's no Chromium. Uses the calendar's Chromium and picture cache."""
        cal = self.calendar
        if not key or self.store.get("host_recap_card") is False or cal is None or getattr(cal, "shooter", None) is None:
            return None
        start, end = float(session["started_at"]), float(session["ended_at"])
        tz = cal.tz
        a = datetime.fromtimestamp(start, tz)
        from .render import clock
        segs = self.store.segments(session["id"]) if session.get("id") else []
        played = [{"game": x["game"], "tag": games.label(x["tag"]),
                   "length": hosts.length_words(float(x["ended_at"] or end) - float(x["started_at"]))} for x in segs]
        try:
            plats = json.loads(session.get("platforms") or "[]") if isinstance(session.get("platforms"), str) \
                else list(session.get("platforms") or [])
        except ValueError:
            plats = []
        thumb_url = session.get("vod_thumb") or session.get("thumb") or ""
        avatar_url = next((x.get("avatar") for x in person.get("accounts") or [] if x.get("avatar")), "")
        for u in (thumb_url, avatar_url):
            if u:
                await cal.images.fetch(u)
        speak = hosts.speaker(key) + " "
        r = {"name": person["name"], "title": session.get("title") or "", "length": hosts.length_words(end - start),
             "length_s": end - start, "when": f"{a:%a} {a:%b} {a.day} · {clock(start, tz)} – {clock(end, tz)}",
             "played": played, "platforms": plats, "viewers": int(session.get("viewers") or 0),
             "signoff": signoff_text, "vod": bool(session.get("vod_url")),
             "thumb": cal.images.data_url(thumb_url), "avatar": cal.images.data_url(avatar_url),
             "line": said[len(speak):] if said.startswith(speak) else said}
        try:
            return await cal.shooter.png(host_cards.recap(key, r, random.random() < 0.5))
        except Exception as e:
            log.warning("recap picture failed: %s", e)
            return None

    def _recap_for_site(self, session_id: Any, png: bytes) -> None:
        """Keep the wrap picture for the website too (Sen 2026-12-10): DATA_DIR/site_auto under the
        name sitelink.recap_key gives it, so the next push puts it on that finished stream (the group
        page's "Recently" row and the calendar card). Only with the website link on."""
        from pathlib import Path
        from . import sitelink
        if not sitelink.SiteLink.on(self.settings):
            return
        try:
            auto = sitelink.AutoPictures(Path(self.settings.data_dir) / "site_auto")
            auto.save(auto.name(sitelink.recap_key(session_id)), png)
        except OSError as e:
            log.info("couldn't keep the wrap picture for the website: %s", e)

    async def _end_here(self, person, session, line) -> None:
        """One server's "was live" edit. ``line``: the sign-off line ``post_end`` picked (or None)."""
        # the host's closing line; when it reads out the sign-off line, the card doesn't repeat it
        kw: Dict[str, Any] = {}
        key = self._host_of(session)
        if key:
            said = self._host_say(key, "end", person, length_s=float(session["ended_at"]) - float(session["started_at"]),
                                  signoff_text=signoff.text(line) if line is not None else "")
            if said:
                kw["content"] = said
                if line is not None and signoff.text(line) in said:
                    line = None
        # the host's recap picture takes the stream picture's place on the card (sign-off shown on it too)
        recap = await self._recap_png(key, person, session, kw.get("content") or "",
                                      signoff.text(line) if line is not None else "") if key else None
        if recap and session.get("id"):
            self._recap_for_site(session["id"], recap)
        for msg in await self._messages(session):
            e = msg.embeds[0] if msg.embeds else discord.Embed()
            e.title = f"{person['name']} was live"
            e.colour = ENDED_COLOUR
            # the live fields "Playing" / "Earlier" become one "Played" line, every game in order
            kept = [f for f in e.fields if f.name not in ("Playing", "Earlier", "Played")]
            e.clear_fields()
            for f in kept:
                e.add_field(name=f.name, value=f.value, inline=f.inline)
            trail = games.played(self.store, session.get("id"), session.get("ended_at"))
            if trail:
                e.add_field(name="Played", value=trail[:1024], inline=False)
            e.set_footer(text=f"Live for {length(float(session['ended_at']) - float(session['started_at']))}")
            # the VOD the watcher found (flavrpromo/watcher.py find_vod: Twitch archive / YouTube stream page)
            if session.get("vod_url"):
                e.add_field(name="VOD", value=f"[Watch the VOD]({session['vod_url']})", inline=False)
            if line is not None:
                # their sign-off line (flavrpromo/signoff.py; one per stream, never the same twice in a row)
                e.add_field(name="\u200b", value=f"*{signoff.text(line)}*"[:1024], inline=False)
            mkw = dict(kw)
            if recap:
                e.set_image(url="attachment://recap.png")
                # keep the card's other attachments (the host's face on a bot post), add the picture
                keep = [x for x in getattr(msg, "attachments", None) or [] if x.filename != "recap.png"]
                mkw["attachments"] = keep + [discord.File(io.BytesIO(recap), filename="recap.png")]
            await self._edit(msg, embed=e, **mkw)

    # ── commands ───────────────────────────────────────────────────────
    def _register(self) -> None:
        tree = self.tree
        bot = self

        async def owner_only(inter: discord.Interaction) -> bool:
            if bot.is_owner_id(inter.user):
                return True
            await inter.response.send_message("Only the streamer can use this.", ephemeral=True)
            return False

        async def managers_only(inter: discord.Interaction) -> bool:
            if bot.may_manage(inter):
                return True
            await inter.response.send_message("Only the streamer or people with Manage Server can use this.",
                                              ephemeral=True)
            return False

        @tree.command(name="status", description="The go-live watcher and this PC (owner only)")
        async def status(inter: discord.Interaction):
            # Stream Core's side of /status stayed in FlaVR Bot (split 2026-11-20)
            if not await owner_only(inter):
                return
            lines = []
            si = sysinfo.info(bot.settings.data_dir)
            if si:
                up = length(si.get("uptime_sec", 0))
                lines.append(f"**This PC:** up {up} · load {si.get('load', '?')} · "
                             f"{si.get('disk_free_gb', '?')} GB free ({si.get('disk_used_pct', '?')}% used)")
            ws = bot.watcher.status()
            parts = []
            for p, s in ws["platforms"].items():
                mark = "⚠️" if s["error"] else ("✅" if s["ready"] else "➖ no key")
                parts.append(f"{p.title()} {mark} {ago(s['last_check']) if s['ready'] else ''}".strip())
            lines.append(f"**Watcher:** {ws['people']} people · " + " · ".join(parts))
            data = ws.get("data")           # only with two containers (flavrpromo/link.py RemoteWatcher.status)
            if data is not None and not data["alive"]:
                since = f"last heard from {length(data['age'])} ago" if data["age"] is not None else "it has never reported"
                lines.append(f"⚠️ **The data container isn't running** ({since}): nobody shows as live and no go-live "
                             "cards are posted until it is. Portainer → Containers → flavr-promo-data.")
            live = bot.store.live_now()
            lines.append(f"**Live now:** {len(live)}")
            await inter.response.send_message("\n".join(lines), ephemeral=True)

        pings = app_commands.Group(name="pings", description="DMs from FlaVR Promo: friends live, calendar, share text (owner only)")

        @pings.command(name="view", description="Which pings are on, and quiet hours")
        async def pings_view(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            sw = bot.pinger.switches()
            a, b = bot.pinger.quiet
            lines = [f"{'✅' if sw[k] else '➖'} `{k}`: {label}" for k, (label, _) in KINDS.items()]
            lines.append(f"Quiet hours: {a}:00 to {b}:00 ({bot.settings.timezone})" if a != b else "Quiet hours: off")
            await inter.response.send_message("\n".join(lines), ephemeral=True)

        @pings.command(name="set", description="Switch one kind of ping on or off")
        @app_commands.choices(kind=[app_commands.Choice(name=f"{k}: {v[0]}"[:100], value=k) for k, v in KINDS.items()])
        async def pings_set(inter: discord.Interaction, kind: app_commands.Choice[str], on: bool):
            if not await owner_only(inter):
                return
            bot.pinger.set(kind.value, on)
            await inter.response.send_message(f"`{kind.value}` pings {'on' if on else 'off'}.", ephemeral=True)

        @pings.command(name="quiet", description="Quiet hours (0-23); the same number twice turns them off")
        async def pings_quiet(inter: discord.Interaction, start: app_commands.Range[int, 0, 23],
                              end: app_commands.Range[int, 0, 23]):
            if not await owner_only(inter):
                return
            bot.pinger.set_quiet(start, end)
            await inter.response.send_message("Quiet hours off." if start == end else
                                              f"Quiet hours {start}:00 to {end}:00. (While the watcher sees you live, they never apply.)",
                                              ephemeral=True)

        tree.add_command(pings)


        @tree.command(name="live", description="Who's live right now")
        async def live(inter: discord.Interaction):
            rows = bot.store.live_now()
            here = talent.person_for_channel(bot.store, inter.channel_id)     # in a talent channel: only them
            if here:
                rows = [r for r in rows if r["person_id"] == here["id"]]
            if not rows:
                await inter.response.send_message(f"{here['name']} isn't live right now." if here else
                                                  "Nobody on the list is live right now.", ephemeral=True)
                return
            lines = [f"🔴 **{r['name']}** for {length(time.time() - float(r['started_at']))}: [{r['title'] or 'live'}]({r['url']})"
                     for r in rows]
            await inter.response.send_message("\n".join(lines)[:1900], allowed_mentions=NO_PINGS, suppress_embeds=True)

        @tree.command(name="schedule", description="Upcoming streams (Twitch schedule and YouTube scheduled streams)")
        async def schedule(inter: discord.Interaction, name: Optional[str] = None):
            people = bot.store.people()
            # no name: the person whose talent channel this is (flavrpromo/talent.py), else the owner
            here = talent.person_for_channel(bot.store, inter.channel_id)
            person = (bot.store.person(name) if name else here or next((p for p in people if p["is_owner"]), None))
            if not person:
                await inter.response.send_message("Who? Add them with /friend add (or mark yourself with owner: True).",
                                                  ephemeral=True)
                return
            await inter.response.defer()
            items = await bot.watcher.schedule(person)
            if not items:
                await inter.followup.send(f"Nothing scheduled for {person['name']}.", allowed_mentions=NO_PINGS)
                return
            lines = [f"<t:{int(s['at'])}:F> (<t:{int(s['at'])}:R>) {PLATFORM_ICONS.get(s['platform'], '')}: "
                     f"{s.get('title') or 'stream'}" + (f" · {s['game']}" if s.get("game") else "") for s in items[:10]]
            await inter.followup.send(f"**{person['name']}**\n" + "\n".join(lines), allowed_mentions=NO_PINGS)

        friend = app_commands.Group(name="friend", description="People the go-live watcher follows")
        plat_choices = [app_commands.Choice(name=p.title(), value=p) for p in PLATFORMS]
        # groups come from flavrpromo/groups.py (FlaVR, Friends + /group add ones), so the group option is
        # typed with suggestions (autocomplete) instead of a fixed list
        async def group_auto(inter: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
            cur = current.lower()
            return [app_commands.Choice(name=g["name"], value=k) for k, g in groups.all_groups().items()
                    if cur in k or cur in g["name"].lower()][:25]

        async def pick_group(inter: discord.Interaction, text: Optional[str]) -> Optional[str]:
            """The group key for what was typed (blank = FlaVR); answers "no such group" and returns None."""
            g = groups.find(text)
            if g is None:
                await inter.response.send_message(f"There's no group called {text}. /group list shows them; "
                                                  "/group add makes one.", ephemeral=True)
            return g

        @friend.command(name="add", description="Follow a channel (adds the person if new)")
        @app_commands.choices(platform=plat_choices)
        @app_commands.autocomplete(group=group_auto)
        async def friend_add(inter: discord.Interaction, name: str, platform: app_commands.Choice[str], handle: str,
                             group: Optional[str] = None, owner: bool = False):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            handle = handle.strip()
            # a name that can't be a channel (a space, a slash, a whole link) would make the platform refuse the
            # watcher's whole batch (flavrpromo/platforms handle_ok, helper scan 2026-12-17)
            if not handle_ok(platform.value, handle):
                await inter.response.send_message(
                    f"`{handle}` doesn't look like a {platform.name} channel name: just the name (letters, numbers, _), "
                    "or for YouTube @name or the UC... channel id, not a link.", ephemeral=True)
                return
            # The master list (flavrpromo/store.py): a channel another server already follows belongs to
            # ONE person, so this server follows that person instead of adding the channel twice.
            has = bot.store.account_owner(platform.value, handle)
            known = bot.store.person_anywhere(name)
            if has is not None and (known is None or known["id"] != has):
                other = next((p for p in bot.store.everyone() if p["id"] == has), None)
                if other is None or bot.store.person_by_id(has) is not None:
                    await inter.response.send_message(f"{platform.name} {handle} is already on the list"
                                                      + (f" as {other['name']}." if other else "."), ephemeral=True)
                    return
                bot.store.follow(has, g, added_by=str(inter.user))
                await inter.response.send_message(f"{platform.name} {handle} is already known as **{other['name']}**, "
                                                  f"so this server now follows them under that name.", ephemeral=True)
                return
            # the ⭐ owner mark is one value for the whole bot (it drives the owner's quiet hours): only
            # the home server or the bot's owner sets it
            owner = owner and (bot.store.is_home() or bot.is_owner_id(inter.user))
            if known is not None and bot.store.person_by_id(known["id"]) is None and has is None \
                    and not bot.is_owner_id(inter.user):
                # someone by that name is followed elsewhere, but this is a channel they don't have: a
                # different streamer with the same name, or a new channel only the owner should add
                await inter.response.send_message(
                    f"Another server already follows someone called {known['name']}, without that channel. "
                    "Use a different name if this is someone else, or ask the bot's owner to add the channel.",
                    ephemeral=True)
                return
            pid = bot.store.add_person(name, g, owner, str(inter.user))
            if has == pid:
                await inter.response.send_message(f"Following {name}: {platform.name} {handle} was already on the list.",
                                                  ephemeral=True)
                return
            if not bot.store.add_account(pid, platform.value, handle):
                await inter.response.send_message(f"{platform.name} {handle} is already on the list.", ephemeral=True)
                return
            await inter.response.send_message(f"Following {name} on {platform.name} ({handle}). "
                                              "The first check runs within a few minutes.", ephemeral=True)

        @friend.command(name="remove", description="Stop following someone (all their channels)")
        async def friend_remove(inter: discord.Interaction, name: str):
            if not await managers_only(inter):
                return
            ok = bot.store.remove_person(name)
            await inter.response.send_message(f"Removed {name}." if ok else f"No one called {name}.", ephemeral=True)

        async def person_auto(inter: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
            # names typed with suggestions for /friend edit and /friend drop
            cur = current.lower()
            return [app_commands.Choice(name=p["name"][:100], value=p["name"][:100])
                    for p in bot.store.people() if cur in p["name"].lower()][:25]

        @friend.command(name="edit", description="Change someone's channel on a platform (adds it if they have none)")
        @app_commands.choices(platform=plat_choices)
        @app_commands.autocomplete(name=person_auto)
        @app_commands.describe(handle="The new channel: @handle, channel name, or YouTube channel id (UC...)")
        async def friend_edit(inter: discord.Interaction, name: str, platform: app_commands.Choice[str], handle: str):
            # store.change_account: the watcher looks the new channel up at its next check
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}. /friend list shows everyone.", ephemeral=True)
                return
            what = bot.store.change_account(p["id"], platform.value, handle.strip())
            if what == "taken":
                await inter.response.send_message(f"{platform.name} {handle} already belongs to someone else on the list.",
                                                  ephemeral=True)
                return
            await inter.response.send_message(
                f"{p['name']}'s {platform.name} is now {handle.strip()}" + (" (added)" if what == "added" else "")
                + ". The bot looks it up at its next check, within a few minutes.", ephemeral=True)

        @friend.command(name="drop", description="Stop following one of someone's platforms (keeps the others)")
        @app_commands.choices(platform=plat_choices)
        @app_commands.autocomplete(name=person_auto)
        async def friend_drop(inter: discord.Interaction, name: str, platform: app_commands.Choice[str]):
            # store.remove_account: past streams stay on the calendar, upcoming ones from it go
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}. /friend list shows everyone.", ephemeral=True)
                return
            if not any(a["platform"] == platform.value for a in p["accounts"]):
                await inter.response.send_message(f"{p['name']} has no {platform.name} on the list.", ephemeral=True)
                return
            if len(p["accounts"]) == 1:
                await inter.response.send_message(f"That's {p['name']}'s only platform. To stop following them, use "
                                                  "/friend remove; to switch channels, /friend edit.", ephemeral=True)
                return
            bot.store.remove_account(p["id"], platform.value)
            left = ", ".join(a["platform"].title() for a in p["accounts"] if a["platform"] != platform.value)
            await inter.response.send_message(f"No longer following {p['name']} on {platform.name}. Still on: {left}.",
                                              ephemeral=True)

        @friend.command(name="main", description="Which platform a person's posts link to first")
        @app_commands.choices(platform=plat_choices)
        async def friend_main(inter: discord.Interaction, name: str, platform: app_commands.Choice[str]):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            bot.store.set_main(p["id"], platform.value)
            await inter.response.send_message(f"{name}'s posts now lead with {platform.name}.", ephemeral=True)

        @friend.command(name="list", description="Everyone the watcher follows")
        async def friend_list(inter: discord.Interaction):
            people = bot.store.people()
            if not people:
                await inter.response.send_message("Nobody yet. Add people with /friend add or /friend import.", ephemeral=True)
                return
            lines = []
            for g in groups.keys():
                rows = [p for p in people if p["grp"] == g]
                if rows:
                    lines.append(f"**{groups.name(g)}** ({len(rows)})")
                    for p in rows:
                        accs = ", ".join(f"{a['platform']}:{a['handle']}" + ("" if a["platform_id"] else " (not found yet)")
                                         for a in p["accounts"])
                        lines.append(f"• {p['name']}{' ⭐' if p['is_owner'] else ''}: {accs}")
            await inter.response.send_message("\n".join(lines)[:1900], ephemeral=True)

        @friend.command(name="import", description="Add many: one line each, 'Name, platform, handle, group'")
        async def friend_import(inter: discord.Interaction, lines: str):
            if not await managers_only(inter):
                return
            # Discord's text box keeps line breaks out of slash options, so ";" also separates lines
            rows = parse_import(lines.replace(";", "\n"))
            added = 0
            for name, plat, handle, group in rows:
                has = bot.store.account_owner(plat, handle)
                if has is not None:
                    # known on the master list (maybe from another server): follow that person here
                    added += bot.store.follow(has, group, added_by=str(inter.user))
                    continue
                known = bot.store.person_anywhere(name)
                if known is not None and bot.store.person_by_id(known["id"]) is None and not bot.is_owner_id(inter.user):
                    continue                # same name as someone another server follows: skipped (see /friend add)
                pid = bot.store.add_person(name, group, False, str(inter.user))
                added += bot.store.add_account(pid, plat, handle)
            await inter.response.send_message(f"Added {added} channel(s) from {len(rows)} line(s). "
                                              "Example line: `Lulu, youtube, @luluteala, flavr` (separate lines with ;).",
                                              ephemeral=True)

        day_choices = [app_commands.Choice(name=d.title(), value=i) for i, d in enumerate(DAY_NAMES)]

        @friend.command(name="schedule", description="A regular weekly stream time by hand (for the calendar)")
        @app_commands.choices(day=day_choices)
        @app_commands.describe(time="Like 7 PM or 19:30, in the bot's time zone (TZ)", title="Optional, e.g. the game")
        async def friend_schedule(inter: discord.Interaction, name: str, day: app_commands.Choice[int], time: str,
                                  title: Optional[str] = None):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            minute = parse_time(time)
            if not p or minute is None:
                await inter.response.send_message(f"No one called {name}." if not p else
                                                  "Couldn't read that time. Try 7 PM or 19:30.", ephemeral=True)
                return
            bot.store.add_manual(p["id"], day.value, minute, (title or "").strip()[:100])
            if bot.calendar:
                bot.calendar.poke()
            await inter.response.send_message(f"{p['name']} is on the calendar every {day.name} at {time.strip()} "
                                              f"({bot.settings.timezone}).", ephemeral=True)

        @friend.command(name="unschedule", description="Remove someone's hand-set weekly times")
        async def friend_unschedule(inter: discord.Interaction, name: str):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            n = bot.store.clear_manual(p["id"]) if p else 0
            if bot.calendar:
                bot.calendar.poke()
            await inter.response.send_message(f"Removed {n} weekly time(s) for {name}." if p else f"No one called {name}.",
                                              ephemeral=True)

        @friend.command(name="hide", description="Keep someone off the calendar and recap (still watched)")
        async def friend_hide(inter: discord.Interaction, name: str, hidden: bool = True):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            bot.store.set_hidden(p["id"], hidden)
            if bot.calendar:
                bot.calendar.poke()
            await inter.response.send_message(f"{p['name']} is {'off' if hidden else 'back on'} the calendar.",
                                              ephemeral=True)

        @friend.command(name="x", description="Their X / Twitter handle, so the copy-ready X text tags them")
        @app_commands.describe(handle="Like @luluteala; - removes it")
        async def friend_x(inter: discord.Interaction, name: str, handle: str):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            h = "" if handle.strip() in ("-", "none", "") else handle.strip().lstrip("@")
            if h and not re.fullmatch(r"\w{1,15}", h):
                await inter.response.send_message("That isn't an X handle (letters, numbers and _ only, 15 at most).",
                                                  ephemeral=True)
                return
            bot.store.set_x(p["id"], h)
            await inter.response.send_message(f"{p['name']} is tagged as @{h} in the X text." if h else
                                              f"{p['name']} is written by name in the X text.", ephemeral=True)

        @friend.command(name="group", description="Move someone to another group (FlaVR, Friends or one of yours)")
        @app_commands.autocomplete(group=group_auto)
        async def friend_group(inter: discord.Interaction, name: str, group: str):
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            bot.store.set_group(p["id"], g)
            if bot.calendar:
                bot.calendar.poke()
            await inter.response.send_message(f"{p['name']} is in {groups.name(g)} now.", ephemeral=True)

        @friend.command(name="game", description="Set someone's game now (YouTube shows none); or their own word for a game")
        @app_commands.autocomplete(name=person_auto)
        @app_commands.describe(game="Like Valheim; remembered with the stream's title, so that title means it again",
                               words="Optional: their own word(s) for this game in titles, like cooking (game - forgets them)")
        async def friend_game(inter: discord.Interaction, name: str, game: str, words: Optional[str] = None):
            # flavrpromo/games.py: a new segment with its history tag, then the live card is edited; the
            # stream's title → game is remembered (kv title_games.<id>), and ``words`` (kv game_words.<id>)
            if not await managers_only(inter):
                return
            p = bot.store.person(name)
            game = " ".join(game.split())[:100]
            if not p or not game:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            said = []
            if words:
                forget = game == "-"
                kept = games.set_words(bot.store, p["id"], words, "" if forget else game)
                said.append(("Forgot" if forget else "Noted") + f" “{kept}”" + ("" if forget else f" = {game}")
                            + f" in {p['name']}'s titles." if kept else "Those words are too short (3+ letters).")
                if forget:
                    await inter.response.send_message(" ".join(said), ephemeral=True, allowed_mentions=NO_PINGS)
                    return
            s = bot.store.open_session(p["id"])
            if not s:
                said.append(f"{p['name']} isn't live right now, so no stream changed.")
                await inter.response.send_message(" ".join(said), ephemeral=True, allowed_mentions=NO_PINGS)
                return
            bot.store.update_session(s["id"], game=game)
            games.track(bot.store, s["id"], p["id"], game, time.time())
            games.remember_fix(bot.store, p["id"], s.get("title") or "", game)
            live_on = bot.watcher.live_on(p)
            if live_on:
                await bot.post_change(p, {**s, "game": game}, live_on)
            tag = games.now_playing(bot.store, s["id"]).get("tag")
            said.append(f"{p['name']} is playing {game}" + (f" ({tag})." if tag else "."))
            await inter.response.send_message(" ".join(said), ephemeral=True, allowed_mentions=NO_PINGS)

        @friend.command(name="games", description="Someone's games: how many streams each, and when last")
        @app_commands.autocomplete(name=person_auto)
        async def friend_games(inter: discord.Interaction, name: str):
            p = bot.store.person(name)
            if not p:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            rows = games.history(bot.store, p["id"], limit=15)
            if not rows:
                await inter.response.send_message(f"No games seen for {p['name']} yet.", ephemeral=True)
                return
            lines = [f"**{discord.utils.escape_markdown(r['game'])}**: {r['streams']} stream(s), last <t:{int(r['last'])}:R>"
                     for r in rows]
            words = bot.store.get(f"game_words.{p['id']}") or {}       # /friend game words: (games.py)
            if words:
                lines.append("Their words: " + ", ".join(f"“{w}” = {discord.utils.escape_markdown(g)}"
                                                         for w, g in sorted(words.items())))
            await inter.response.send_message(f"{p['name']}'s games\n" + "\n".join(lines), ephemeral=True,
                                              allowed_mentions=NO_PINGS)

        # /friend signoff add|remove|list (flavrpromo/signoff.py)
        signoff.register_friend(friend, bot, managers_only, person_auto)
        # /friend promo add|remove|list: someone's merch drops and sponsors (flavrpromo/merch.py)
        merch.register_friend(friend, bot, managers_only, person_auto)
        tree.add_command(friend)

        # /group: make your own groups next to FlaVR and Friends (flavrpromo/groups.py keeps the list).
        # Each group gets its own go-live channel, calendar post, recap and share text once its channels
        # are picked with /setup live-channel and /setup calendar-channel.
        group_cmd = app_commands.Group(name="group", description="Groups of people (owner or Manage Server)")

        @group_cmd.command(name="add", description="Make a new group next to FlaVR and Friends")
        @app_commands.describe(name="Shown on the calendar, e.g. Art Pals", colour="Like #ff8800 (default teal)")
        async def group_add(inter: discord.Interaction, name: str, colour: Optional[str] = None):
            if not await managers_only(inter):
                return
            col = groups.parse_colour(colour) if colour else "#2ae0d4"
            if col is None:
                await inter.response.send_message("That isn't a colour. Try #ff8800.", ephemeral=True)
                return
            key = groups.add(name, col)
            if not key:
                why = ("That name is taken." if groups.find(name, default="") or groups.slug(name) in groups.keys()
                       else f"There are already {groups.MAX_GROUPS} groups." if groups.slug(name)
                       else "The name needs a letter or number.")
                await inter.response.send_message(why, ephemeral=True)
                return
            await inter.response.send_message(
                f"Made **{groups.name(key)}**. Next: put people in it with /friend add or /friend group, then pick "
                "its channels with /setup live-channel and /setup calendar-channel.", ephemeral=True)

        @group_cmd.command(name="edit", description="Rename a group or change its colour (FlaVR and Friends too)")
        @app_commands.autocomplete(group=group_auto)
        @app_commands.describe(colour="Like #ff8800")
        async def group_edit(inter: discord.Interaction, group: str, name: Optional[str] = None,
                             colour: Optional[str] = None):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            col = groups.parse_colour(colour) if colour else None
            if colour and col is None:
                await inter.response.send_message("That isn't a colour. Try #ff8800.", ephemeral=True)
                return
            other = groups.find(name, default="") if name else ""
            if other and other != g:
                await inter.response.send_message("Another group already has that name.", ephemeral=True)
                return
            groups.update(g, name, col)
            if bot.calendar:
                bot.calendar.poke()                 # redraw the board with the new name / colour
            await inter.response.send_message(f"**{groups.name(g)}** is {groups.colour(g)}.", ephemeral=True)

        @group_cmd.command(name="remove", description="Delete one of your groups (its people move to Friends)")
        @app_commands.autocomplete(group=group_auto)
        async def group_remove(inter: discord.Interaction, group: str):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            shown = groups.name(g)
            if not groups.remove(g):
                await inter.response.send_message("FlaVR, Friends and Community stay (you can rename them with /group edit, "
                                                  "or keep one off the website with /group website).",
                                                  ephemeral=True)
                return
            moved = bot.store.move_group(g, "friends")
            for k in ("live_channel", "calendar_channel", "calendar_post"):
                bot.store.delete(f"{k}.{g}")        # its channels and post are forgotten (the post stays up)
            await inter.response.send_message(f"Removed {shown}; {moved} person/people moved to Friends.",
                                              ephemeral=True)

        # /group website: show or hide a group on the website (groups.EXTRAS "site_hidden", Sen
        # 2026-12-10). Sent with the next website push (sitelink.build_snapshot); the website's group
        # page has the same switch. Discord posts for the group carry on either way.
        @group_cmd.command(name="website", description="Show or hide a group on the website (FlaVR, Friends and Community too)")
        @app_commands.autocomplete(group=group_auto)
        @app_commands.describe(shown="On = on the website, Off = hidden from every website page")
        async def group_website(inter: discord.Interaction, group: str, shown: bool):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            groups.update(g, site_hidden=not shown)
            await inter.response.send_message(
                f"**{groups.name(g)}** is {'on the website again' if shown else 'hidden from the website'} "
                "after the next website update (a few minutes). Discord posts carry on as before.", ephemeral=True)

        @group_cmd.command(name="list", description="All groups, how many people, and their channels")
        async def group_list(inter: discord.Interaction):
            people = bot.store.people()
            lines = []
            for k, info in groups.all_groups().items():
                n = sum(1 for p in people if p["grp"] == k)
                live_ch, cal_ch = bot.store.get(f"live_channel.{k}"), bot.store.get(f"calendar_channel.{k}")
                lines.append(f"**{info['name']}** ({info['colour']}{', built in' if info['builtin'] else ''}"
                             f"{', hidden from the website' if info.get('site_hidden') else ''}): "
                             f"{n} people · go-live {f'<#{live_ch}>' if live_ch else 'not set'} · "
                             f"calendar {f'<#{cal_ch}>' if cal_ch else 'not set'}")
            await inter.response.send_message("\n".join(lines)[:1900], ephemeral=True, allowed_mentions=NO_PINGS)

        tree.add_command(group_cmd)

        calendar = app_commands.Group(name="calendar", description="The weekly stream calendar")
        style_choices = [app_commands.Choice(name=label, value=k) for k, (label, _) in X_STYLES.items()]
        week_choices = [app_commands.Choice(name="This week", value=0), app_commands.Choice(name="Next week", value=1),
                        app_commands.Choice(name="Last week (recap)", value=-1)]
        # the reviews (flavrpromo/calendar.py REVIEWS): Friday's Mon-Thu, Monday's Fri-Sun; the newest one
        review_choices = [app_commands.Choice(name=n, value=k) for k, n in REVIEW_NAMES.items()]

        focus_choices = [app_commands.Choice(name=n, value=v) for n, v in
                         [("Today", "today"), ("Tomorrow", "tomorrow"), ("This weekend (Fri to Sun)", "weekend")] +
                         [(d.title(), d) for d in focus.WEEKDAYS]]

        async def show_focus(inter: discord.Interaction, when: str, group: Optional[str], post: bool,
                             channel_id: str = "") -> None:
            """Just today / tomorrow / the weekend / a weekday (flavrpromo/focus.py): picture + list.
            Used by /calendar focus, and by /calendar view and /calendar post when their ``when`` is picked.
            In a talent channel (no group typed) only that person. ``post``: for everyone, in this channel,
            or in ``channel_id`` (/calendar post: the group's calendar channel)."""
            here = talent.person_for_channel(bot.store, inter.channel_id) if not group else None
            g = here.get("grp") or groups.default_key() if here else await pick_group(inter, group)
            if g is None:
                return
            await inter.response.defer(ephemeral=not post or bool(channel_id), thinking=True)
            label, dates = focus.pick_days(when, bot.calendar.clock(), bot.calendar.tz)
            f = focus.build(bot.calendar, g, label, dates, here["id"] if here else 0)
            png = await focus.png(bot.calendar, f)
            name = f"{when}.png"
            data = focus.embed(f, here["name"] if here else "")
            if channel_id:
                ok = await bot.cal_send(channel_id, data, png, name)
                await inter.followup.send("Posted." if ok else "Couldn't post in the calendar channel (deleted, or the "
                                          "bot can't write there).", ephemeral=True)
                return
            files = [discord.File(io.BytesIO(png), filename=name)] if png else []
            await inter.followup.send(embed=make_embed(data, name if png else ""),
                                      files=files, ephemeral=not post, allowed_mentions=NO_PINGS)

        async def show_review(inter: discord.Interaction, label: str, group: Optional[str], channel_id: str = "") -> None:
            """The newest week (Mon-Thu) or weekend (Fri-Sun) review: picture + list with its videos.
            Only to you, or posted in ``channel_id`` (/calendar post review:)."""
            g = await pick_group(inter, group)
            if g is None:
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            from .calendar_post import embed as cal_embed
            w, png = await bot.calendar.review_png(g, label)
            name = f"{label}-review.png"
            if channel_id:
                ok = await bot.cal_send(channel_id, cal_embed(w), png, name)
                await inter.followup.send("Posted." if ok else "Couldn't post in the calendar channel.", ephemeral=True)
                return
            files = [discord.File(io.BytesIO(png), filename=name)] if png else []
            await inter.followup.send(embed=make_embed(cal_embed(w), name if png else ""), files=files,
                                      ephemeral=True, allowed_mentions=NO_PINGS)

        @calendar.command(name="view", description="The calendar picture and list (only you see it)")
        @app_commands.choices(week=week_choices, when=focus_choices, review=review_choices)
        @app_commands.autocomplete(group=group_auto)
        @app_commands.describe(when="Just today, tomorrow, the weekend or a weekday instead of the whole week",
                               review="The newest week review (Mon to Thu) or weekend review (Fri to Sun)")
        async def calendar_view(inter: discord.Interaction, group: Optional[str] = None,
                                week: Optional[app_commands.Choice[int]] = None,
                                when: Optional[app_commands.Choice[str]] = None,
                                review: Optional[app_commands.Choice[str]] = None):
            if not bot.calendar:
                await inter.response.send_message("The calendar isn't running.", ephemeral=True)
                return
            if review:
                await show_review(inter, review.value, group)
                return
            if when:                                    # the focus view (flavrpromo/focus.py); ``week`` doesn't apply
                await show_focus(inter, when.value, group, False)
                return
            here = talent.person_for_channel(bot.store, inter.channel_id)
            if here and not group:
                # in a talent channel: that person's week as the text card (flavrpromo/talent.py)
                off = week.value if week else 0
                start = bot.calendar.week_of(off)
                if off < 0:
                    await inter.response.defer(ephemeral=True, thinking=True)
                    await bot.calendar.ensure_backfill(start)
                w = talent.only(bot.calendar.build(here.get("grp") or groups.default_key(), start, recap=off < 0), here["id"])
                card = make_embed(talent.week_card(w, here["name"]))
                if inter.response.is_done():
                    await inter.followup.send(embed=card, ephemeral=True, allowed_mentions=NO_PINGS)
                else:
                    await inter.response.send_message(embed=card, ephemeral=True, allowed_mentions=NO_PINGS)
                return
            g = await pick_group(inter, group)          # answers "no such group" itself, so before the defer
            if g is None:
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            from .calendar_post import embed as cal_embed
            w, png = await bot.calendar.view_png(g, week.value if week else 0)
            name = "calendar.png"
            files = [discord.File(io.BytesIO(png), filename=name)] if png else []
            await inter.followup.send(embed=make_embed(cal_embed(w), name if png else ""), files=files,
                                      ephemeral=True, allowed_mentions=NO_PINGS)

        @calendar.command(name="focus", description="Just one day or the weekend: today, tomorrow, a weekday")
        @app_commands.choices(when=focus_choices)
        @app_commands.autocomplete(group=group_auto)
        @app_commands.describe(post="Post it in this channel for everyone (owner or Manage Server)")
        async def calendar_focus(inter: discord.Interaction, when: app_commands.Choice[str], group: Optional[str] = None,
                                 post: Optional[bool] = False):
            # flavrpromo/focus.py: the board's streams for those days, picture + list; in a talent channel only them
            if not bot.calendar:
                await inter.response.send_message("The calendar isn't running.", ephemeral=True)
                return
            if post and not await managers_only(inter):
                return
            await show_focus(inter, when.value, group, bool(post))

        @calendar.command(name="post", description="Post a fresh calendar now (owner or Manage Server)")
        @app_commands.autocomplete(group=group_auto)
        @app_commands.choices(when=focus_choices, review=review_choices)
        @app_commands.describe(when="Post just today, tomorrow, the weekend or a weekday (an extra post; the week stays)",
                               review="Post the newest week review (Mon to Thu) or weekend review (Fri to Sun) now")
        async def calendar_post_now(inter: discord.Interaction, group: Optional[str] = None,
                                    when: Optional[app_commands.Choice[str]] = None,
                                    review: Optional[app_commands.Choice[str]] = None):
            if not await managers_only(inter):
                return
            g = groups.find(group)
            if g is None:
                await pick_group(inter, group)          # answers "no such group"
                return
            if not bot.calendar or not bot.store.get(f"calendar_channel.{g}"):
                await inter.response.send_message("Pick its channel first: /setup calendar-channel.", ephemeral=True)
                return
            if review:
                await show_review(inter, review.value, g, channel_id=str(bot.store.get(f"calendar_channel.{g}")))
                return
            if when:
                # a one-off focus post in the group's calendar channel (the automatic ones: /setup day-posts)
                await show_focus(inter, when.value, g, True, channel_id=str(bot.store.get(f"calendar_channel.{g}")))
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            async with bot.calendar._lock:
                await bot.calendar.refresh(g, force_new=True)
            await inter.followup.send("Posted.", ephemeral=True)

        @calendar.command(name="refresh", description="Fill a week in from the channels' past streams (VODs)")
        @app_commands.choices(week=week_choices[::2])
        async def calendar_refresh(inter: discord.Interaction, week: Optional[app_commands.Choice[int]] = None):
            if not await managers_only(inter):
                return
            if not bot.calendar:
                await inter.response.send_message("The calendar isn't running.", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            off = week.value if week else -1
            # by hand: YouTube is asked about everyone, not only people the free checks saw active
            added = await bot.calendar.ensure_backfill(bot.calendar.week_of(off), force=True, everyone=True)
            # streams the watcher saw on one platform that the lists show on another too (Watcher._add_missed)
            filled = getattr(getattr(bot, "watcher", None), "last_filled", 0)
            more = f" Added a missed platform (link and picture) to {filled} stream(s) it had." if filled else ""
            await inter.followup.send(f"Found {added} stream(s) the bot hadn't seen.{more} Twitch keeps past broadcasts "
                                      "7 days (60 for partners); Kick's VODs only with KICK_VODS on.", ephemeral=True)

        @calendar.command(name="share", description="DMs you copy-ready text for other Discords and X")
        @app_commands.choices(week=week_choices, style=style_choices, when=focus_choices, review=review_choices)
        @app_commands.autocomplete(group=group_auto)
        @app_commands.describe(style="X layout this time (default: /setup share-style)",
                               when="Just these days instead of the week (today, tomorrow, the weekend, a weekday)",
                               review="The newest week review (Mon to Thu) or weekend review (Fri to Sun)")
        async def calendar_share(inter: discord.Interaction, group: Optional[str] = None,
                                 week: Optional[app_commands.Choice[int]] = None,
                                 style: Optional[app_commands.Choice[str]] = None,
                                 when: Optional[app_commands.Choice[str]] = None,
                                 review: Optional[app_commands.Choice[str]] = None):
            here = talent.person_for_channel(bot.store, inter.channel_id)
            if here and not group and bot.calendar and (bot.may_manage(inter) or here.get("discord_user") == str(inter.user.id)):
                # in a talent channel: that person's own share text, DMed to whoever asked (flavrpromo/talent.py)
                await inter.response.defer(ephemeral=True, thinking=True)
                if when:            # just those days (flavrpromo/focus.py)
                    ok = await focus.share(bot.calendar, here.get("grp") or groups.default_key(), when.value, "",
                                           here["id"], inter.user.id)
                else:
                    ok = await bot.calendar.share_person(here, week.value if week else 0, inter.user.id)
                await inter.followup.send("Sent to your DMs." if ok else "Couldn't DM you. Discord → this server → "
                                          "Privacy Settings → allow direct messages.", ephemeral=True)
                return
            if not await owner_only(inter):
                return
            if not bot.calendar:
                await inter.response.send_message("The calendar isn't running.", ephemeral=True)
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            if review:              # the review's package, its X Article included (?review= on the article page)
                ok = await bot.calendar.share_review(g, review.value, style.value if style else "")
            elif when:              # just those days (flavrpromo/focus.py); the X Article style falls back to "reply"
                ok = await focus.share(bot.calendar, g, when.value, style.value if style else "")
            else:
                ok = await bot.calendar.share(g, week.value if week else 0,
                                              style.value if style else "")
            await inter.followup.send("Sent to your DMs." if ok else "Couldn't DM you. Discord → this server → Privacy "
                                      "Settings → allow direct messages.", ephemeral=True)

        tree.add_command(calendar)

        # /collab: possible and confirmed collab streams (flavrpromo/collabs.py, owner 2026-11-22)
        collab_cmd = app_commands.Group(name="collab", description="Collab streams: confirm the possible ones, "
                                                                   "mark one by hand (owner or Manage Server)")
        day_choices = [app_commands.Choice(name=d.title(), value=i) for i, d in enumerate(DAY_NAMES)]
        # /collab add week: which Sunday-to-Saturday week (collabs.pick_stream ``week``; owner 2026-12-01 needed last week's)
        collab_weeks = [app_commands.Choice(name=n, value=v) for n, v in
                        (("This week", 0), ("Last week", -1), ("2 weeks ago", -2), ("3 weeks ago", -3), ("Next week", 1))]

        def collab_line(r: Dict[str, Any]) -> str:
            mark = {"suggested": "❔", "confirmed": "🤝", "dismissed": "➖"}.get(r["state"], "")
            title = (r.get("title") or "").replace("`", "'")[:70]
            return (f"`{r['id']}` {mark} <t:{int(r['at'])}:f> **{r['name']}** {collabs.with_text(collabs.names(r['partners']))}"
                    + (f" · {title}" if title else "") + (f" · collab {r['link']}" if r.get("link") else ""))

        @collab_cmd.command(name="list", description="Possible and confirmed collabs of this week and next")
        async def collab_list(inter: discord.Interaction):
            if not await managers_only(inter):
                return
            now = bot.calendar.clock() if bot.calendar else time.time()
            rows = [r for r in bot.store.collabs_between(now - collabs.SCAN_BACK, now + collabs.SCAN_AHEAD)
                    if r["state"] != "dismissed"]
            if not rows:
                await inter.response.send_message("No collabs found or marked for this week and next. "
                                                  "Titles are read for @mentions every minute.", ephemeral=True)
                return
            lines = [collab_line(r) for r in rows]
            lines.append("❔ = waiting for you: `/collab confirm number` or `/collab dismiss number`.")
            await inter.response.send_message("\n".join(lines)[:2000], ephemeral=True, allowed_mentions=NO_PINGS)

        async def collab_decide(inter: discord.Interaction, number: int, yes: bool) -> None:
            if not await managers_only(inter):
                return
            row = collabs.decide(bot.store, number, yes)
            if row is None:
                await inter.response.send_message(f"No collab number {number} (see `/collab list`).", ephemeral=True)
                return
            if bot.calendar is not None:
                bot.calendar.poke()
            await inter.response.send_message(("Confirmed: " if yes else "Not a collab: ") + collab_line(row),
                                              ephemeral=True, allowed_mentions=NO_PINGS)

        @collab_cmd.command(name="confirm", description="Confirm a possible collab: it gets the highlight")
        @app_commands.describe(number="The number in /collab list")
        async def collab_confirm(inter: discord.Interaction, number: int):
            await collab_decide(inter, number, True)

        @collab_cmd.command(name="dismiss", description="Not a collab (or no longer one): no highlight")
        @app_commands.describe(number="The number in /collab list")
        async def collab_dismiss(inter: discord.Interaction, number: int):
            await collab_decide(inter, number, False)

        @collab_cmd.command(name="add", description="Mark someone's stream as a collab by hand")
        @app_commands.autocomplete(name=person_auto)
        @app_commands.choices(day=day_choices, week=collab_weeks)
        @app_commands.describe(partners="Who with, commas between: people, groups, anyone else (a channel link after a "
                                        "name is kept): \"NiiCola, TofuIchigo twitch.tv/tofuichigo\"",
                               day="Their stream on this day (default: the one on now, else their next)",
                               week="Which week (default: from now on); pick Last week for one already over")
        async def collab_add(inter: discord.Interaction, name: str, partners: str,
                             day: Optional[app_commands.Choice[int]] = None,
                             week: Optional[app_commands.Choice[int]] = None):
            if not await managers_only(inter):
                return
            person = bot.store.person(name)
            if not person:
                await inter.response.send_message(f"No one called {name}.", ephemeral=True)
                return
            now = bot.calendar.clock() if bot.calendar else time.time()
            tz = bot.calendar.tz if bot.calendar else None
            stream = collabs.pick_stream(bot.store, person["id"], now, tz, day.value if day else None,
                                         week.value if week else None)
            if not stream:
                when = (("on " + day.name + " " if day else "") + week.name.lower()) if week else \
                    ("on " + day.name if day else "on now or coming up")
                await inter.response.send_message(f"{person['name']} has no stream {when} on the calendar to mark.",
                                                  ephemeral=True)
                return
            parts = collabs.partners_from_text(bot.store, partners, person["id"])
            if not parts:
                await inter.response.send_message("Type who with, e.g. `FlaVR, Lulu`.", ephemeral=True)
                return
            cid = collabs.add(bot.store, person["id"], stream["at"], parts, stream["title"], now=now)
            if bot.calendar is not None:
                bot.calendar.poke()
            await inter.response.send_message("Marked: " + collab_line(bot.store.collab_get(cid) or {}),
                                              ephemeral=True, allowed_mentions=NO_PINGS)

        @collab_cmd.command(name="remove", description="Take a stream out of its collab (no highlight)")
        @app_commands.describe(number="The number in /collab list")
        async def collab_remove(inter: discord.Interaction, number: int):
            if not await managers_only(inter):
                return
            row = bot.store.collab_get(number)
            if not row:
                await inter.response.send_message(f"No collab number {number} (see `/collab list`).", ephemeral=True)
                return
            if row.get("link"):
                collabs.unlink(bot.store, number)
            else:
                collabs.decide(bot.store, number, False)
            if bot.calendar is not None:
                bot.calendar.poke()
            await inter.response.send_message(f"Taken out: {row['name']} <t:{int(row['at'])}:f>.", ephemeral=True,
                                              allowed_mentions=NO_PINGS)

        @collab_cmd.command(name="detect", description="Spot @mentions in stream titles as possible collabs")
        async def collab_detect(inter: discord.Interaction, on: bool):
            if not await managers_only(inter):
                return
            bot.store.put("collab_detect", bool(on))
            await inter.response.send_message("Titles are read for @mentions again." if on else
                                              "No more spotting. Confirmed collabs keep their highlight; "
                                              "`/collab add` still marks one by hand.", ephemeral=True)

        tree.add_command(collab_cmd)

        # /host: Colette and Clark (flavrpromo/hosts.py, host_cards.py, host_picker.py). Pictures live in
        # DATA_DIR/hosts; kv hosts_on / hosts_only are the switches.
        host_cmd = app_commands.Group(name="host", description="Colette and Clark, the hosts who present the posts")
        host_choices = [app_commands.Choice(name=h["name"], value=k) for k, h in hosts.HOSTS.items()]
        kind_choices = [app_commands.Choice(name=n, value=k) for k, n in
                        [("happy", "Pose: happy (busy weeks)"), ("pointing", "Pose: pointing (a new game)"),
                         ("sleepy", "Pose: sleepy (quiet weeks)"), ("desk", "Desk (the sign-off card)"),
                         ("head", "Head (small face on go-live cards)"),
                         ("chibi_happy", "Chibi: happy (opener corner, day posts, face)"),
                         ("chibi_pointing", "Chibi: pointing (a new game)"),
                         ("chibi_sleepy", "Chibi: sleepy (quiet weeks)"),
                         ("chibi_desk", "Chibi: desk (the sign-off card's other look)"),
                         ("chibi_head", "Chibi: head (go-live face when there's no head)")]]

        @host_cmd.command(name="picture", description="Upload a host's picture (a pose, their desk, their head or a chibi)")
        @app_commands.choices(host=host_choices, kind=kind_choices)
        @app_commands.describe(kind="Which picture this is", file="PNG, JPG or WebP, up to 8 MB (see-through PNG is best)")
        async def host_picture(inter: discord.Interaction, host: app_commands.Choice[str],
                               kind: app_commands.Choice[str], file: discord.Attachment):
            if not await managers_only(inter):
                return
            if file.size > hosts.MAX_PICTURE:
                await inter.response.send_message("That picture is over 8 MB.", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            err = hosts.save_picture(host.value, kind.value, await file.read(), file.filename)
            await inter.followup.send(err or f"Saved {host.name}'s {kind.value} picture.", ephemeral=True)

        @host_cmd.command(name="list", description="Whether hosts are on, and which pictures each host has")
        async def host_list(inter: discord.Interaction):
            only = str(bot.store.get("hosts_only") or "")
            lines = [f"Hosts are **{'on' if hosts.enabled(bot.store) else 'off'}**"
                     + (f", always {hosts.HOSTS[only]['name']}" if only in hosts.HOSTS else ", taking turns") + "."]
            for k, h in hosts.HOSTS.items():
                have = hosts.pictures(k)
                lines.append(f"{h['emoji']} **{h['name']}** ({h['role']}): "
                             + " · ".join(f"{kind} {'✅ yours' if has == 'yours' else '✅' if has else '—'}"
                                          for kind, has in have.items()))
            if bot.calendar:
                lines.append(f"Pictures, lines and KoboldCpp: {(bot.calendar.web_url or 'http://<this PC>:3871')}/settings")
            waiting = host_picker.waiting(bot.store)
            if waiting and bot.calendar:
                lines.append(f"{len(waiting)} review(s) waiting for your picks: {host_picker.link(bot.calendar)}")
            await inter.response.send_message("\n".join(lines), ephemeral=True, allowed_mentions=NO_PINGS)

        @host_cmd.command(name="preview", description="A host's opener or desk card for the newest review (only you see it)")
        @app_commands.choices(host=host_choices, review=review_choices,
                              card=[app_commands.Choice(name="Opener (before the board)", value="opener"),
                                    app_commands.Choice(name="Desk sign-off (after the board)", value="desk")])
        @app_commands.autocomplete(group=group_auto)
        async def host_preview(inter: discord.Interaction, host: app_commands.Choice[str],
                               review: app_commands.Choice[str], card: app_commands.Choice[str],
                               group: Optional[str] = None):
            if not bot.calendar:
                await inter.response.send_message("The calendar isn't running.", ephemeral=True)
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            # the first candidate line in each slot, like the picker page before anything is picked
            p = host_picker.make(bot.store, g, review.value, bot.calendar.build_review(g, review.value), "", host.value)
            png = None
            if bot.calendar.shooter is not None:
                try:
                    png = await bot.calendar.shooter.png(host_picker.card_html(p, card.value))
                except Exception as e:                  # no Chromium: say so instead of failing
                    log.warning("host preview failed: %s", e)
            if not png:
                await inter.followup.send("Couldn't draw the card (Chromium isn't available).", ephemeral=True)
                return
            await inter.followup.send(files=[discord.File(io.BytesIO(png), filename=f"{host.value}-{card.value}.png")],
                                      ephemeral=True)

        @host_cmd.command(name="setup", description="Turn the hosts on or off, or always use one of them")
        @app_commands.choices(only=[app_commands.Choice(name="Take turns (random, never 3 in a row)", value="any")]
                              + host_choices)
        @app_commands.describe(on="On: hosts speak on go-live cards, and reviews wait for your picks on the picker page",
                               only="Take turns, or always the same host")
        async def host_setup(inter: discord.Interaction, on: bool, only: Optional[app_commands.Choice[str]] = None):
            if not await managers_only(inter):
                return
            bot.store.put("hosts_on", bool(on))
            if only is not None:
                bot.store.put("hosts_only", "" if only.value == "any" else only.value)
            text = ("Hosts are on. Go-live cards get a host line, and the Friday / Monday reviews wait for your "
                    f"picks at {host_picker.link(bot.calendar) if bot.calendar else '/hosts/pick'} "
                    "(I DM you the link when one is ready)." if on else
                    "Hosts are off. Cards and reviews post as before.")
            await inter.response.send_message(text, ephemeral=True)

        tree.add_command(host_cmd)

        setup = app_commands.Group(name="setup", description="Bot settings (owner or Manage Server)")

        @setup.command(name="live-channel", description="Where go-live posts for a group go")
        @app_commands.autocomplete(group=group_auto)
        async def setup_live(inter: discord.Interaction, group: str, channel: discord.TextChannel):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            bot.store.put(f"live_channel.{g}", str(channel.id))
            await inter.response.send_message(f"{groups.name(g)} go-live posts go to {channel.mention}.", ephemeral=True)

        @setup.command(name="calendar-channel", description="Where the weekly calendar and recap go")
        @app_commands.autocomplete(group=group_auto)
        async def setup_calendar(inter: discord.Interaction, group: str, channel: discord.TextChannel):
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            bot.store.put(f"calendar_channel.{g}", str(channel.id))
            bot.store.put(f"calendar_post.{g}", {})       # a fresh post in the new channel
            if bot.calendar:
                bot.calendar.poke()
            await inter.response.send_message(f"The {groups.name(g)} calendar goes to {channel.mention}; the first post "
                                              "comes within a minute.", ephemeral=True)

        def time_words(minutes: Optional[int]) -> str:
            if minutes is None:
                return "off"
            h, m = divmod(int(minutes), 60)
            return f"{(h % 12) or 12}{f':{m:02d}' if m else ''} {'AM' if h < 12 else 'PM'}"

        weekday_choices = [app_commands.Choice(name=d.title(), value=i) for i, d in enumerate(focus.WEEKDAYS)]

        @setup.command(name="day-posts", description="Automatic Today / Tomorrow / This weekend posts and their times")
        @app_commands.autocomplete(group=group_auto)
        @app_commands.choices(weekend_day=weekday_choices)
        @app_commands.describe(channel="Where they go (left out: stop them all)",
                               today='Time of the Today post, like "10am" or "off" (default 10 AM)',
                               tomorrow='Time of an evening Tomorrow preview, like "8pm" (default off)',
                               weekend='Time of the This weekend post, or "off" (default 10 AM)',
                               weekend_day="Day of the This weekend post (default Friday)")
        async def setup_day_posts(inter: discord.Interaction, group: str, channel: Optional[discord.TextChannel] = None,
                                  today: Optional[str] = None, tomorrow: Optional[str] = None,
                                  weekend: Optional[str] = None,
                                  weekend_day: Optional[app_commands.Choice[int]] = None):
            # kv day_posts.<group>, read by flavrpromo/focus.py tick (every minute, inside the calendar loop);
            # times are minutes after midnight in TZ, None = off
            if not await managers_only(inter):
                return
            g = await pick_group(inter, group)
            if g is None:
                return
            old = bot.store.get(f"day_posts.{g}") or {}
            if channel is None:
                bot.store.put(f"day_posts.{g}", {})
                await inter.response.send_message(f"No more automatic day posts for {groups.name(g)}.", ephemeral=True)
                return
            s: Dict[str, Any] = {"channel": str(channel.id),
                                 "weekend_day": weekend_day.value if weekend_day else
                                 int(old.get("weekend_day", focus.DEFAULT_WEEKEND_DAY))}
            for kind, typed, default in (("today", today, focus.DEFAULT_TIME), ("tomorrow", tomorrow, None),
                                         ("weekend", weekend, focus.DEFAULT_TIME)):
                if typed is None:
                    s[kind] = old.get(kind, default) if old.get("channel") else default
                elif typed.strip().lower() in ("off", "no", "none", "-"):
                    s[kind] = None
                else:
                    m = parse_time(typed)
                    if m is None:
                        await inter.response.send_message(f"Couldn't read '{typed}' as a time. Try 10am, 6:30pm, "
                                                          "18:30 or off.", ephemeral=True)
                        return
                    s[kind] = m
            bot.store.put(f"day_posts.{g}", s)
            day = focus.WEEKDAYS[s["weekend_day"]].title()
            await inter.response.send_message(
                f"{groups.name(g)} day posts in {channel.mention} (only when something's on):\n"
                f"• Today: {time_words(s['today'])}\n• Tomorrow preview: {time_words(s['tomorrow'])}\n"
                f"• This weekend: {day + 's ' + time_words(s['weekend']) if s['weekend'] is not None else 'off'}\n"
                "Each is updated as people go live and end. With /pings share on, the copy-ready text follows "
                "each one in your DMs.", ephemeral=True)

        @setup.command(name="share-style", description="Default layout of the copy-ready X text")
        @app_commands.choices(style=[app_commands.Choice(name=label, value=k) for k, (label, _) in X_STYLES.items()])
        @app_commands.describe(bold_days="Day headings in bold-looking letters (screen readers skip them)",
                               hashtags="A line at the end, like #FlaVR #vtuber (- removes it)",
                               tag_people="Turn the X handles from /friend x into real tags (default off)")
        async def setup_share_style(inter: discord.Interaction, style: app_commands.Choice[str],
                                    bold_days: Optional[bool] = None, hashtags: Optional[str] = None,
                                    tag_people: Optional[bool] = None):
            if not await owner_only(inter):
                return
            bot.store.put("share_x_style", style.value)
            if bold_days is not None:
                bot.store.put("share_x_bold", bold_days)
            if tag_people is not None:
                bot.store.put("share_x_tag", tag_people)
            if hashtags is not None:
                tags = " ".join(t if t.startswith("#") else "#" + t for t in hashtags.replace(",", " ").split()
                                if t not in ("-", "none"))
                bot.store.put("share_x_tags", tags[:200])
            extra = []
            if bot.store.get("share_x_bold"):
                extra.append("bold day headings")
            if bot.store.get("share_x_tags"):
                extra.append(f"ending with {bot.store.get('share_x_tags')}")
            extra.append("tagging people's X handles" if bot.store.get("share_x_tag") else "nobody tagged")
            await inter.response.send_message(f"X text: {X_STYLES[style.value][1]}" + (f"; {', '.join(extra)}" if extra
                                              else "") + ".", ephemeral=True)

        @setup.command(name="review-times", description="When the Friday week review and Monday weekend review post")
        @app_commands.describe(week="Friday's review of Monday to Thursday: a time (10am) or off",
                               weekend="Monday's review of Friday to Sunday: a time (10am) or off")
        async def setup_review_times(inter: discord.Interaction, week: Optional[str] = None, weekend: Optional[str] = None):
            # flavrpromo/calendar_post.py review_times (kv "review_times"; default 10 AM both)
            if not await managers_only(inter):
                return
            have = dict(bot.store.get("review_times") or {})
            for label, text in (("week", week), ("weekend", weekend)):
                if text is None:
                    continue
                if text.strip().lower() in ("off", "none", "no"):
                    have[label] = None
                    continue
                m = parse_time(text)
                if m is None:
                    await inter.response.send_message(f"I couldn't read \"{text}\" as a time. Try 10am or 6:30pm.",
                                                      ephemeral=True)
                    return
                have[label] = m
            bot.store.put("review_times", have)
            t = bot.calendar.review_times() if bot.calendar else {}
            words = lambda m: "off" if m is None else time_words(m)      # noqa: E731
            await inter.response.send_message(f"Week review (Monday to Thursday): Friday {words(t.get('week'))}. "
                                              f"Weekend review (Friday to Sunday): Monday {words(t.get('weekend'))}.",
                                              ephemeral=True)

        @setup.command(name="youtube-check", description="YouTube deep check for streams scheduled far ahead (100 quota units each)")
        @app_commands.choices(how_often=[app_commands.Choice(name="Off (default)", value="off"),
                                         app_commands.Choice(name="Daily", value="daily"),
                                         app_commands.Choice(name="Every 48 hours", value="48h"),
                                         app_commands.Choice(name="Weekly", value="weekly")])
        async def setup_youtube_check(inter: discord.Interaction, how_often: app_commands.Choice[str]):
            # flavrpromo/platforms/youtube.py DEEP_CHECK: one search.list per followed YouTube channel each run;
            # the cheap uploads-list check (every 6 h, 1 unit) runs either way. Saved in kv "youtube_deep_check";
            # flavrpromo/__main__.py reads it at start.
            if not await managers_only(inter):
                return
            from .platforms.youtube import DEEP_CHECK
            bot.store.put("youtube_deep_check", how_often.value)
            yt = bot.watcher.checkers.get("youtube")
            if yt is not None:
                yt.search_every = DEEP_CHECK[how_often.value]
            n = len([a for a in bot.store.accounts("youtube") if a.get("platform_id")])
            cost = (f" Each run asks about {n} YouTube channel(s): about {n * 100} of the 10,000 free daily quota units."
                    if how_often.value != "off" else "")
            await inter.response.send_message(
                f"YouTube deep check: **{how_often.name}**.{cost} Either way, each channel's 50 newest videos are "
                "read every 6 hours (1 unit), which catches streams scheduled weeks ahead in most cases.", ephemeral=True)


        tree.add_command(setup)


        talent.register(tree, bot, managers_only, day_choices, parse_time)     # /talent and /me
        # ── /server: which Discord servers this bot serves (the bot's owner only; many servers) ──
        server_cmd = app_commands.Group(name="server", description="Other Discord servers this bot serves (bot owner only)")

        def server_id(text: str) -> int:
            digits = re.sub(r"\D", "", text or "")
            return int(digits) if 15 <= len(digits) <= 20 else 0

        @server_cmd.command(name="allow", description="Let this bot serve another server (then add the bot to it)")
        @app_commands.describe(server="The server's id: right-click the server icon → Copy Server ID (Developer Mode)")
        async def server_allow(inter: discord.Interaction, server: str):
            if not await owner_only(inter):
                return
            sid = server_id(server)
            if not bot.store.server:
                await inter.response.send_message("Set GUILD_ID (your own server's id) in the stack first: it tells me "
                                                  "which server is home.", ephemeral=True)
                return
            if not sid or sid == bot.store.server:
                await inter.response.send_message("That isn't another server's id.", ephemeral=True)
                return
            bot.store.put("allowed_servers", sorted(set(bot.allowed()) | {sid}))
            guild = bot.get_guild(sid)
            if guild is None:
                await inter.response.send_message(f"`{sid}` is on the allow list. Add me to that server now and I set it up "
                                                  "by myself.", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True)
            await bot.adopt(guild)
            await inter.followup.send(f"**{guild.name}** is set up. Its managers can use /setup live-channel, "
                                      "/setup calendar-channel and /friend add there.", ephemeral=True)

        @server_cmd.command(name="forget-archive",
                            description="Take one person's Discord id and name out of the website archive zips")
        @app_commands.describe(user="Their Discord user id (or @mention); for a removal request")
        async def server_forget_archive(inter: discord.Interaction, user: str):
            # the same as the website's "Delete my sign-in data" does by itself (flavrpromo/archive.py
            # SiteArchive.forget, sitelink.forget_person); for someone who asked by email or in Discord
            if not await owner_only(inter):
                return
            from pathlib import Path
            from . import sitelink
            from .archive import SiteArchive
            did = re.sub(r"\D", "", user or "")
            if not sitelink.SNOWFLAKE_RE.match(did):
                await inter.response.send_message("That isn't a Discord user id.", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True, thinking=True)
            folder = Path(bot.settings.data_dir) / "site_archive"
            try:
                got = sitelink.forget_person(bot.store, SiteArchive(folder) if folder.is_dir() else None, did)
            except Exception as err:
                log.exception("forget-archive %s failed", did)
                await inter.followup.send(f"Couldn't finish: {err}. Nothing half-done is left behind; try again.",
                                          ephemeral=True)
                return
            await inter.followup.send(f"Done: `{did}` is out of {got['zips']} archive zip(s) ({got['files']} files), "
                                      "and later zips will leave them out too.", ephemeral=True)

        @server_cmd.command(name="remove", description="Stop serving a server: I leave it and forget its settings")
        @app_commands.describe(server="The server's id (see /server list)")
        async def server_remove(inter: discord.Interaction, server: str):
            if not await owner_only(inter):
                return
            sid = server_id(server)
            if not sid or sid == bot.store.server:
                await inter.response.send_message("That isn't another server's id.", ephemeral=True)
                return
            await inter.response.defer(ephemeral=True)
            bot.store.put("allowed_servers", sorted(set(bot.allowed()) - {sid}))
            bot.store.put("pending_servers", sorted(set(bot.store.get("pending_servers") or []) - {sid}))
            bot.drop(sid)
            row = bot.store.server_row(sid)
            bot.store.server_forget(sid)        # its follows, settings and post records; shared streamers stay
            guild = bot.get_guild(sid)
            if guild is not None:
                try:
                    await guild.leave()
                except discord.HTTPException as e:
                    log.warning("leaving %s: %s", sid, e)
            name = (guild.name if guild else (row or {}).get("name")) or str(sid)
            await inter.followup.send(f"Stopped serving **{name}**. People only that server followed are no longer "
                                      "checked.", ephemeral=True)

        @server_cmd.command(name="move", description="Move my home to a new Discord server (your list and settings come along)")
        @app_commands.describe(server="The NEW server's id (right-click icon → Copy Server ID). This server's id: cancel, or tidy up.")
        async def server_move(inter: discord.Interaction, server: str):
            """Step 1 of moving home to a new Discord server. Nothing moves here: this only checks the id
            and leaves the note (kv Store.MOVE_KEY) that makes the next start with GUILD_ID = that id a
            real move (flavrpromo/__main__.py -> Store.move_home). Doing the move at start-up is what
            keeps the Data container, which never sees this command, from working with the old home."""
            if not await owner_only(inter):
                return
            sid, home = server_id(server), bot.store.server
            if not home:
                await inter.response.send_message("Set GUILD_ID (your own server's id) in the stack first: it tells me "
                                                  "which server is home.", ephemeral=True)
                return
            if sid == home:
                waiting = bot.moving_to()
                if waiting:
                    bot.store.delete(bot.store.MOVE_KEY)
                    await inter.response.send_message(f"The move to `{waiting}` is cancelled.", ephemeral=True)
                    return
                # Already home (GUILD_ID was changed first, without this command, Sen 2026-12-03): do the
                # tidy-up half of a move now. Only what points OUTSIDE this server is forgotten
                # (Store.forget_strays), so running it on a healthy home changes nothing.
                guild = bot.get_guild(home)
                if guild is None:
                    await inter.response.send_message(
                        "This server is already my home, but I can't see it on Discord right now (I'm not in it, or "
                        "Discord isn't connected), so I can't tell which saved channels belong to it. Add me to it "
                        "and run this again.", ephemeral=True)
                    return
                channels = {str(c.id) for c in list(guild.channels) + list(getattr(guild, "threads", []))}
                roles = {int(r.id) for r in guild.roles}
                n = bot.store.forget_strays(lambda c: c in channels, lambda r: r in roles)
                parts = [f"{n[k]} {label}" for k, label in (("live", "go-live channel(s)"), ("calendar", "calendar channel(s)"),
                                                           ("talent", "talent channel(s)"), ("roles", "community calendar role(s)"),
                                                           ("cards", "running go-live card(s)")) if n[k]]
                if not parts:
                    await inter.response.send_message("This server is already my home, and nothing saved points at "
                                                      "another server. Nothing to tidy.", ephemeral=True)
                    return
                if bot.calendar is not None and hasattr(bot.calendar, "poke"):
                    bot.calendar.poke()         # the boards re-read their channels now
                await inter.response.send_message(
                    f"This server is already my home. I forgot what still pointed at another server: {', '.join(parts)}. "
                    "Your streamer list and other settings are untouched. Now run /setup live-channel and "
                    "/setup calendar-channel here (and /talent channel for anyone who had their own channel).", ephemeral=True)
                return
            if not sid:
                await inter.response.send_message("That isn't a server id.", ephemeral=True)
                return
            if bot.store.is_other_server(sid):
                await inter.response.send_message(
                    f"`{sid}` is already one of the servers I serve, with its own list. Moving home there would throw "
                    f"that list away. Run `/server remove {sid}` first if that is what you want.", ephemeral=True)
                return
            bot.store.put(bot.store.MOVE_KEY, {"to": sid, "asked_at": time.time()})
            guild = bot.get_guild(sid)
            await inter.response.send_message(
                f"Ready to move home to {f'**{guild.name}**' if guild else f'`{sid}`'}. Nothing has changed yet.\n"
                + ("" if guild else "1. Add me to that server (I will stay there and wait).\n")
                + f"{'1' if guild else '2'}. In Portainer, set `GUILD_ID` to `{sid}` on this stack and redeploy it.\n"
                f"{'2' if guild else '3'}. In the new server, run /setup live-channel and /setup calendar-channel "
                "(and /talent channel for anyone who had their own channel).\n"
                "Your streamer list, groups, hosts and other settings come along. Posts already in this server stay "
                f"as they are. To cancel before the redeploy: `/server move {home}`.", ephemeral=True)

        @server_cmd.command(name="list", description="Home, the servers I serve, and any I'm in without being allowed")
        async def server_list(inter: discord.Interaction):
            if not await owner_only(inter):
                return
            rows = {r["id"]: r for r in bot.store.servers()}
            lines = []
            for r in rows.values():
                where = "🏠 home" if r["home"] else ("✅ serving" if r["id"] in bot._served else "➖ allowed, but I'm not in it")
                lines.append(f"{where}: **{r['name'] or r['id']}** (`{r['id']}`) · follows {r['follows']}")
            for sid in bot.allowed():
                if sid not in rows:
                    lines.append(f"➖ allowed, waiting for me to be added: `{sid}`")
            for g in bot.guilds:
                if g.id == bot.moving_to():
                    lines.append(f"🚚 home moves here once GUILD_ID is `{g.id}` and the stack is redeployed: **{g.name}**")
                elif g.id != bot.store.server and g.id not in bot.allowed():
                    lines.append(f"⚠️ not allowed (I do nothing there): **{g.name}** (`{g.id}`)")
            await inter.response.send_message("\n".join(lines)[:1900] or "Only the home server.", ephemeral=True)

        tree.add_command(server_cmd)

        # ── /test: only on the test stack (TEST_MODE, docs/TEST_STACK.md) ──
        if bot.settings.test_mode:
            test_cmd = app_commands.Group(name="test", description="Test stack tools (bot owner only)")

            @test_cmd.command(name="replay", description="Run someone's last stream through the bot again: card, edit, was-live")
            @app_commands.autocomplete(name=person_auto)
            @app_commands.describe(name="Who (from the copied list)", wait="Seconds between the three steps (default 5)")
            async def test_replay(inter: discord.Interaction, name: str, wait: app_commands.Range[int, 0, 120] = 5):
                if not await owner_only(inter):
                    return
                person = bot.store.person(name)
                last = bot.store.last_session(person["id"]) if person else None
                if not last:
                    await inter.response.send_message(f"No stream of {name} in the copied data.", ephemeral=True)
                    return
                await inter.response.send_message(f"Replaying {person['name']}'s stream from <t:{int(last['started_at'])}:f> "
                                                  "in the test channel: go-live card, an edit, then the was-live card.",
                                                  ephemeral=True)
                # a fresh stream row so the real one (and its post ids from the live server) stays as copied
                links = json.loads(last.get("links") or "{}") if isinstance(last.get("links"), str) else (last.get("links") or {})
                plats = json.loads(last.get("platforms") or "[]") if isinstance(last.get("platforms"), str) else (last.get("platforms") or [])
                now = time.time()
                length_s = float(last.get("ended_at") or now) - float(last["started_at"])
                sid = bot.store.start_session(person["id"], now - length_s, title=last.get("title") or "", url=last.get("url") or "",
                                              game=last.get("game") or "", platforms=plats, links=links, source="test")
                live_on = {p: {"title": last.get("title") or "", "url": links.get(p) or last.get("url") or "",
                               "game": last.get("game") or ""} for p in (plats or ["twitch"])}
                try:
                    ch, msg = await bot.post_start(person, bot.store.session(sid), live_on)
                    bot.store.update_session(sid, post_channel=ch, post_message=msg)
                    await asyncio.sleep(wait)
                    await bot.post_change(person, bot.store.session(sid), live_on)
                    await asyncio.sleep(wait)
                    bot.store.update_session(sid, ended_at=now, vod_url=last.get("vod_url") or "")
                    await bot.post_end(person, bot.store.session(sid))
                    await inter.followup.send("Replay done." if msg else "Nothing was posted: set TEST_CHANNEL, or "
                                              "/setup live-channel for that person's group.", ephemeral=True)
                finally:
                    bot.store.delete_session(sid)       # the replay never stays in the calendar or the reviews

            tree.add_command(test_cmd)

        promo.register(tree, bot, managers_only)    # community calendar: message menu + /community (flavrpromo/promo.py)
