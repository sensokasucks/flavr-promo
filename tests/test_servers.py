"""Many servers in Discord (2026-12-03): one bot, a master streamer list, and per server its own follows,
groups, settings and go-live cards. No Discord connection: channels and interactions are stand-ins."""
import asyncio
import types

import discord

from flavrpromo import config, groups
from flavrpromo.bot import PromoBot
from flavrpromo.pings import Pinger
from flavrpromo.store import Store
from flavrpromo.watcher import Watcher

HOME, OTHER = 100000000000000001, 100000000000000002


def test_settings_are_per_server_except_the_shared_ones():
    s = Store(":memory:", home_server=HOME)
    s.put("live_channel.flavr", "11")
    s.put("title_games.5", {"a": "b"})
    with s.as_server(OTHER):
        assert s.get("live_channel.flavr") is None          # another server never sees home's channels
        assert s.get("title_games.5") == {"a": "b"}         # facts about a streamer are one for all
        s.put("live_channel.main", "22")
        assert s.current == OTHER and not s.is_home()
    assert s.get("live_channel.main") is None and s.get("live_channel.flavr") == "11"
    with s.as_server(HOME):                                  # naming home is the same as naming nothing
        assert s.is_home() and s.get("live_channel.flavr") == "11"
    with s.as_server(OTHER):
        assert s.get("live_channel.main") == "22"
        s.delete("live_channel.main")
        assert s.get("live_channel.main") is None


def test_follows_groups_and_post_ids_per_server():
    s = Store(":memory:", home_server=HOME)
    groups.init(s)
    s.server_add(OTHER, "Art Pals HQ", "9")
    a = s.add_person("Mochi", "flavr")
    s.add_account(a, "twitch", "mochi")
    with s.as_server(OTHER):
        assert s.people() == [] and groups.default_key() == "main"
        assert groups.name("main") == "Art Pals HQ" and "flavr" not in groups.keys()
        assert s.add_person("Mochi") == a                    # found on the master list, followed here
        b = s.add_person("Kuro")                              # only this server follows Kuro
        assert [(p["name"], p["grp"]) for p in s.people()] == [("Kuro", "main"), ("Mochi", "main")]
    assert [p["name"] for p in s.people()] == ["Mochi"] and s.people()[0]["grp"] == "flavr"
    assert [p["name"] for p in s.everyone()] == ["Kuro", "Mochi"]          # the watcher checks both, once each
    assert s.account_owner("twitch", "MOCHI") == a and s.account_owner("kick", "mochi") is None
    # one stream, a card in each server: the ids don't overwrite each other
    sid = s.start_session(a, 100.0, title="hi")
    s.update_session(sid, post_channel="11", post_message="111", host="clark")
    with s.as_server(OTHER):
        assert s.session(sid)["post_message"] == "" and s.session(sid)["host"] == ""
        s.update_session(sid, post_channel="22", post_message="222", title="changed")
        assert s.session(sid)["post_message"] == "222" and s.live_now()[0]["post_channel"] == "22"
        assert s.open_session(a)["post_message"] == "222"
    row = s.session(sid)
    assert (row["post_channel"], row["post_message"], row["host"], row["title"]) == ("11", "111", "clark", "changed")
    # forgetting a server drops its follows and settings; shared streamers stay, its own leave the list
    with s.as_server(OTHER):
        s.put("live_channel.main", "22")
    s.server_forget(OTHER)
    assert [p["name"] for p in s.everyone()] == ["Mochi"] and b not in [p["id"] for p in s.everyone()]
    with s.as_server(OTHER):
        assert s.get("live_channel.main") is None and s.session(sid)["post_message"] == ""
    s.server_forget(HOME)                                     # never the home server
    assert [p["name"] for p in s.people()] == ["Mochi"]


