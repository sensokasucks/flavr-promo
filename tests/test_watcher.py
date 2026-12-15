"""Go-live watcher (flavrpromo/watcher.py): per-person merge, multistream, restarts, ends; parsers."""

import json

from flavrpromo.bot import parse_import
from flavrpromo.platforms.youtube import parse_feed
from flavrpromo.store import Store
from flavrpromo.watcher import END_GRACE, RESTART_GRACE, Watcher, main_platform


class FakeChecker:
    ready = True

    def __init__(self, platform):
        self.platform = platform
        self.now = {}

    async def resolve(self, handles):
        return {h: {"platform_id": h.lower().lstrip("@"), "display": h, "avatar": ""} for h in handles}

    async def live(self, accounts):
        return {k: v for k, v in self.now.items() if k in {a["platform_id"] for a in accounts}}


def setup():
    store = Store(":memory:")
    lulu = store.add_person("Lulu", "flavr")
    store.add_account(lulu, "youtube", "@luluteala")
    store.add_account(lulu, "twitch", "luluteala")
    sen = store.add_person("Sensoka", "flavr", is_owner=True)
    store.add_account(sen, "twitch", "sensoka")
    checkers = {"youtube": FakeChecker("youtube"), "twitch": FakeChecker("twitch")}
    clock = {"t": 10_000.0}
    w = Watcher(store, checkers, {}, clock=lambda: clock["t"])
    log = []

    async def on_start(person, session, live_on):
        log.append(("start", person["name"], tuple(sorted(live_on))))
        return "1", "99"

    async def on_change(person, session, live_on):
        log.append(("change", person["name"], tuple(sorted(live_on)), session.get("restarts")))

    async def on_end(person, session):
        log.append(("end", person["name"], session["ended_at"]))

    w.on_start, w.on_change, w.on_end = on_start, on_change, on_end
    return store, checkers, clock, w, log


def live(title="Hi", started=9_900.0, url="u"):
    return {"title": title, "url": url, "thumb": "t", "viewers": 5, "started_at": started}


async def test_multistream_is_one_session_and_main_platform_is_youtube():
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"luluteala": live()}
    await w.check("twitch")
    ch["youtube"].now = {"luluteala": live(url="yt")}
    await w.check("youtube")
    assert log == [("start", "Lulu", ("twitch",)), ("change", "Lulu", ("twitch", "youtube"), 0)]
    rows = store.live_now()
    assert len(rows) == 1 and rows[0]["url"] == "yt"            # YouTube leads by default
    assert json.loads(rows[0]["platforms"]) == ["youtube", "twitch"]
    assert rows[0]["post_message"] == "99"
    assert rows[0]["started_at"] == 9_900.0                     # the platform's own start time


async def test_restart_inside_grace_and_end_after():
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += 120
    await w.check("twitch")
    assert [e[0] for e in log] == ["start"]                     # not over yet (inside END_GRACE)
    clock["t"] += 120
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")                                     # back before the end: a restart
    assert log[-1][0] == "change" and log[-1][3] == 1
    ch["twitch"].now = {}
    clock["t"] += 120
    await w.check("twitch")
    clock["t"] += RESTART_GRACE
    await w.check("twitch")
    assert log[-1] == ("end", "Sensoka", 10_240.0)              # ended at the last sighting
    clock["t"] += 60
    ch["twitch"].now = {"sensoka": live(started=clock["t"])}   # a new stream has its own, later start time
    await w.check("twitch")                                     # later: a new stream
    assert log[-1][0] == "start"
    assert len(store.live_now()) == 1


async def test_a_failed_platform_keeps_its_last_answer():
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")

    async def broken(accounts):
        raise RuntimeError("HTTP 500")

    ch["twitch"].live = broken
    clock["t"] += RESTART_GRACE * 2
    await w.check("twitch")
    assert w.errors["twitch"] == "HTTP 500"
    assert [e[0] for e in log] == ["start"]


def test_main_platform_pick():
    assert main_platform({"main_platform": "twitch"}, {"youtube": {}, "twitch": {}}) == "twitch"
    assert main_platform({"main_platform": "kick"}, {"youtube": {}, "twitch": {}}) == "youtube"
    assert main_platform({}, {"kick": {}, "twitch": {}}) == "twitch"


def test_parse_import():
    rows = parse_import("# name, platform, handle, group\nLulu, youtube, @luluteala, flavr\n"
                        "Pippa\tyoutube\t@pipkinpippa\tfriends\nbad line\nX, myspace, y")
    assert rows == [("Lulu", "youtube", "@luluteala", "flavr"), ("Pippa", "youtube", "@pipkinpippa", "friends")]


def test_youtube_feed_parse():
    xml = ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom" '
           'xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/">'
           '<entry><yt:videoId>abc12345678</yt:videoId><title>Stream!</title>'
           '<published>2026-11-17T19:00:00+00:00</published>'
           '<media:group><media:thumbnail url="https://i.ytimg.com/vi/abc12345678/hqdefault.jpg"/></media:group>'
           '</entry></feed>')
    rows = parse_feed(xml)
    assert rows[0]["video_id"] == "abc12345678" and rows[0]["title"] == "Stream!"
    assert rows[0]["published"] > 1.7e9
    assert parse_feed("not xml") == []


