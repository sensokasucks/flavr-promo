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
