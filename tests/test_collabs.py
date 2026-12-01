"""Collab streams (owner 2026-11-22, flavrpromo/collabs.py): @mentions in titles become possible
collabs, the owner confirms them (DM buttons, /collab, /settings/collabs), and confirmed ones are
highlighted on every calendar. No network, no Discord."""

from datetime import datetime
from zoneinfo import ZoneInfo

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from flavrpromo import collab_page, collabs, groups
from flavrpromo.calendar import build_week, week_start
from flavrpromo.calendar_post import CalendarPoster, embed
from flavrpromo.render import ImageCache, page, tiles_card
from flavrpromo.share import discord_text
from flavrpromo.store import Store
from flavrpromo.web import ics

TZ = ZoneInfo("America/New_York")


def ts(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


NOW = ts(2026, 11, 23, 12)          # Monday noon


def world():
    store = Store(":memory:")
    groups.init(store)
    lulu = store.add_person("Lulu", "flavr")
    store.add_account(lulu, "youtube", "@luluteala")
    pip = store.add_person("Pippa", "friends")
    store.add_account(pip, "youtube", "@pipkinpippa")
    cara = store.add_person("Cara Malone", "friends")
    store.add_account(cara, "twitch", "caramalone")
    return store, lulu, pip, cara


def test_find_mentions_people_groups_and_outsiders():
    store, lulu, pip, cara = world()
    index = collabs.Index(store.people(), groups.keys())

    def who(title, pid):
        return [(p["kind"], p["name"]) for p in collabs.find(title, pid, index)]

    # a friend tags the FlaVR group and a FlaVR member's handle
    assert who("Bricks with @FlaVR and @luluteala!", pip) == [("group", "FlaVR"), ("person", "Lulu")]
    # their own group is like a hashtag (not a collab); their own handle neither; #hashtags never count
    assert who("Cozy night @FlaVR @luluteala #flavr #vtuber", lulu) == []
    # "w/" / "ft." + a name the bot follows (several words too); "with friends" / "with chat" never count
    assert who("Lethal Company w/ Cara Malone", lulu) == [("person", "Cara Malone")]
    assert who("Horror ft. Pippa", lulu) == [("person", "Pippa")]
    assert who("Chill with friends and with chat", lulu) == []
    # an outside streamer by @handle; @everyone and e-mail addresses are not mentions
    assert who("Duo night @SomeoneElse @everyone mail me hi@lulu.com", pip) == [("handle", "@SomeoneElse")]


def test_scan_suggests_once_and_dismissed_stays_dismissed():
    store, lulu, pip, cara = world()
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19), "title": "Collab with @FlaVR"}],
                            now=NOW)
    fresh = collabs.scan(store, NOW)
    assert len(fresh) == 1 and fresh[0]["name"] == "Pippa" and collabs.names(fresh[0]["partners"]) == ["FlaVR"]
    assert collabs.scan(store, NOW) == []                                   # once per stream
    # the title gains a name: the waiting suggestion picks it up
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19),
                                              "title": "Collab with @FlaVR and @caramalone"}], now=NOW)
    collabs.scan(store, NOW)
    row = store.collab_get(fresh[0]["id"])
    assert collabs.names(row["partners"]) == ["FlaVR", "Cara Malone"]
    collabs.decide(store, row["id"], False, NOW)
    # the live stream that replaces the scheduled one: same stream, still "not a collab"
    store.start_session(pip, ts(2026, 11, 26, 19, 5), platforms=["youtube"], title="Collab with @FlaVR LIVE")
    assert collabs.scan(store, NOW + 3 * 86400) == []
    assert store.collab_get(row["id"])["state"] == "dismissed"
    # spotting off: nothing new
    store.put("collab_detect", False)
    store.replace_scheduled(lulu, "youtube", [{"key": "v2", "at": ts(2026, 11, 27, 19), "title": "w/ Pippa"}], now=NOW)
    assert collabs.scan(store, NOW) == []