async def test_bot_restart_mid_stream_doesnt_count_twice():
    """A redeploy longer than RESTART_GRACE: Twitch answers first, YouTube later (the Amanda case)."""
    store, ch, clock, w, log = setup()
    ch["youtube"].now = {"luluteala": live(started=9_900.0, url="yt")}
    await w.check("youtube")
    # the bot is down for 20 minutes, then a NEW watcher (memory lost) checks Twitch first
    w2 = Watcher(store, ch, {}, clock=lambda: clock["t"])
    w2.on_start, w2.on_change, w2.on_end = w.on_start, w.on_change, w.on_end
    clock["t"] += 20 * 60
    await w2.check("twitch")
    assert [e[0] for e in log] == ["start"]                     # not ended: YouTube not asked yet
    await w2.check("youtube")
    assert [e[0] for e in log] == ["start", "change"]           # same session, still one
    assert len(store.live_now()) == 1


async def test_reopen_and_merge_overlapping_sessions():
    store, ch, clock, w, log = setup()
    lulu = store.person("Lulu")["id"]
    # an older version ended the stream at 10,600, then made a new one starting at 9,900 (real start)
    a = store.start_session(lulu, 9_900.0, platforms=["youtube"])
    store.update_session(a, ended_at=10_600.0, restarts=1)
    store.start_session(lulu, 9_900.0, platforms=["youtube"], post_message="new")
    assert store.merge_overlaps() == 1
    rows = store.live_now()
    assert len(rows) == 1 and rows[0]["post_message"] == "new" and rows[0]["restarts"] == 1
    assert store.merge_overlaps() == 0
    # and the watcher reopens an ended session instead of starting a second one
    store.update_session(rows[0]["id"], ended_at=10_600.0)
    ch["youtube"].now = {"luluteala": live(started=9_900.0, url="yt")}
    await w.check("youtube")
    assert len(store.live_now()) == 1 and log[-1][0] == "change"


async def test_end_comes_after_end_grace_not_restart_grace():
    """Sen 2026-12-15: ends took a long while to show. Offline END_GRACE (5 min) = ended."""
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += END_GRACE - 60
    await w.check("twitch")
    assert [e[0] for e in log] == ["start"]
    clock["t"] += 60
    await w.check("twitch")
    assert log[-1] == ("end", "Sensoka", 10_000.0)
    # END_GRACE_MIN can make it longer (flavrpromo/__main__.py sets end_grace)
    store2, ch2, clock2, w2, log2 = setup()
    w2.end_grace = 10 * 60.0
    ch2["twitch"].now = {"sensoka": live()}
    await w2.check("twitch")
    ch2["twitch"].now = {}
    clock2["t"] += END_GRACE
    await w2.check("twitch")
    assert [e[0] for e in log2] == ["start"]


async def test_comeback_after_a_quick_end_reopens_with_a_restart():
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += END_GRACE
    await w.check("twitch")
    assert log[-1][0] == "end"
    clock["t"] += 4 * 60                                        # OBS back 9 min after the last sighting
    ch["twitch"].now = {"sensoka": live(started=clock["t"] - 30)}
    await w.check("twitch")
    assert log[-1][0] == "change" and log[-1][3] == 1           # same card, one restart
    rows = store.live_now()
    assert len(rows) == 1 and rows[0]["started_at"] == 9_900.0 and rows[0]["ended_at"] is None


async def test_twitch_only_stream_does_not_wait_for_youtube():
    """Lulu has YouTube and Twitch but streamed only on Twitch: the end doesn't wait for the next
    YouTube check (YouTube is asked every 10 min), once YouTube has answered since the start."""
    store, ch, clock, w, log = setup()
    await w.check("youtube")                                    # YouTube answered (not live there)
    ch["twitch"].now = {"luluteala": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += END_GRACE
    await w.check("twitch")
    assert log[-1] == ("end", "Lulu", 10_000.0)


async def test_a_platform_not_asked_since_start_is_still_waited_for():
    """After a restart the session may show only Twitch (it answered first); YouTube, never asked yet
    by this watcher, must answer before the stream can end."""
    store, ch, clock, w, log = setup()
    ch["twitch"].now = {"luluteala": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += END_GRACE * 2
    await w.check("twitch")
    assert [e[0] for e in log] == ["start"]
    await w.check("youtube")
    assert log[-1][0] == "end"


async def test_a_talent_can_wait_longer_than_the_default():
    """Their own pick from the website (kv END_WAIT_KEY, minutes) wins over end_grace."""
    from flavrpromo.watcher import END_WAIT_KEY
    store, ch, clock, w, log = setup()
    sen = store.person("Sensoka")["id"]
    store.put(END_WAIT_KEY, {str(sen): 12})
    ch["twitch"].now = {"sensoka": live()}
    await w.check("twitch")
    ch["twitch"].now = {}
    clock["t"] += 11 * 60
    await w.check("twitch")
    assert [e[0] for e in log] == ["start"]
    clock["t"] += 60
    await w.check("twitch")
    assert log[-1] == ("end", "Sensoka", 10_000.0)
    store.put(END_WAIT_KEY, {str(sen): 99})                 # out of range: the default again
    assert w.grace_for({"id": sen}, store.get(END_WAIT_KEY)) == w.end_grace