class Channel:
    """A Discord text channel stand-in that remembers what was sent and edited."""
    def __init__(self, cid):
        self.id, self.sent, self.edits, self._n = cid, [], [], cid * 10

    async def send(self, **kw):
        self._n += 1
        msg = types.SimpleNamespace(id=self._n, embeds=[kw.get("embed")], attachments=[], channel=self)

        async def edit(**ekw):
            self.edits.append(ekw)
        msg.edit = edit
        self.sent.append(msg)
        return msg

    async def fetch_message(self, mid):
        return next(m for m in self.sent if m.id == mid)


def make_bot():
    s = config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "GUILD_ID": str(HOME)})
    store = Store(":memory:", home_server=HOME)
    groups.init(store)
    pings = []
    pinger = Pinger(store, None)
    pinger.friend_live = lambda name, where: pings.append(name)
    bot = PromoBot(s, store, pinger, Watcher(store, {}, {}))
    chans = {11: Channel(11), 22: Channel(22)}
    bot.get_channel = lambda cid: chans.get(int(cid))
    return bot, store, chans, pings


async def test_one_go_live_card_per_server_that_follows():
    bot, store, chans, pings = make_bot()
    store.server_add(OTHER, "Art Pals HQ")
    bot._served.add(OTHER)
    a = store.add_person("Mochi", "flavr")
    store.add_account(a, "twitch", "mochi")
    store.put("live_channel.flavr", "11")
    with store.as_server(OTHER):
        store.add_person("Mochi")
        store.put("live_channel.main", "22")
        only_other = store.add_person("Kuro")
    person = next(p for p in store.everyone() if p["id"] == a)
    sid = store.start_session(a, 100.0, title="Valheim night", url="https://twitch.tv/mochi", platforms=["twitch"])
    session = store.session(sid)
    live_on = {"twitch": {"title": "Valheim night", "url": "https://twitch.tv/mochi"}}
    ch, msg = await bot.post_start(person, session, live_on)
    assert (ch, msg) == ("11", str(chans[11].sent[0].id))            # home's ids go back to the caller
    assert len(chans[11].sent) == 1 and len(chans[22].sent) == 1
    assert pings == ["Mochi"]                                         # the owner's "friend is live" ping: once, for home
    store.update_session(sid, post_channel=ch, post_message=msg)      # what the watcher / dispatcher does
    with store.as_server(OTHER):
        assert store.session(sid)["post_message"] == str(chans[22].sent[0].id)
    assert store.current == HOME                                      # the server context doesn't leak
    # an edit and the end reach both cards
    await bot.post_change(person, store.session(sid), live_on)
    assert len(chans[11].edits) == 1 and len(chans[22].edits) == 1
    store.update_session(sid, ended_at=4000.0)
    await bot.post_end(person, store.session(sid))
    assert len(chans[11].edits) == 2 and len(chans[22].edits) == 2
    assert chans[22].edits[-1]["embed"].title == "Mochi was live"
    # someone only the other server follows: a card there, nothing at home, no ping for the owner
    kuro = next(p for p in store.everyone() if p["id"] == only_other)
    sid2 = store.start_session(only_other, 200.0, title="art", url="https://x", platforms=["twitch"])
    assert await bot.post_start(kuro, store.session(sid2), live_on) == ("", "")
    assert len(chans[11].sent) == 1 and len(chans[22].sent) == 2 and pings == ["Mochi"]
    # a server the bot no longer serves gets nothing
    bot.drop(OTHER)
    sid3 = store.start_session(a, 9000.0, title="again", url="https://x", platforms=["twitch"])
    await bot.post_start(person, store.session(sid3), live_on)
    assert len(chans[11].sent) == 2 and len(chans[22].sent) == 2
    await bot.close()