def test_confirmed_collab_is_highlighted_everywhere():
    store, lulu, pip, cara = world()
    # Pippa's scheduled stream @mentions Lulu; Lulu streams at the same time
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19), "title": "Duo with @luluteala",
                                              "url": "https://www.youtube.com/watch?v=v1"}], now=NOW)
    store.replace_scheduled(lulu, "youtube", [{"key": "v9", "at": ts(2026, 11, 26, 19), "title": "Duo!"}], now=NOW)
    (row,) = collabs.scan(store, NOW)
    friends = build_week(store, "friends", week_start(NOW, TZ), NOW, TZ)
    assert all(not t.collab for t in friends.tiles())                       # only CONFIRMED ones show
    sig = friends.signature()
    collabs.decide(store, row["id"], True, NOW)
    friends = build_week(store, "friends", week_start(NOW, TZ), NOW, TZ)
    flavr = build_week(store, "flavr", week_start(NOW, TZ), NOW, TZ)
    (pt,) = [t for t in friends.tiles() if t.name == "Pippa"]
    (lt,) = [t for t in flavr.tiles() if t.name == "Lulu"]
    assert pt.collab == ["Lulu"] and lt.collab == ["Pippa"]                 # both sides
    assert friends.signature() != sig                                       # the board redraws
    img = lambda u: ""
    board = page(friends, img)
    assert 'class="tile scheduled collab"' in board and "COLLAB" in board and "with Lulu" in board
    assert 'class="c collab"' in tiles_card("friends", "THURSDAY", [pt], TZ, img)
    assert "🤝 *with Lulu*" in embed(friends)["fields"][0][1]
    assert "🤝" in discord_text(friends)
    assert "Pippa (collab with Lulu): Duo" in ics([friends], NOW)
    # the live stream keeps the highlight
    store.start_session(pip, ts(2026, 11, 26, 19, 4), platforms=["youtube"], title="Duo with @luluteala")
    live = build_week(store, "friends", week_start(NOW, TZ), ts(2026, 11, 26, 19, 30), TZ)
    assert [t.collab for t in live.tiles() if t.kind == "live"] == [["Lulu"]]


def test_mark_by_hand_and_pick_stream():
    store, lulu, pip, cara = world()
    store.replace_scheduled(lulu, "youtube", [{"key": "a", "at": ts(2026, 11, 24, 20), "title": "Tue"},
                                              {"key": "b", "at": ts(2026, 11, 27, 20), "title": "Fri"}], now=NOW)
    assert collabs.pick_stream(store, lulu, NOW, TZ)["title"] == "Tue"           # the next one
    assert collabs.pick_stream(store, lulu, NOW, TZ, 5)["title"] == "Fri"        # on Friday
    assert collabs.pick_stream(store, lulu, NOW, TZ, 3) is None
    parts = collabs.partners_from_text(store, "flavr, Pippa, @Outsider, Lulu", lulu)
    assert [(p["kind"], p["name"]) for p in parts] == [("group", "FlaVR"), ("person", "Pippa"), ("handle", "Outsider")]
    cid = collabs.add(store, lulu, ts(2026, 11, 27, 20), parts, "Fri", now=NOW)
    assert store.collab_get(cid)["state"] == "confirmed"
    assert collabs.with_text(collabs.names(parts)) == "with FlaVR, Pippa and Outsider"


class FakeDiscord:
    def __init__(self):
        self.collab_dms = []

    async def dm_collab(self, text, cid):
        self.collab_dms.append((text, cid))


async def test_collab_tick_dms_each_suggestion_once_and_waits_for_quiet_hours(tmp_path):
    store, lulu, pip, cara = world()
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19), "title": "w/ Lulu"}], now=NOW)
    d = FakeDiscord()
    quiet = {"on": True}
    poster = CalendarPoster(store, d, ImageCache(tmp_path), None, clock=lambda: NOW,
                            quiet=lambda: quiet["on"], collab_on=lambda: True)
    await poster.collab_tick()
    assert d.collab_dms == []                       # quiet hours: waits
    quiet["on"] = False
    await poster.collab_tick()
    await poster.collab_tick()
    assert len(d.collab_dms) == 1 and "Possible collab" in d.collab_dms[0][0] and "Lulu" in d.collab_dms[0][0]


async def test_collab_page_confirm_and_mark(tmp_path):
    store, lulu, pip, cara = world()
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19), "title": "w/ Lulu"}], now=NOW)
    store.replace_scheduled(cara, "twitch", [{"key": "t1", "at": ts(2026, 11, 28, 15), "title": "Bricks"}], now=NOW)
    (row,) = collabs.scan(store, NOW)
    poster = CalendarPoster(store, FakeDiscord(), ImageCache(tmp_path), None, clock=lambda: NOW)
    app = web.Application()
    collab_page.add_routes(app, poster)
    async with TestClient(TestServer(app)) as c:
        html = await (await c.get("/settings/collabs")).text()
        assert "Waiting for you" in html and "Pippa" in html and "with Lulu" in html
        r = await c.post("/settings/collabs", data={"action": "confirm", "id": str(row["id"])}, allow_redirects=False)
        assert "Confirmed" in r.headers["Location"] and store.collab_get(row["id"])["state"] == "confirmed"
        at = int(ts(2026, 11, 28, 15))
        r = await c.post("/settings/collabs", data={"action": "link", "stream": f"{cara}:{at}", "tags": "FlaVR"},
                         allow_redirects=False)
        assert "Linked" in r.headers["Location"]
        assert [collabs.names(x["partners"]) for x in store.collabs_between(at - 60, at + 60)] == [["FlaVR"]]
        await c.post("/settings/collabs", data={"action": "detect"}, allow_redirects=False)
        assert store.get("collab_detect") is False


