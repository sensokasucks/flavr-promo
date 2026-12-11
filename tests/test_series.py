"""The website's Uploads row, Series and premieres (Sen 2026-12-10; flavrpromo/series.py, sitelink._videos,
the edits series_add / series_update / series_remove / series_hide, Tile.premiere). No network, no Discord:
YouTube is a stand-in that counts its calls."""

from datetime import datetime
from zoneinfo import ZoneInfo

from flavrpromo import calendar, render, series
from flavrpromo.sitelink import AutoPictures, EditApplier, Refused, auto_in_use, build_snapshot
from test_sitelink import MANAGER, OWNER, STRANGER, TALENT, manages_other_only, world

NOW = 1796300000.0
DAY = 86400


def vod(s, pid, at, game, url, title="", thumb=""):
    """A finished stream of ``game`` with a VOD."""
    sid = s.start_session(pid, at, title=title or f"{game} stream", url="https://twitch.tv/mochitv")
    s.segment_add(sid, pid, game, at)
    s.segment_close(sid, at + 3600)
    s.update_session(sid, ended_at=at + 3600, vod_url=url, vod_thumb=thumb)
    return sid


def talent(snap, name="Mochi"):
    return next(t for t in snap["talents"] if t["name"] == name)


def test_playthroughs_from_a_games_vods():
    """Three or more streams of one game with a VOD = a playthrough, Part 1 first; Just Chatting never."""
    s, mochi, kuro = world()
    for n in range(4):
        vod(s, mochi, NOW - (10 - n) * DAY, "Stardew Valley", f"https://twitch.tv/videos/{n}", thumb=f"https://x/{n}.jpg")
    for n in range(3):
        vod(s, mochi, NOW - (9 - n) * DAY, "Just Chatting", f"https://twitch.tv/videos/j{n}")
    vod(s, mochi, NOW - DAY, "Hades", "https://twitch.tv/videos/h1")          # once: not a series
    snap = build_snapshot(s, tz="UTC", now=NOW)
    m = talent(snap)
    assert [x["title"] for x in m["series"]] == ["Stardew Valley"]
    sv = m["series"][0]
    assert sv["kind"] == "playthrough" and sv["id"] == series.auto_id("stardew valley") and sv["count"] == 4
    assert [e["n"] for e in sv["episodes"]] == [1, 2, 3, 4]
    assert [e["url"] for e in sv["episodes"]][0] == "https://twitch.tv/videos/0"      # oldest = Part 1
    assert sv["hidden"] is False and sv["state"] == "ok"


def test_long_playthrough_sends_its_newest_episodes_with_their_numbers(tmp_path):
    s, mochi, _ = world()
    for n in range(series.MAX_EPISODES + 5):
        vod(s, mochi, NOW - (100 - n) * DAY, "Valheim", f"https://twitch.tv/videos/{n}", thumb=f"https://x/{n}.jpg")
    auto = AutoPictures(tmp_path)
    sv = talent(build_snapshot(s, tz="UTC", now=NOW, auto=auto))["series"][0]
    assert sv["count"] == series.MAX_EPISODES + 5 and len(sv["episodes"]) == series.MAX_EPISODES
    assert sv["episodes"][0]["n"] == 6 and sv["episodes"][-1]["n"] == series.MAX_EPISODES + 5
    # a picture for every episode sent (Sen 2026-12-11: the 13th showed only its number); fetched a few a round
    assert len(auto.wanted) == series.MAX_EPISODES
    for key in list(auto.wanted):
        auto.save(key, b"jpg")
    snap = build_snapshot(s, tz="UTC", now=NOW, auto=auto)
    thumbs = [e["thumb"] for e in talent(snap)["series"][0]["episodes"] if e["thumb"]]
    assert len(thumbs) == series.MAX_EPISODES and all(auto_in_use(snap)[n] == "thumb" for n in thumbs)   # sent to the website


def test_uploads_row_and_premieres():
    s, mochi, _ = world()
    s.add_upload(mochi, "youtube", "aaaaaaaaaaa", "video", NOW - 2 * DAY, "Cooking", "https://www.youtube.com/watch?v=aaaaaaaaaaa")
    s.add_upload(mochi, "youtube", "bbbbbbbbbbb", "short", NOW - DAY, "Oops", "https://www.youtube.com/watch?v=bbbbbbbbbbb", length=40)
    s.add_upload(mochi, "youtube", "ccccccccccc", "premiere", NOW + DAY, "Movie night", "https://www.youtube.com/watch?v=ccccccccccc")
    s.add_upload(mochi, "youtube", "ddddddddddd", "video", NOW - 90 * DAY, "Ancient", "https://www.youtube.com/watch?v=ddddddddddd")
    # the premiere's waiting room is on the calendar like any YouTube waiting room (watcher._save_scheduled)
    s.replace_scheduled(mochi, "youtube", [{"key": "ccccccccccc", "at": NOW + DAY, "title": "Movie night",
                                            "url": "https://www.youtube.com/watch?v=ccccccccccc"}], now=NOW)
    s.replace_scheduled(mochi, "twitch", [{"key": "t1", "at": NOW + 2 * DAY, "title": "Art", "url": "https://twitch.tv/mochitv"}], now=NOW)
    m = talent(build_snapshot(s, tz="UTC", now=NOW))
    assert [(u["kind"], u["title"]) for u in m["uploads"]] == [("short", "Oops"), ("video", "Cooking")]
    assert m["uploads"][0]["length"] == 40
    assert [(x["title"], x["premiere"]) for x in m["streams"]] == [("Movie night", True), ("Art", False)]