class Inter:
    """A slash command interaction stand-in for PromoBot.gate."""
    def __init__(self, guild_id, user_id, command, name=""):
        self.guild_id, self.type = guild_id, discord.InteractionType.application_command
        self.user = types.SimpleNamespace(id=user_id, guild_permissions=types.SimpleNamespace(manage_guild=True))
        self.command = types.SimpleNamespace(qualified_name=command)
        self.namespace = types.SimpleNamespace(name=name)
        self.said = []
        self.response = types.SimpleNamespace(send_message=self._say)

    async def _say(self, text, **kw):
        self.said.append(text)


async def gate(bot, store, inter):
    """Run the gate in its own task, like Discord does for each command; returns (allowed, server it ran as)."""
    async def run():
        ok = await bot.gate(inter)
        return ok, store.current
    return await asyncio.create_task(run())


async def test_the_gate_picks_the_server_and_refuses_what_it_may_not_do():
    bot, store, chans, _ = make_bot()
    store.server_add(OTHER, "Art Pals HQ")
    a = store.add_person("Mochi", "flavr")
    # home, and DMs: as before
    assert await gate(bot, store, Inter(HOME, 7, "pings view")) == (True, HOME)
    assert await gate(bot, store, Inter(None, 7, "live")) == (True, HOME)
    # a server that isn't served: refused with a sentence
    i = Inter(OTHER, 7, "live")
    assert (await gate(bot, store, i))[0] is False and "isn't set up" in i.said[0]
    bot._served.add(OTHER)
    assert await gate(bot, store, Inter(OTHER, 7, "live")) == (True, OTHER)
    assert store.current == HOME                                # each command has its own context
    # home-only commands
    for cmd in ("pings set", "host setup", "calendar share", "setup youtube-check", "server allow"):
        i = Inter(OTHER, 7, cmd)
        assert (await gate(bot, store, i))[0] is False and "isn't available" in i.said[0], cmd
    assert (await gate(bot, store, Inter(OTHER, 7, "setup live-channel")))[0] is True
    # a streamer two servers follow: only the bot's owner changes the shared facts
    with store.as_server(OTHER):
        store.add_person("Mochi")
        store.add_person("Kuro")
    i = Inter(OTHER, 7, "friend edit", name="Mochi")
    assert (await gate(bot, store, i))[0] is False and "another server" in i.said[0]
    assert (await gate(bot, store, Inter(OTHER, 7, "friend edit", name="Kuro")))[0] is True
    assert (await gate(bot, store, Inter(OTHER, 7, "friend hide", name="Mochi")))[0] is True     # per-server: fine
    assert (await gate(bot, store, Inter(OTHER, 1, "friend edit", name="Mochi")))[0] is True     # user 1 = OWNER_ID
    # suggestions while typing are never answered with text
    i = Inter(OTHER + 5, 7, "friend edit")
    i.type = discord.InteractionType.autocomplete
    assert (await gate(bot, store, i))[0] is False and i.said == []
    # a bot without GUILD_ID keeps one list for every server it is in (the old behaviour)
    plain = Store(":memory:")
    bot2 = PromoBot(config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1"}), plain, Pinger(plain, None), Watcher(plain, {}, {}))
    assert await gate(bot2, plain, Inter(OTHER, 7, "pings view")) == (True, 0)
    await bot.close()
    await bot2.close()


async def test_owner_dms_are_for_the_home_server_only():
    bot, store, _, _ = make_bot()
    sent = []
    user = types.SimpleNamespace(send=lambda *a, **k: _put(sent, a))
    bot.get_user = lambda uid: user
    await bot.dm_owner("home")
    with store.as_server(OTHER):
        await bot.dm_owner("other")
        await bot.dm_share(["other share"])
    assert [a[0] for a in sent] == ["home"]
    await bot.close()


async def _put(box, item):
    box.append(item)


# ── the test stack (TEST_MODE, docs/TEST_STACK.md) ───────────────────────

def test_rehome_moves_the_copied_data_to_the_test_server():
    s = Store(":memory:", home_server=HOME)
    a = s.add_person("Mochi", "flavr")
    s.put("live_channel.flavr", "11")
    assert s.rehome(HOME) is False and s.rehome(0) is False
    assert s.rehome(OTHER) is True and s.server == OTHER
    assert [(p["id"], p["grp"]) for p in s.people()] == [(a, "flavr")] and s.get("live_channel.flavr") == "11"
    assert [r["id"] for r in s.servers()] == [OTHER] and s.get("home_server") == OTHER


async def test_test_mode_keeps_posts_in_the_test_server():
    s = config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "GUILD_ID": str(HOME), "TEST_MODE": "1", "TEST_CHANNEL": "55"})
    assert config.problems(config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "TEST_MODE": "1"}))   # needs GUILD_ID
    store = Store(":memory:", home_server=HOME)
    groups.init(store)
    bot = PromoBot(s, store, Pinger(store, None), Watcher(store, {}, {}))
    mine = types.SimpleNamespace(id=55, guild=types.SimpleNamespace(id=HOME))
    also_mine = types.SimpleNamespace(id=56, guild=types.SimpleNamespace(id=HOME))
    live = types.SimpleNamespace(id=11, guild=types.SimpleNamespace(id=OTHER))       # the live server's channel
    known = {55: mine, 56: also_mine, 11: live}
    discord.Client.get_channel, saved = (lambda self, cid, /: known.get(int(cid))), discord.Client.get_channel
    try:
        assert bot.get_channel(56) is also_mine          # a channel of the test server: itself
        assert bot.get_channel(11) is mine               # the live server's channel: the test channel instead
        assert bot.get_channel(999) is mine              # a channel the test bot can't see at all: the same
        bot.settings.test_channel = 0
        assert bot.get_channel(11) is None               # no TEST_CHANNEL: nothing is posted
        bot.settings.test_mode = False
        assert bot.get_channel(11) is live               # the live stack: discord.py's own answer
    finally:
        discord.Client.get_channel = saved
    assert "test" in [c.name for c in bot.tree.get_commands()]          # /test replay exists only here
    # talents never get DMs from the test stack: a share for someone else goes to the owner
    bot.settings.test_mode = True
    asked = []
    bot.get_user = lambda uid: asked.append(uid) or types.SimpleNamespace(send=lambda *a, **k: _put([], a))
    await bot.dm_share(["hi"], user_id=4242)
    assert asked == [1]
    await bot.close()