def test_two_way_tag_is_one_question():
    store, lulu, pip, cara = world()
    store.replace_scheduled(pip, "youtube", [{"key": "v1", "at": ts(2026, 11, 26, 19), "title": "w/ @luluteala"}], now=NOW)
    store.replace_scheduled(lulu, "youtube", [{"key": "v2", "at": ts(2026, 11, 26, 19, 10), "title": "w/ @pipkinpippa"}],
                            now=NOW)
    fresh = collabs.scan(store, NOW)
    assert len(fresh) == 1                                      # one DM for the pair
    collabs.decide(store, fresh[0]["id"], True, NOW)
    rows = store.collabs_between(NOW, NOW + 7 * 86400)
    assert [r["state"] for r in rows] == ["confirmed", "confirmed"]


async def test_link_streams_that_start_at_different_times_and_tag_outsiders(tmp_path):
    """Owner 2026-12-01: NiiCola and Cara Malone streamed together on Tue Nov 24 with no way to mark it; link
    several streams as one collab (they may start and end at different times) and tag people the bot doesn't
    follow, with their channel link."""
    store, lulu, pip, cara = world()
    nii = store.add_person("NiiCola", "friends")
    store.add_account(nii, "youtube", "@niicola")
    day = ts(2026, 11, 24, 0)
    s1 = store.start_session(cara, day + 16 * 3600 + 120, platforms=["kick"], title="Thanks Gibing Repo?")
    store.update_session(s1, ended_at=day + 24 * 3600 + 360)            # 4:02 PM to 12:06 AM
    s2 = store.start_session(nii, day + 20 * 3600, platforms=["youtube"], title="Variety Gaming with the Tuesday Crew")
    store.update_session(s2, ended_at=day + 26 * 3600)                  # joins four hours later
    later = NOW + 7 * 86400                                             # a week on: this is "last week" now
    poster = CalendarPoster(store, FakeDiscord(), ImageCache(tmp_path), None, clock=lambda: later)
    # by hand on Discord: Cara's Tuesday stream last week, with NiiCola and an outside streamer
    parts = collabs.partners_from_text(store, "NiiCola, TofuIchigo twitch.tv/tofuichigo", cara)
    stream = collabs.pick_stream(store, cara, later, TZ, 2, -1)
    assert stream and stream["title"] == "Thanks Gibing Repo?"
    cid = collabs.add(store, cara, stream["at"], parts, stream["title"], now=later)
    link = store.collab_get(cid)["link"]
    members = store.collabs_in_link(link)
    assert [m["name"] for m in members] == ["Cara Malone", "NiiCola"]         # NiiCola's overlapping stream, 4 h later
    assert store.link_get(link)["tags"] == [{"name": "TofuIchigo", "url": "https://twitch.tv/tofuichigo"}]
    w = build_week(store, "friends", week_start(day, TZ), later, TZ)
    by = {t.name: t for t in w.tiles()}
    assert by["Cara Malone"].collab == ["NiiCola", "TofuIchigo"] and by["NiiCola"].collab == ["Cara Malone", "TofuIchigo"]
    lines = embed(w)["fields"][0][1]
    assert "[TofuIchigo](<https://twitch.tv/tofuichigo>)" in lines
    # the tall "day in detail" pictures and the day pictures carry the gold tag on the thumbnail
    from flavrpromo import tall
    img = lambda u: ""
    ctx = {"host": "colette", "week": w, "img": img, "notes": [], "facts": {}, "heading": "H", "range": "R", "seed": 1, "pins": {}}
    for look in ("", "strip"):
        doc = tall.document(tall.renumber([tall.new_chunk("stream", [], ref="d2:0", look=look)]), ctx)
        assert "🤝 COLLAB with NiiCola and TofuIchigo" in doc and "COLLAB · with" not in doc    # names in the text, in full
    # the web page: last week's card, take NiiCola out, delete, link again with the tick boxes
    app = web.Application()
    collab_page.add_routes(app, poster)
    async with TestClient(TestServer(app)) as c:
        html = await (await c.get("/settings/collabs?week=-1")).text()
        assert "Last week" in html and "Thanks Gibing Repo?" in html and "TofuIchigo https://twitch.tv/tofuichigo" in html
        nrow = next(m for m in members if m["name"] == "NiiCola")
        await c.post("/settings/collabs", data={"action": "takeout", "id": str(nrow["id"]), "week": "-1"}, allow_redirects=False)
        assert [m["name"] for m in store.collabs_in_link(link)] == ["Cara Malone"]
        assert collabs.names(store.collab_get(cid)["partners"]) == ["TofuIchigo"]
        await c.post("/settings/collabs", data={"action": "delete", "link": str(link), "week": "-1"}, allow_redirects=False)
        assert store.link_get(link) is None and store.collab_get(cid) is None
        data = [("action", "link"), ("week", "-1"), ("stream", f"{cara}:{int(day + 16 * 3600 + 120)}"),
                ("stream", f"{nii}:{int(day + 20 * 3600)}"), ("tags", "Brolime")]
        r = await c.post("/settings/collabs", data=data, allow_redirects=False)
        assert "Linked" in r.headers["Location"]
        (new,) = {m["link"] for m in store.collabs_between(day, day + 86400)}
        assert store.link_get(new)["tags"] == [{"name": "Brolime", "url": ""}]
        r = await c.post("/settings/collabs", data={"action": "tags", "link": str(new), "tags": "", "week": "-1"},
                         allow_redirects=False)
        assert store.link_get(new)["tags"] == []
        # one stream and no tag is not a collab
        r = await c.post("/settings/collabs", data={"action": "link", "stream": f"{lulu}:1", "week": "-1"}, allow_redirects=False)
        assert "two%20or%20more" in r.headers["Location"]


