"""The Discord client builds and registers every command (no Discord connection needed)."""

from flavrpromo import config, groups
from flavrpromo.bot import PromoBot
from flavrpromo.pings import Pinger
from flavrpromo.store import Store
from flavrpromo.watcher import Watcher


async def test_commands_register():
    s = config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1"})
    store = Store(":memory:")
    groups.init(store)
    bot = PromoBot(s, store, Pinger(store, None), Watcher(store, {}, {}))
    from discord import app_commands
    names = sorted(c.name for c in bot.tree.get_commands() if not isinstance(c, app_commands.ContextMenu))
    # the community calendar's message menu entries (flavrpromo/promo.py; Discord allows 5 per app)
    menus = sorted(c.name for c in bot.tree.get_commands() if isinstance(c, app_commands.ContextMenu))
    assert menus == ["Add to community calendar", "Remove from community calendar"]
    community = next(c for c in bot.tree.get_commands() if c.name == "community")
    assert sorted(c.name for c in community.commands) == ["list", "remove", "report-channel", "roles", "schedule"]
    # /calendar view and /calendar post take the same "when" as /calendar focus (Sen 2026-11-20)
    cal = next(c for c in bot.tree.get_commands() if c.name == "calendar")
    for name in ("view", "post", "focus", "share"):
        cmd = next(c for c in cal.commands if c.name == name)
        assert "when" in [p.name for p in cmd.parameters], name
    # only the calendar / go-live / reports commands: Stream Core's and server care's stayed in FlaVR Bot
    assert names == ["calendar", "collab", "community", "friend", "group", "host", "live", "me", "pings", "schedule", "server", "setup", "status", "talent"]
    me = next(c for c in bot.tree.get_commands() if c.name == "me")
    assert sorted(c.name for c in me.commands) == ["hide", "main", "posts", "schedule", "share", "signoff", "unschedule", "x"]
    friend = next(c for c in bot.tree.get_commands() if c.name == "friend")
    assert sorted(c.name for c in friend.commands) == ["add", "drop", "edit", "game", "games", "group", "hide", "import",
                                                       "list", "main", "remove", "schedule", "signoff", "unschedule", "x"]
    # /friend signoff and /me signoff (flavrpromo/signoff.py)
    for grp in (friend, me):
        so = next(c for c in grp.commands if c.name == "signoff")
        assert sorted(c.name for c in so.commands) == ["add", "list", "remove"]
    # /host: Colette and Clark (flavrpromo/hosts.py)
    host = next(c for c in bot.tree.get_commands() if c.name == "host")
    assert sorted(c.name for c in host.commands) == ["list", "picture", "preview", "setup"]
    group = next(c for c in bot.tree.get_commands() if c.name == "group")
    assert sorted(c.name for c in group.commands) == ["add", "edit", "list", "remove"]
    setup = next(c for c in bot.tree.get_commands() if c.name == "setup")
    assert sorted(c.name for c in setup.commands) == ["calendar-channel", "day-posts", "live-channel", "review-times",
                                                      "share-style", "youtube-check"]
    pings = next(c for c in bot.tree.get_commands() if c.name == "pings")
    kind = next(p for p in next(c for c in pings.commands if c.name == "set").parameters if p.name == "kind")
    assert sorted(ch.value for ch in kind.choices) == ["calendar", "collab", "friends", "share"]
    # /calendar view, post and share take a review (Friday week / Monday weekend, Sen 2026-11-20)
    for name in ("view", "post", "share"):
        cmd = next(c for c in cal.commands if c.name == name)
        assert "review" in [p.name for p in cmd.parameters], name
    # FlaVR Promo never asks for a privileged intent (no developer-portal switches needed)
    assert not bot.intents.members and not bot.intents.message_content
    # every command's description fits Discord's 100-character limit
    for c in bot.tree.walk_commands():
        assert len(c.description) <= 100, c.name
        for p in getattr(c, "parameters", []):
            assert len(p.description) <= 100, (c.name, p.name)
    await bot.close()


def test_parse_time():
    from flavrpromo.bot import parse_time
    assert parse_time("7 PM") == 19 * 60
    assert parse_time("7:30pm") == 19 * 60 + 30
    assert parse_time("19:30") == 19 * 60 + 30
    assert parse_time("12 am") == 0 and parse_time("12 PM") == 12 * 60
    assert parse_time("9") == 9 * 60
    assert parse_time("25:00") is None and parse_time("13 pm") is None and parse_time("soon") is None


async def test_refused_command_sync_does_not_stop_the_bot(caplog):
    """Discord refusing the slash commands at start-up ("Missing Access": wrong GUILD_ID / DISCORD_TOKEN
    pair, or an invite without applications.commands) must not raise out of setup_hook. It used to,
    and the container then restarted in a loop (Sen's live stack, 2026-12-03)."""
    import discord

    class Resp:                                 # the two things discord.HTTPException reads off a response
        status, reason = 403, "Forbidden"

    s = config.load({"DISCORD_TOKEN": "secret-token", "OWNER_ID": "1", "GUILD_ID": "123"})
    store = Store(":memory:")
    groups.init(store)
    bot = PromoBot(s, store, Pinger(store, None), Watcher(store, {}, {}))

    async def refuse(guild=None):
        raise discord.Forbidden(Resp(), {"code": 50001, "message": "Missing Access"})
    bot.tree.sync = refuse
    await bot.setup_hook()                      # must come back instead of raising
    assert "123" in bot.sync_problem and "GUILD_ID" in bot.sync_problem and "DISCORD_TOKEN" in bot.sync_problem
    assert "secret-token" not in bot.sync_problem and "secret-token" not in caplog.text
    assert "Slash commands were NOT set up" in caplog.text
    await bot.close()