async def test_live_stack_export_and_the_test_stacks_copy(tmp_path):
    """The live stack hands a plain copy to whoever has LINK_KEY; the test stack's Backups page
    fetches it, and after the restart the data is there."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from flavrpromo import backup, backup_page
    from flavrpromo.backup import Backups
    from flavrpromo.server import Server
    live = Store(tmp_path / "live" / backup.DB_NAME, home_server=HOME)
    live.add_person("Mochi", "flavr")
    srv = Server(live)
    srv.data_dir = str(tmp_path / "live")
    async with TestClient(TestServer(srv.app())) as live_client:
        assert (await live_client.get("/export")).status == 404                 # LINK_KEY not set: the page is off
        srv.link_key = "s3cret-word"
        assert (await live_client.get("/export", headers={"X-Promo-Key": "wrong"})).status == 404
        r = await live_client.get("/export", headers={"X-Promo-Key": "s3cret-word"})
        body = await r.read()
        assert r.status == 200 and body[:2] == b"\x1f\x8b" and b"DISCORD_TOKEN" not in body
        # the test stack
        test_data = tmp_path / "test"
        mine = Store(test_data / backup.DB_NAME, home_server=OTHER)
        b = Backups(mine, test_data, tmp_path / "test-backups", "")
        assert "Copy from the live bot" not in backup_page.page(b)              # only with LIVE_URL + LINK_KEY
        b.live_url, b.link_key = str(live_client.make_url("")).rstrip("/"), "s3cret-word"
        assert "Copy from the live bot" in backup_page.page(b)
        stopped = []

        async def restart():
            stopped.append(True)
        b.restart = restart
        app = web.Application()
        backup_page.add_routes(app, b)
        async with TestClient(TestServer(app)) as client:
            html = await (await client.post("/settings/backup", data={"action": "copy"})).text()
            assert "tick the box" in html
            b.link_key = "not-the-key"
            html = await (await client.post("/settings/backup", data={"action": "copy", "sure": "1"})).text()
            assert "said no" in html and not backup.restore_waiting(test_data)
            b.link_key = "s3cret-word"
            html = await (await client.post("/settings/backup", data={"action": "copy", "sure": "1"})).text()
            assert "Restoring" in html and backup.restore_waiting(test_data)
            await asyncio.sleep(1.2)
            assert stopped == [True]
    # the next start: unpack, then the test server takes the copied data over
    res = backup.restore_pending(test_data, tmp_path / "test-backups", "")
    assert res["ok"] and res["counts"]["people"] == 1
    again = Store(test_data / backup.DB_NAME, home_server=OTHER)
    assert again.server == HOME and again.people(server=OTHER) == []
    assert again.rehome(OTHER) and [p["name"] for p in again.people()] == ["Mochi"]


async def test_replay_posts_edits_and_ends_a_stand_in_stream():
    s = config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "GUILD_ID": str(HOME), "TEST_MODE": "1", "TEST_CHANNEL": "55"})
    store = Store(":memory:", home_server=HOME)
    groups.init(store)
    bot = PromoBot(s, store, Pinger(store, None), Watcher(store, {}, {}))
    chan = Channel(55)
    bot.get_channel = lambda cid: chan
    a = store.add_person("Mochi", "flavr")
    store.put("live_channel.flavr", "11")                    # the live server's channel id, as copied
    old = store.start_session(a, 1000.0, title="Valheim night", url="https://twitch.tv/mochi", platforms=["twitch"],
                              links={"twitch": "https://twitch.tv/mochi"})
    store.update_session(old, ended_at=4600.0, post_channel="11", post_message="999")
    test = next(c for c in bot.tree.get_commands() if c.name == "test")
    replay = next(c for c in test.commands if c.name == "replay")
    inter = Inter(HOME, 1, "test replay", name="Mochi")
    said = []
    inter.followup = types.SimpleNamespace(send=lambda text, **k: _put(said, text))
    await replay.callback(inter, "Mochi", 0)
    assert len(chan.sent) == 1 and len(chan.edits) == 2 and chan.edits[-1]["embed"].title == "Mochi was live"
    assert said == ["Replay done."]
    # the stand-in stream is gone again and the real one is untouched
    assert store.last_session(a)["id"] == old and store.session(old)["post_message"] == "999"
    await bot.close()


async def test_each_served_server_gets_its_own_calendar_loop():
    bot, store, _, _ = make_bot()
    ran = []

    class Poster:
        def __init__(self):
            self.made_as = store.current

        async def run(self):
            ran.append(store.current)       # the loop's task inherited the server it was started for

        def poke(self):
            pass
    home = Poster()
    bot.calendar = home
    bot.poster_factory = Poster
    synced = []
    bot.tree.copy_global_to = lambda guild: None

    async def sync(guild=None):
        synced.append(guild.id)
    bot.tree.sync = sync
    bot.ready_event.set()
    await bot.adopt(types.SimpleNamespace(id=OTHER, name="Art Pals HQ", owner_id=9))
    await asyncio.sleep(0.01)
    assert synced == [OTHER] and ran == [OTHER] and bot._posters[OTHER].made_as == OTHER
    assert store.server_row(OTHER)["name"] == "Art Pals HQ" and bot.serves(OTHER) and bot.serves(HOME)
    assert bot.calendar is home
    with store.as_server(OTHER):
        assert bot.calendar is bot._posters[OTHER]
    bot.drop(OTHER)
    assert not bot.serves(OTHER) and OTHER not in bot._posters
    await bot.close()


def test_a_corrected_guild_id_becomes_home_again(tmp_path):
    """One start with a wrong GUILD_ID used to leave the wrong server as home for good, and commands in
    the right server were answered "this server isn't set up" (Sen's live stack, 2026-12-03)."""
    path = tmp_path / "flavr_promo.db"
    s = Store(path, home_server=OTHER)                       # the start with the wrong id
    s.add_person("Mochi", "flavr")
    s.put("calendar_channel", 55)
    s._db.close()
    s = Store(path, home_server=HOME)                        # GUILD_ID corrected
    assert s.server == OTHER                                 # the Store alone still remembers the first one
    assert s.follow_guild_id(HOME) == "moved" and s.server == HOME
    assert [p["name"] for p in s.people()] == ["Mochi"] and s.get("calendar_channel") == 55
    assert [x["id"] for x in s.servers()] == [HOME]
    assert s.follow_guild_id(HOME) == "" and s.follow_guild_id(0) == ""
    s._db.close()
    assert Store(path, home_server=HOME).server == HOME      # and it is remembered


def test_guild_id_naming_a_served_other_server_changes_nothing():
    """GUILD_ID set to a server that has its own list must not swap homes: that would throw its list away."""
    s = Store(":memory:", home_server=HOME)
    s.add_person("Mochi", "flavr")
    s.put("allowed_servers", [OTHER])
    assert s.follow_guild_id(OTHER) == "kept" and s.server == HOME
    s.put("allowed_servers", [])
    with s.as_server(OTHER):
        s.put("calendar_channel", 9)                         # a setting of its own is enough too
    assert s.follow_guild_id(OTHER) == "kept" and s.server == HOME
    assert [p["name"] for p in s.people()] == ["Mochi"]


def test_move_home_keeps_the_list_and_forgets_the_old_servers_places():
    """/server move + a changed GUILD_ID (Store.move_home, Sen 2026-12-03): a real move to a NEW Discord
    server. The streamer list and settings come along; channel, post and role ids of the old server go."""
    s = Store(":memory:", home_server=HOME)
    pid = s.add_person("Mochi", "flavr")
    s.set_talent(pid, talent_channel="777")
    s.put("live_channel.flavr", "111")
    s.put("calendar_channel.flavr", "222")
    s.put("calendar_post.flavr", {"message": "333"})
    s.put("promo.roles", [5])
    s.put("quiet_hours", [1, 7])                             # not a place in the old server: stays
    s.put(Store.MOVE_KEY, {"to": OTHER})
    assert s.move_home(HOME) is False and s.move_home(0) is False
    assert s.move_home(OTHER) is True and s.server == OTHER
    assert [p["name"] for p in s.people()] == ["Mochi"] and s.people()[0]["talent_channel"] == ""
    for gone in ("live_channel.flavr", "calendar_channel.flavr", "calendar_post.flavr", "promo.roles", Store.MOVE_KEY):
        assert s.get(gone) is None, gone
    assert s.get("quiet_hours") == [1, 7]
    assert s.get(Store.LEFT_KEY) == HOME                     # flavrpromo/bot.py takes the commands away there
    assert [x["id"] for x in s.servers()] == [OTHER]


def test_move_home_never_lands_on_a_server_with_its_own_list():
    s = Store(":memory:", home_server=HOME)
    s.add_person("Mochi", "flavr")
    s.put("live_channel.flavr", "111")
    s.put("allowed_servers", [OTHER])
    assert s.move_home(OTHER) is False and s.server == HOME and s.get("live_channel.flavr") == "111"


async def test_server_move_command_and_waiting_server():
    """/server move exists, and the server it names is one the bot may sit in before GUILD_ID changes."""
    bot, store = make_bot()[:2]
    server = next(c for c in bot.tree.get_commands() if c.name == "server")
    assert sorted(c.name for c in server.commands) == ["allow", "forget-archive", "list", "move", "remove"]
    assert bot.moving_to() == 0
    store.put(Store.MOVE_KEY, {"to": 424242})
    assert bot.moving_to() == 424242

    class Guild:                                            # a stand-in for the new server the owner added the bot to
        id, name, owner_id, left = 424242, "New home", 1, False

        async def leave(self):
            self.left = True
    g = Guild()
    await bot.on_guild_join(g)
    assert g.left is False                                  # not on the allow list, but it is where home is going
    await bot.close()


def test_start_up_settles_home_by_guild_id(tmp_path):
    """flavrpromo/__main__.py settle_home: with a /server move note the old server's places are forgotten,
    without one (a GUILD_ID that was wrong once) they are kept."""
    from flavrpromo.__main__ import settle_home
    for note, kept in ((True, None), (False, "111")):
        s = Store(":memory:", home_server=HOME)
        s.add_person("Mochi", "flavr")
        s.put("live_channel.flavr", "111")
        if note:
            s.put(Store.MOVE_KEY, {"to": OTHER})
        settle_home(s, config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "GUILD_ID": str(OTHER)}))
        assert s.server == OTHER and [p["name"] for p in s.people()] == ["Mochi"]
        assert s.get("live_channel.flavr") == kept
    # the test stack is left to its own re-homing
    s = Store(":memory:", home_server=HOME)
    settle_home(s, config.load({"DISCORD_TOKEN": "t", "OWNER_ID": "1", "GUILD_ID": str(OTHER), "TEST_MODE": "1"}))
    assert s.server == HOME