def test_premiere_tag_on_the_board():
    s, mochi, _ = world()
    tz = ZoneInfo("UTC")
    s.add_upload(mochi, "youtube", "ccccccccccc", "premiere", NOW + 3600, "Movie night", "https://www.youtube.com/watch?v=ccccccccccc")
    s.replace_scheduled(mochi, "youtube", [{"key": "ccccccccccc", "at": NOW + 3600, "title": "Movie night",
                                            "url": "https://www.youtube.com/watch?v=ccccccccccc"}], now=NOW)
    start = datetime.fromtimestamp(NOW, tz).replace(hour=0, minute=0, second=0, microsecond=0)
    week = calendar.build_week(s, "flavr", start, NOW, tz, days=2)
    tile = next(t for day in week.days for t in day)
    assert tile.premiere is True
    html = render._tile(tile, week, lambda u: "")
    assert "PREMIERE" in html


async def test_series_edits_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731

    async def refused(e):
        try:
            await a.apply(e)
        except Refused as r:
            return str(r)
        raise AssertionError("should have been refused")

    man = {"id": "s-0123456789", "kind": "manual", "title": "Cooking with Mochi", "blurb": "Every Sunday",
           "episodes": [{"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "title": ""},
                        {"url": "https://twitch.tv/videos/5", "title": "Part two"}]}
    await a.apply(edit("series_add", TALENT, talent=str(mochi), series=man))
    row = s.series_get("s-0123456789")
    assert row["kind"] == "manual" and row["state"] == "waiting" and len(row["episodes"]) == 2
    # strangers, a talent on someone else's page, bad links, bad playlists: refused
    await refused(edit("series_add", STRANGER, talent=str(mochi), series=dict(man, id="s-1111111111")))
    await refused(edit("series_add", TALENT, talent=str(kuro), series=dict(man, id="s-2222222222")))
    await refused(edit("series_add", TALENT, talent=str(mochi),
                       series=dict(man, id="s-3333333333", episodes=[{"url": "javascript:alert(1)", "title": ""}])))
    await refused(edit("series_add", TALENT, talent=str(mochi),
                       series={"id": "s-4444444444", "kind": "playlist", "title": "X", "playlist": "not a list"}))
    await refused(edit("series_add", TALENT, talent=str(mochi), series=dict(man, id="g-0123456789")))
    # a manager of a server that follows Mochi may; the playlist kind
    await a.apply(edit("series_add", MANAGER, talent=str(mochi),
                       series={"id": "s-5555555555", "kind": "playlist", "title": "Elden Ring blind",
                               "playlist": "PLabcdefghijklmnop"}))
    # update: the kind never changes; changed links are looked at again
    s.series_update("s-0123456789", state="ok", fetched_at=NOW)
    await a.apply(edit("series_update", TALENT, talent=str(mochi), series=dict(man, title="Cooking!", kind="playlist")))
    row = s.series_get("s-0123456789")
    assert row["title"] == "Cooking!" and row["kind"] == "manual" and row["state"] == "ok"
    await a.apply(edit("series_update", TALENT, talent=str(mochi),
                       series=dict(man, episodes=man["episodes"][:1])))
    assert s.series_get("s-0123456789")["state"] == "waiting"
    # hide a playthrough; only "g-" ids
    gid = series.auto_id("Valheim")
    await a.apply(edit("series_hide", TALENT, talent=str(mochi), series=gid, hidden=True))
    assert series.hidden(s)[str(mochi)] == [gid]
    await refused(edit("series_hide", TALENT, talent=str(mochi), series="s-0123456789", hidden=True))
    await a.apply(edit("series_remove", TALENT, talent=str(mochi), series="s-5555555555"))
    assert s.series_get("s-5555555555") is None
    await refused(edit("series_remove", TALENT, talent=str(kuro), series="s-0123456789"))


async def test_email_talent_may_make_their_own_series():
    s, mochi, _ = world()
    a = EditApplier(s, OWNER, manages_other_only)
    me = "m0123456789abcdef"
    s.put("site_email_people", {str(mochi): me})
    await a.apply({"id": 1, "op": "series_add", "by": me, "data": {
        "talent": str(mochi), "series": {"id": "s-0123456789", "kind": "manual", "title": "Shorts",
                                         "episodes": [{"url": "https://youtu.be/aaaaaaaaaaa", "title": ""}]}}})
    assert s.series_get("s-0123456789")["added_by"] == "email"


class FakeYouTube:
    """Stand-in for platforms.youtube.YouTube's series calls."""
    api_key = "k"

    def __init__(self, owner="UCmochimochimochimochimo"):
        self.owner, self.calls = owner, []

    async def playlist_info(self, pid):
        self.calls.append("playlists")
        return None if pid.endswith("gone") else {"channel_id": self.owner, "title": "List"}

    async def playlist_items(self, pid, limit):
        self.calls.append("playlistItems")
        return [{"video_id": "v%010d" % n, "title": f"Part {n}", "at": NOW - (5 - n) * DAY,
                 "thumb": f"https://i.ytimg.com/vi/v{n}/hqdefault.jpg"} for n in range(1, 4)]

    async def video_facts(self, ids):
        self.calls.append("videos")
        return {i: {"title": "From YouTube", "at": NOW - DAY, "thumb": f"https://i.ytimg.com/vi/{i}/hqdefault.jpg"} for i in ids}


async def test_refresh_reads_own_playlists_and_fills_titles(tmp_path):
    s, mochi, kuro = world()
    acc = s.add_account(mochi, "youtube", "@mochi")
    assert acc
    acc_id = next(x["id"] for x in s.accounts("youtube") if x["person_id"] == mochi)
    s.set_account_info(acc_id, "UCmochimochimochimochimo", "Mochi", "")
    s.series_add(mochi, "s-aaaaaaaaaa", "playlist", "Elden Ring", "", "PLmochiownlist1234", [])
    s.series_add(mochi, "s-bbbbbbbbbb", "playlist", "Stolen", "", "PLsomeoneelse12345", [])
    s.series_add(mochi, "s-cccccccccc", "manual", "Shorts", "", "",
                 [{"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "title": ""},
                  {"url": "https://www.youtube.com/watch?v=bbbbbbbbbbb", "title": "My own words"}])
    yt = FakeYouTube()
    assert await series.refresh(s, yt, NOW) == 3
    own = s.series_get("s-aaaaaaaaaa")
    assert own["state"] == "ok" and [e["title"] for e in own["episodes"]] == ["Part 1", "Part 2", "Part 3"]
    man = s.series_get("s-cccccccccc")
    assert [e["title"] for e in man["episodes"]] == ["From YouTube", "My own words"]
    # a playlist of another channel is refused with a note for My series
    yt2 = FakeYouTube(owner="UCsomeoneelsesomeoneelse")
    s.series_update("s-bbbbbbbbbb", state="waiting")
    await series.refresh(s, yt2, NOW)
    bad = s.series_get("s-bbbbbbbbbb")
    assert bad["state"] == "error" and "another channel" in bad["note"]
    # the push: own series with their state and the YouTube playlist link
    m = talent(build_snapshot(s, tz="UTC", now=NOW, auto=AutoPictures(tmp_path)))
    got = {x["id"]: x for x in m["series"]}
    assert got["s-aaaaaaaaaa"]["link"] == "https://www.youtube.com/playlist?list=PLmochiownlist1234"
    assert got["s-bbbbbbbbbb"]["state"] == "error" and got["s-cccccccccc"]["kind"] == "manual"
    # nothing is due again until REFRESH_EVERY; then only the playlists (manual titles are done)
    yt3 = FakeYouTube()
    assert await series.refresh(s, yt3, NOW + 3600) == 0
    assert await series.refresh(s, yt3, NOW + series.REFRESH_EVERY + 1) == 2


def test_helpers():
    assert series.playlist_id("https://www.youtube.com/playlist?list=PLabcdefghijkl12") == "PLabcdefghijkl12"
    assert series.playlist_id("https://www.youtube.com/watch?v=x&list=PLabcdefghijkl12&index=2") == "PLabcdefghijkl12"
    assert series.playlist_id("UUabcdefghijkl12") == "" and series.playlist_id("") == ""
    assert series.youtube_id("https://youtu.be/aaaaaaaaaaa?t=3") == "aaaaaaaaaaa"
    assert series.youtube_id("https://www.youtube.com/shorts/aaaaaaaaaaa") == "aaaaaaaaaaa"
    assert series.youtube_id("https://twitch.tv/videos/1") == ""
    assert series.clean_episodes([{"url": "http://x", "title": ""}]) is None
