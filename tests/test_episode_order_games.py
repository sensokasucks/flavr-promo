"""The website's Episodes editor and My streams (Sen 2026-12-11: "episodes can show out of order ... let talents
manually edit and enter them. Also let them set their own games for a stream (sometimes they play more than one)"):
the edits series_episodes / stream_games (sitelink.EditApplier), kept in kv series.FIXES_KEY / STREAM_GAMES_KEY,
and what the push carries back (sitelink._videos "order" / "fixes", sitelink._games_for "games"). No network."""

from flavrpromo import series
from flavrpromo.sitelink import EditApplier, Refused, build_snapshot
from test_series import NOW, DAY, talent, vod
from test_sitelink import OWNER, STRANGER, TALENT, manages_other_only, world


def edit(op, by, **d):
    return {"id": 1, "op": op, "by": str(by), "data": d}


async def refused(a, e):
    try:
        await a.apply(e)
    except Refused as r:
        return str(r)
    raise AssertionError("should have been refused")


async def test_episode_fixes_are_checked_kept_and_sent_back():
    s, mochi, kuro = world()
    for n in range(3):
        vod(s, mochi, NOW - (10 - n) * DAY, "Stardew Valley", f"https://twitch.tv/videos/{n}")
    sid = series.auto_id("stardew valley")
    a = EditApplier(s, OWNER, manages_other_only)
    fixes = [{"url": "https://twitch.tv/videos/0", "n": 0, "title": "", "skip": True},
             {"url": "https://twitch.tv/videos/2", "n": 7, "title": "The big one", "skip": False}]
    await a.apply(edit("series_episodes", TALENT, talent=str(mochi), series=sid, order="date", fixes=fixes))
    sv = talent(build_snapshot(s, tz="UTC", now=NOW))["series"][0]
    assert sv["order"] == "date" and sv["fixes"] == fixes
    assert [e["url"] for e in sv["episodes"]][0] == "https://twitch.tv/videos/0"     # still sent in natural order
    # strangers, someone else's talent, bad numbers / links / orders, someone else's own series: refused
    await refused(a, edit("series_episodes", STRANGER, talent=str(mochi), series=sid, order="", fixes=[]))
    await refused(a, edit("series_episodes", TALENT, talent=str(kuro), series=sid, order="", fixes=[]))
    for bad in ([{"url": "https://x.example/v", "n": 10000}], [{"url": "javascript:alert(1)"}],
                [{"url": "https://x.example/v", "n": True}], [{"url": "https://x.example/v", "title": "x" * 141}], "nope"):
        await refused(a, edit("series_episodes", TALENT, talent=str(mochi), series=sid, order="", fixes=bad))
    await refused(a, edit("series_episodes", TALENT, talent=str(mochi), series=sid, order="random", fixes=[]))
    await refused(a, edit("series_episodes", TALENT, talent=str(mochi), series="s-0123456789", order="", fixes=[]))
    # back to automatic forgets them
    await a.apply(edit("series_episodes", TALENT, talent=str(mochi), series=sid, order="", fixes=[]))
    assert series.fixes(s) == {}
    # an email-linked talent may do it for their own page
    me = "m0123456789abcdef"
    s.put("site_email_people", {str(mochi): me})
    await a.apply({"id": 2, "op": "series_episodes", "by": me,
                   "data": {"talent": str(mochi), "series": sid, "order": "list", "fixes": []}})
    assert series.fixes(s)[f"{mochi}:{sid}"]["order"] == "list"


async def test_removing_a_series_forgets_its_fixes():
    s, mochi, _ = world()
    a = EditApplier(s, OWNER, manages_other_only)
    man = {"id": "s-0123456789", "kind": "manual", "title": "Shorts",
           "episodes": [{"url": "https://youtu.be/aaaaaaaaaaa", "title": ""}]}
    await a.apply(edit("series_add", TALENT, talent=str(mochi), series=man))
    await a.apply(edit("series_episodes", TALENT, talent=str(mochi), series="s-0123456789", order="date",
                       fixes=[{"url": "https://youtu.be/aaaaaaaaaaa", "n": 2, "title": "", "skip": False}]))
    assert talent(build_snapshot(s, tz="UTC", now=NOW))["series"][0]["fixes"][0]["n"] == 2
    await a.apply(edit("series_remove", TALENT, talent=str(mochi), series="s-0123456789"))
    assert series.fixes(s) == {}


