"""Kick VODs (Sen 2026-12-15, KICK_VODS): parsing Kick's (unofficial) VOD list, the periodic Kick-only
backfill that swaps a stream's channel / videos-page link for its real VOD, and find_vod at a stream's
end with the picture fallback to YouTube / Twitch. No network: the Kick checker is a fake."""

import json
from datetime import datetime, timezone

from flavrpromo import config
from flavrpromo.platforms.kick import Kick, is_vod_link, parse_vods, vod_time
from flavrpromo.store import Store
from flavrpromo.watcher import Watcher

UUID = "01a27669-8ab0-7e79-8bc3-5e6c547d674f"
START = vod_time("2026-12-14 21:15:58")        # UTC, as Kick sends it
NOW = START + 2 * 86400


def item(uuid=UUID, start="2026-12-14 21:15:58", ms=25847000, live=False, **video):
    """One row of kick.com/api/v2/channels/<slug>/videos, as tested from Sen's PC (trimmed)."""
    return {"id": 1, "slug": "x", "session_title": "Totally normal day at the Country Club", "is_live": live,
            "start_time": start, "duration": ms, "views": 16,
            "thumbnail": {"src": "https://web.kick.com/api/v1/channels/2460391/thumbnail.jpeg?height=720"},
            "categories": [{"name": "VTubers"}],
            "video": {"uuid": uuid, "status": "public", "is_private": False, "is_pruned": False, **video}}


def test_parse_vods_reads_kicks_list():
    rows = parse_vods("sensoka-flavr", [item()])
    assert rows == [{"started_at": START, "ended_at": START + 25847, "title": "Totally normal day at the Country Club",
                     "url": f"https://kick.com/sensoka-flavr/videos/{UUID}",
                     "thumb": f"https://web.kick.com/api/v1/videos/{UUID}/thumbnail.jpeg", "uuid": UUID}]
    assert START == datetime(2026, 12, 14, 21, 15, 58, tzinfo=timezone.utc).timestamp()   # UTC, not local
    assert vod_time("2026-12-14 21:15:58") == vod_time("2026-12-14T21:15:58Z")


def test_parse_vods_leaves_out_live_private_short_and_junk():
    rows = parse_vods("a", [item(live=True), item(is_private=True), item(is_pruned=True), item(status="deleted"),
                            item(ms=70000), item(uuid="bad/uuid"), item(start=""), "junk", item(uuid="b-2")],
                      min_sec=300)
    assert [r["uuid"] for r in rows] == ["b-2"]
    assert parse_vods("a", {"not": "a list"}) == []


def test_is_vod_link():
    assert is_vod_link(f"https://kick.com/a/videos/{UUID}")
    assert not is_vod_link("https://kick.com/a/videos")
    assert not is_vod_link("https://kick.com/a/videos/")
    assert not is_vod_link("https://kick.com/a")
    assert not is_vod_link("https://www.twitch.tv/videos/123")


def test_config_kick_vods_off_unless_set():
    s = config.load({})
    assert (s.kick_vods, s.kick_vods_every_h, s.kick_vod_min_min) == (False, 3, 5)
    s = config.load({"KICK_VODS": "1", "KICK_VODS_EVERY_H": "99", "KICK_VOD_MIN_MIN": "-4"})
    assert (s.kick_vods, s.kick_vods_every_h, s.kick_vod_min_min) == (True, 24, 0)
    for name in ("KICK_VODS", "KICK_VODS_EVERY_H", "KICK_VOD_MIN_MIN"):
        assert name in config.ENV_NAMES


async def test_past_streams_off_without_kick_vods_and_blanks_a_dead_picture():
    k = Kick(None, "", "")
    assert not k.past_ready and await k.past_streams("a", 0, NOW) == []
    k.vods_on = True

    async def vods(slug):
        return parse_vods(slug, [item(), item(uuid="old", start="2026-11-01 10:00:00")])

    async def thumb_ok(url):
        return False
    k.vods, k.thumb_ok = vods, thumb_ok
    rows = await k.past_streams("a", START - 3600, NOW)
    assert [r["uuid"] for r in rows] == [UUID] and rows[0]["thumb"] == ""