def test_confirming_a_title_links_the_partners_overlapping_stream():
    store, lulu, pip, cara = world()
    s1 = store.start_session(pip, ts(2026, 11, 23, 9), platforms=["youtube"], title="Duo w/ @luluteala")
    store.update_session(s1, ended_at=ts(2026, 11, 23, 13))
    s2 = store.start_session(lulu, ts(2026, 11, 23, 11, 30), platforms=["youtube"], title="Cozy")    # 2.5 h later
    store.update_session(s2, ended_at=ts(2026, 11, 23, 14))
    (row,) = collabs.scan(store, ts(2026, 11, 23, 15))
    collabs.decide(store, row["id"], True, ts(2026, 11, 23, 15))
    link = store.collab_get(row["id"])["link"]
    assert link and [m["name"] for m in store.collabs_in_link(link)] == ["Pippa", "Lulu"]


def test_parse_tags():
    assert collabs.parse_tags("TofuIchigo twitch.tv/tofuichigo, Some Group\n@neko https://x.com/neko\nhttps://kick.com/abc") == [
        {"name": "TofuIchigo", "url": "https://twitch.tv/tofuichigo"}, {"name": "Some Group", "url": ""},
        {"name": "neko", "url": "https://x.com/neko"}, {"name": "abc", "url": "https://kick.com/abc"}]


def test_collab_names_are_never_cut_short():
    """Owner 2026-12-01: "looks like it cuts off names in a similar way the host comments were" (Cara's tag
    read "COLLAB · with NiiCola,…"). The thumbnail tag wraps instead of clamping; text chunks name everyone."""
    from types import SimpleNamespace
    from flavrpromo import tall
    from flavrpromo.render import collab_pill
    t = SimpleNamespace(collab=["NiiCola", "T1GlistenerElf", "BlastBoxAIMusic"])
    pill = collab_pill(t, 15)
    assert "line-clamp" not in pill and "with NiiCola, T1GlistenerElf and BlastBoxAIMusic" in pill
    assert ">🤝 COLLAB</span>" in collab_pill(t, 15, names=False)
    line, h = tall.collab_line(t, 20, 300)
    assert "with NiiCola, T1GlistenerElf and BlastBoxAIMusic" in line and "ellipsis" not in line and h > 2 * 20


def test_tag_box_holds_the_titles_names_too():
    """Owner 2026-12-01: Ashe's collab read "with TofuIchigo and @k1llert0fu_" while the box held only TofuIchigo
    and her channel link, so the link looked like a third person. The @handle came from the title; the box now
    shows it as its own line, and saving the box (here without it) makes the box the whole list."""
    store, lulu, pip, cara = world()
    at = ts(2026, 11, 23, 14)
    s = store.start_session(pip, at, platforms=["youtube"], title="It Takes Two w/ @k1llert0fu_")
    store.update_session(s, ended_at=at + 7200)
    (row,) = collabs.scan(store, at + 7300)
    collabs.decide(store, row["id"], True, at + 7300)
    link = collabs.link_streams(store, [(pip, at, "")], collabs.parse_tags("TofuIchigo https://www.youtube.com/@TofuIchigo"))
    rows = store.collabs_in_link(link)
    assert collabs.names(store.collab_get(row["id"])["partners"]) == ["TofuIchigo", "@k1llert0fu_"]
    box = collabs.box_tags(store, rows, store.link_get(link)["tags"])
    assert collabs.tags_text(box) == "TofuIchigo https://www.youtube.com/@TofuIchigo\nk1llert0fu_"
    collabs.set_tags(store, link, collabs.parse_tags("TofuIchigo https://www.youtube.com/@TofuIchigo"), whole_box=True)
    assert collabs.names(store.collab_get(row["id"])["partners"]) == ["TofuIchigo"]