async def test_stream_games_reach_the_push_and_the_playthroughs():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    planned = int(NOW + DAY)
    s.replace_scheduled(mochi, "twitch", [{"key": "t1", "at": planned, "title": "Variety night", "game": "Just Chatting",
                                           "url": "https://twitch.tv/mochitv"}], now=NOW)
    # three finished streams the platform called "Just Chatting"; the talent says they were Overwatch 2 + Minecraft
    starts = [int(NOW - (5 - n) * DAY) for n in range(3)]
    for n, at in enumerate(starts):
        vod(s, mochi, at, "Just Chatting", f"https://twitch.tv/videos/{n}")
    for at in starts + [planned]:
        await a.apply(edit("stream_games", TALENT, talent=str(mochi), at=at + 600, games=["Overwatch 2", "Minecraft", "minecraft"]))
    m = talent(build_snapshot(s, tz="UTC", now=NOW))
    st = m["streams"][0]
    assert st["games"] == ["Overwatch 2", "Minecraft"] and st["games_set"] is True and st["auto_games"] == ["Just Chatting"]
    assert st["game"] == "Overwatch 2"
    p = m["past"][0]
    assert p["games_set"] is True and p["played"][0]["game"] == "Just Chatting"          # played stays what the bot saw
    # the named games make playthroughs (Just Chatting never would)
    assert sorted(x["title"] for x in m["series"]) == ["Minecraft", "Overwatch 2"]
    # back to automatic
    await a.apply(edit("stream_games", TALENT, talent=str(mochi), at=planned + 600, games=[]))
    st = talent(build_snapshot(s, tz="UTC", now=NOW))["streams"][0]
    assert st["games"] == ["Just Chatting"] and st["games_set"] is False
    # checks
    await refused(a, edit("stream_games", STRANGER, talent=str(mochi), at=planned, games=["X"]))
    await refused(a, edit("stream_games", TALENT, talent=str(kuro), at=planned, games=["X"]))
    await refused(a, edit("stream_games", TALENT, talent=str(mochi), at=planned, games=["a", "b", "c", "d", "e"]))
    await refused(a, edit("stream_games", TALENT, talent=str(mochi), at="soon", games=["X"]))
    await refused(a, edit("stream_games", TALENT, talent=str(mochi), at=planned, games=[""]))


async def test_stream_collab_marks_members_on_and_off_the_list():
    """Sen 2026-12-11: "let them mark collab streams ... and the collab members", "include collab members not
    on the site": a followed talent's overlapping stream is linked, anyone else is a tag with their link."""
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    at = int(NOW + DAY)
    s.replace_scheduled(mochi, "twitch", [{"key": "t1", "at": at, "title": "Spooky night", "url": "https://twitch.tv/mochitv"}], now=NOW)
    lulu = s.add_person("Lulu", "flavr")                      # followed in the home server, streams at the same time
    s.replace_scheduled(lulu, "twitch", [{"key": "l1", "at": at + 900, "title": "Spooky night (Lulu POV)",
                                          "url": "https://twitch.tv/lulu"}], now=NOW)
    await a.apply(edit("stream_collab", TALENT, talent=str(mochi), at=at, on=True,
                       **{"with": [{"talent": str(lulu)}, {"talent": str(kuro)},
                                   {"name": "Tofu Ichigo", "url": "https://twitch.tv/tofu"}]}))
    snap = build_snapshot(s, tz="UTC", now=NOW)
    st = talent(snap)["streams"][0]
    assert st["collab"] is True
    assert {"talent": str(lulu), "name": "Lulu", "url": ""} in st["collab_with"]
    assert {"talent": str(kuro), "name": "Kuro", "url": ""} in st["collab_with"]      # no stream then: still them
    assert {"talent": "", "name": "Tofu Ichigo", "url": "https://twitch.tv/tofu"} in st["collab_with"]
    ls = talent(snap, "Lulu")["streams"][0]
    assert ls["collab"] is True and any(w["talent"] == str(mochi) for w in ls["collab_with"])    # linked
    # changing the members replaces them; off takes the mark away
    await a.apply(edit("stream_collab", TALENT, talent=str(mochi), at=at, on=True, **{"with": [{"name": "Cara", "url": ""}]}))
    st = talent(build_snapshot(s, tz="UTC", now=NOW))["streams"][0]
    assert [w["name"] for w in st["collab_with"]] == ["Cara"]
    await a.apply(edit("stream_collab", TALENT, talent=str(mochi), at=at, on=False, **{"with": []}))
    st = talent(build_snapshot(s, tz="UTC", now=NOW))["streams"][0]
    assert st["collab"] is False and st["collab_with"] == []
    # checks
    await refused(a, edit("stream_collab", STRANGER, talent=str(mochi), at=at, on=True, **{"with": [{"name": "X", "url": ""}]}))
    await refused(a, edit("stream_collab", TALENT, talent=str(mochi), at=at, on=True, **{"with": []}))
    await refused(a, edit("stream_collab", TALENT, talent=str(mochi), at=at, on=True, **{"with": [{"talent": "999999"}]}))
    await refused(a, edit("stream_collab", TALENT, talent=str(mochi), at=at, on=True,
                          **{"with": [{"name": "X", "url": "javascript:alert(1)"}]}))