class FakeKick:
    """What Watcher needs of the Kick checker: past_ready, past_streams, vods, thumb_ok."""
    ready = past_ready = True

    def __init__(self, rows, pic_ok=True):
        self.rows, self.pic_ok, self.asked = rows, pic_ok, 0

    async def vods(self, slug):
        self.asked += 1
        return list(self.rows)

    async def thumb_ok(self, url):
        return self.pic_ok

    async def past_streams(self, slug, since, until):
        self.asked += 1
        return [{**r, "thumb": r["thumb"] if self.pic_ok else ""} for r in self.rows if since <= r["started_at"] < until]


class Never:
    """A platform checker that must not be asked (run_kick_vods asks Kick only)."""
    ready = True

    async def past_streams(self, *a):
        raise AssertionError("asked")


def world(main="kick", youtube=False):
    store = Store(":memory:")
    pid = store.add_person("Sen", "flavr")
    store.add_account(pid, "kick", "sensoka-flavr")
    if youtube:
        store.add_account(pid, "youtube", "@sen")
    for a in store.people()[0]["accounts"]:
        store.set_account_info(a["id"], "sensoka-flavr" if a["platform"] == "kick" else "UCsen")
    store._db.execute("UPDATE people SET main_platform=? WHERE id=?", (main, pid))
    return store, pid


async def test_kick_round_swaps_the_videos_page_for_the_real_vod():
    store, pid = world()
    # what the watcher saved: live link of the channel, find_vod's videos-page stand-in, the live picture
    sid = store.start_session(pid, START + 60, ended_at=START + 25000, last_seen=START + 25000, platforms=["kick"],
                              links={"kick": "https://kick.com/sensoka-flavr"}, url="https://kick.com/sensoka-flavr",
                              thumb="https://live.jpg", vod_url="https://kick.com/sensoka-flavr/videos", vod_thumb="")
    kick = FakeKick(parse_vods("sensoka-flavr", [item()]))
    w = Watcher(store, {"kick": kick, "youtube": Never(), "twitch": Never()}, {}, clock=lambda: NOW)
    assert await w.backfill(NOW - 3 * 86400, NOW, only={"kick"}) == 0       # nothing new, one swapped
    s = store.session(sid)
    vod = f"https://kick.com/sensoka-flavr/videos/{UUID}"
    assert s["vod_url"] == vod and json.loads(s["links"])["kick"] == vod
    assert s["vod_thumb"] == f"https://web.kick.com/api/v1/videos/{UUID}/thumbnail.jpeg"
    assert store.get(f"yt_backfill.{int(NOW - 3 * 86400)}") is None          # no YouTube bookkeeping row
    # a second round changes nothing more
    assert w._add_missed({"id": pid}, [store.session(sid)], {**(await kick.past_streams("", 0, NOW))[0],
                         "platforms": ["kick"], "links": {"kick": vod}, "thumbs": {"kick": ""}}) == 0


async def test_kick_round_keeps_a_youtube_vod_and_its_picture():
    store, pid = world(main="youtube", youtube=True)
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    sid = store.start_session(pid, START + 60, ended_at=START + 25000, last_seen=START + 25000,
                              platforms=["youtube", "kick"],
                              links={"youtube": yt, "kick": "https://kick.com/sensoka-flavr"}, url=yt,
                              vod_url=yt, vod_thumb="https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg")
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]))}, {}, clock=lambda: NOW)
    await w.backfill(NOW - 3 * 86400, NOW, only={"kick"})
    s = store.session(sid)
    assert s["vod_url"] == yt and s["vod_thumb"].startswith("https://i.ytimg.com/")       # main platform stays
    assert is_vod_link(json.loads(s["links"])["kick"])                                    # Kick copy linked too


async def test_kick_picture_that_does_not_load_keeps_the_one_it_had():
    store, pid = world()
    sid = store.start_session(pid, START + 60, ended_at=START + 25000, last_seen=START + 25000, platforms=["kick"],
                              links={"kick": "https://kick.com/sensoka-flavr"}, thumb="https://live.jpg",
                              vod_url="https://kick.com/sensoka-flavr/videos", vod_thumb="https://old.jpg")
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]), pic_ok=False)}, {}, clock=lambda: NOW)
    await w.backfill(NOW - 3 * 86400, NOW, only={"kick"})
    s = store.session(sid)
    assert is_vod_link(s["vod_url"]) and s["vod_thumb"] == "https://old.jpg"