def test_forget_strays_only_drops_what_is_outside_the_home_server():
    """/server move with the home's own id (Sen 2026-12-03: GUILD_ID was changed before the command):
    left-overs of the older server go, places that are in this server stay."""
    s = Store(":memory:", home_server=HOME)
    old, new = s.add_person("Mochi", "flavr"), s.add_person("Kuro", "flavr")
    s.set_talent(old, talent_channel="901")                  # a channel of the older server
    s.set_talent(new, talent_channel="12")                   # one that is here
    s.put("talent_post.%d" % old, {"message": "1"})
    s.put("live_channel.flavr", "900")
    s.put("live_channel.friends", "11")
    s.put("calendar_channel.flavr", "902")
    s.put("calendar_post.flavr", {"message": "5"})
    s.put("promo.roles", [70, 71])
    here = {"11", "12"}
    n = s.forget_strays(lambda c: c in here, lambda r: r == 71)
    assert n == {"live": 1, "calendar": 1, "talent": 1, "roles": 1, "cards": 0}
    assert s.get("live_channel.flavr") is None and s.get("live_channel.friends") == "11"
    assert s.get("calendar_channel.flavr") is None and s.get("calendar_post.flavr") is None
    assert s.get("talent_post.%d" % old) is None and s.get("promo.roles") == [71]
    by = {p["name"]: p["talent_channel"] for p in s.people()}
    assert by == {"Mochi": "", "Kuro": "12"}
    assert sum(s.forget_strays(lambda c: c in here, lambda r: r == 71).values()) == 0     # a second run finds nothing


async def test_server_move_to_home_tidies_through_the_commands_page():
    from flavrpromo import command_forms
    bot, store = make_bot()[:2]
    store.put("live_channel.flavr", "900")

    class Thing:
        def __init__(self, id):
            self.id = id

    class Guild:
        id, name, channels, threads, roles = HOME, "Home", [Thing(11)], [], [Thing(71)]
    bot.get_guild = lambda gid: Guild() if gid == HOME else None
    r = await command_forms.run(bot, "server move", {"server": str(HOME)})
    assert "1 go-live channel(s)" in r["messages"][0]["text"] and store.get("live_channel.flavr") is None
    r = await command_forms.run(bot, "server move", {"server": str(HOME)})
    assert "Nothing to tidy" in r["messages"][0]["text"]
    await bot.close()