async def test_kick_round_adds_a_stream_the_watcher_missed():
    store, pid = world()
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]))}, {}, clock=lambda: NOW)
    assert await w.backfill(NOW - 3 * 86400, NOW, only={"kick"}) == 1
    s = store.sessions_between(NOW - 3 * 86400, NOW)[0]
    assert is_vod_link(s["vod_url"]) and s["source"] == "vod"


async def test_kick_off_is_never_asked():
    store, pid = world()
    k = FakeKick(parse_vods("sensoka-flavr", [item()]))
    k.past_ready = False                       # KICK_VODS off
    w = Watcher(store, {"kick": k}, {}, clock=lambda: NOW)
    assert await w.backfill(NOW - 3 * 86400, NOW, everyone=True) == 0 and k.asked == 0


async def test_find_vod_kick_with_picture_fallback_to_youtube():
    store, pid = world(main="kick", youtube=True)
    person = store.people()[0]
    person["main_platform"] = "kick"
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    session = {"started_at": START + 60, "links": json.dumps({"kick": "https://kick.com/sensoka-flavr", "youtube": yt})}
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]), pic_ok=False)}, {}, clock=lambda: NOW)
    url, pic = await w.find_vod(person, session)
    assert url == f"https://kick.com/sensoka-flavr/videos/{UUID}"
    assert pic == "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"
    # Kick's own picture first when it loads
    w.checkers["kick"].pic_ok = True
    assert (await w.find_vod(person, session))[1].startswith("https://web.kick.com/api/v1/videos/")


async def test_find_vod_kick_not_listed_yet_keeps_the_videos_page():
    store, pid = world()
    person = store.people()[0]
    session = {"started_at": START + 60, "links": json.dumps({"kick": "https://kick.com/sensoka-flavr"})}
    w = Watcher(store, {"kick": FakeKick([])}, {}, clock=lambda: NOW)
    assert await w.find_vod(person, session) == ("https://kick.com/sensoka-flavr/videos", "")


# ---- every platform's VOD of one stream (Sen 2026-12-16: "do all three on the same card") ----

async def test_find_vods_keeps_each_platforms_real_vod():
    store, pid = world(main="youtube", youtube=True)
    person = store.people()[0]
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    session = {"started_at": START + 60, "links": json.dumps({"kick": "https://kick.com/sensoka-flavr", "youtube": yt})}
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]))}, {}, clock=lambda: NOW)
    url, pic, found = await w.find_vods(person, session)
    assert url == yt and pic.startswith("https://i.ytimg.com/")                 # main platform still leads
    assert found == {"youtube": yt, "kick": f"https://kick.com/sensoka-flavr/videos/{UUID}"}
    # Kick not listed yet: its videos-page stand-in is not a VOD, so only YouTube is kept
    w.checkers["kick"] = FakeKick([])
    assert (await w.find_vods(person, session))[2] == {"youtube": yt}


async def test_kick_round_adds_the_kick_vod_to_vod_links():
    store, pid = world(main="youtube", youtube=True)
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    sid = store.start_session(pid, START + 60, ended_at=START + 25000, last_seen=START + 25000,
                              platforms=["youtube", "kick"],
                              links={"youtube": yt, "kick": "https://kick.com/sensoka-flavr"}, url=yt,
                              vod_url=yt, vod_thumb="", vod_links={"youtube": yt})
    w = Watcher(store, {"kick": FakeKick(parse_vods("sensoka-flavr", [item()]))}, {}, clock=lambda: NOW)
    await w.backfill(NOW - 3 * 86400, NOW, only={"kick"})
    assert json.loads(store.session(sid)["vod_links"]) == {
        "youtube": yt, "kick": f"https://kick.com/sensoka-flavr/videos/{UUID}"}


def test_push_carries_every_platforms_vod_in_order():
    from flavrpromo.sitelink import _vods_of
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    row = {"vod_url": yt, "vod_links": json.dumps({"kick": f"https://kick.com/a/videos/{UUID}",
                                                    "twitch": "https://www.twitch.tv/videos/123",
                                                    "youtube": yt})}
    assert [v["platform"] for v in _vods_of(row)] == ["youtube", "twitch", "kick"]     # store.PLATFORMS order
    # an older stream with only vod_url still gives its one VOD; a videos-page stand-in gives none
    assert _vods_of({"vod_url": yt, "vod_links": "{}"}) == [{"platform": "youtube", "url": yt}]
    assert _vods_of({"vod_url": "https://kick.com/a/videos", "vod_links": "{}"}) == []
