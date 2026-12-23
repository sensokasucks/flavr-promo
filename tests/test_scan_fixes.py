"""The fixes from the helper scan of 2026-12-17 (Claude Doc "Fix plan and scan of the bots, Stream Core and the
rest", FlaVR Promo rows): the door check of port 3871 (flavrpromo/guard.py), the shared-talent rule for website
edits (sitelink.SHARED_TALENT_OPS), YouTube not ending a live stream on a failed feed, the loop guards, website
edits never saved twice, and one backfill at a time. No network, no Discord."""

import asyncio
import base64

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from flavrpromo import guard, link
from flavrpromo.platforms import handle_ok
from flavrpromo.platforms.youtube import YouTube
from flavrpromo.server import Server
from flavrpromo.sitelink import EditApplier, Refused, SiteLink
from flavrpromo.store import Store
from flavrpromo.watcher import Watcher

from test_backfill import A, NOW, FakeHttp, Past, vod
from test_backfill import world as backfill_world
from test_sitelink import MANAGER, OWNER, TALENT, FakeSite, _settings, manages_other_only, world


# ── port 3871: Host, Origin, password ────────────────────────────────
def test_host_check_takes_home_addresses_only():
    for ok in ("127.0.0.1:3871", "192.168.1.20:3871", "[::1]:3871", "localhost:3871", "sens-pc:3871",
               "sens-pc.local", "box.lan:3871", "nas.home.arpa", "pc.tail1.ts.net"):
        assert guard.host_ok(ok, ["pc.tail1.ts.net"]), ok
    for bad in ("evil.example:3871", "127.0.0.1.evil.example", "", "attacker.com"):
        assert not guard.host_ok(bad, ["pc.tail1.ts.net"]), bad
    assert guard.hosts_from("http://Promo.Example.org:3871/", " a.example , ,b ") == ["a.example", "b", "promo.example.org"]


async def _client(password=""):
    server = Server(Store(":memory:"))
    server.settings_password = password

    def routes(app):
        async def ok(request):
            return web.Response(text="ok")
        app.router.add_get("/settings", ok)
        app.router.add_post("/settings/kobold", ok)
        app.router.add_get("/calendar", ok)
    server.extra_routes.append(routes)
    return TestClient(TestServer(server.app()))


async def test_requests_from_other_sites_and_rebound_names_are_refused():
    async with await _client() as c:
        assert (await c.get("/calendar")).status == 200
        assert (await c.get("/live.json")).status == 200
        # DNS rebinding: the browser sends the attacker's name as Host
        assert (await c.get("/settings", headers={"Host": "evil.example"})).status == 403
        # a form on another site
        r = await c.post("/settings/kobold", data={"url": "x"}, headers={"Origin": "https://evil.example"})
        assert r.status == 403
        r = await c.post("/settings/kobold", data={"url": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
        assert r.status == 403
        # our own page, and a tool without browser headers
        own = f"http://{c.server.host}:{c.server.port}"
        assert (await c.post("/settings/kobold", data={"url": "x"}, headers={"Origin": own})).status == 200
        assert (await c.post("/settings/kobold", data={"url": "x"})).status == 200
        # a picture tag on another site can't open a settings page; a link someone clicks can
        hidden = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
        assert (await c.get("/settings", headers=hidden)).status == 403
        click = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        assert (await c.get("/settings", headers=click)).status == 200


async def test_settings_password_guards_only_the_settings_pages():
    async with await _client("moon pie") as c:
        assert (await c.get("/calendar")).status == 200
        r = await c.get("/settings")
        assert r.status == 401 and "Basic" in r.headers["WWW-Authenticate"]
        bad = "Basic " + base64.b64encode(b"sen:nope").decode()
        good = "Basic " + base64.b64encode(b"anyone:moon pie").decode()
        assert (await c.get("/settings", headers={"Authorization": bad})).status == 401
        assert (await c.get("/settings", headers={"Authorization": good})).status == 200
        assert (await c.post("/settings/kobold", data={}, headers={"Authorization": good})).status == 200


# ── shared talents: a manager of another server can't take one over ──
async def test_a_manager_cannot_take_over_a_shared_talent():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731
    # Mochi is followed by HOME and OTHER; MANAGER manages OTHER only
    for op, data in (("talent_link", {"discord_id": str(MANAGER)}),
                     ("talent_email_link", {"person": "m0123456789abcdef"}),
                     ("talent_update", {"name": "Mine now"}),
                     ("promo_add", {"promo": {"kind": "merch", "title": "x", "url": "https://x.example"}})):
        try:
            await a.apply(edit(op, MANAGER, talent=str(mochi), **data))
            raise AssertionError(f"{op} went through")
        except Refused as r:
            assert "another server" in str(r), op
    assert s.person("Mochi")["discord_user"] == str(TALENT)
    # the talent and the owner still may; a manager may hide; and a talent only OTHER follows is theirs
    await a.apply(edit("talent_update", TALENT, talent=str(mochi), tagline="still me"))
    await a.apply(edit("talent_link", OWNER, talent=str(mochi), discord_id=str(TALENT)))
    await a.apply(edit("talent_update", MANAGER, talent=str(mochi), tagline="before", hides=3))
    await a.apply(edit("talent_link", MANAGER, talent=str(kuro), discord_id="200000000000000009"))


# ── YouTube: a failed feed keeps a live stream live ──────────────────
async def test_a_failed_feed_does_not_end_a_live_youtube_stream():
    cid = "UC" + "c" * 22
    live = {"items": [{"id": "v", "snippet": {"title": "Late night", "liveBroadcastContent": "live"},
                       "liveStreamingDetails": {"actualStartTime": "2026-11-22T02:00:00Z"}}]}
    http = FakeHttp([("/videos", live), ("/playlistItems", {"items": []})])
    y = YouTube(http, "key")
    feeds = [[{"video_id": "v", "published": NOW, "title": "Late night", "thumb": ""}]]

    async def feed(channel_id):
        if not feeds:
            raise RuntimeError("HTTP 500")
        return feeds.pop()

    y.feed = feed
    assert (await y.live([{"platform_id": cid}]))[cid]["video_id"] == "v"
    posted = y.posted[cid]
    # the feed fails now: the stream is still asked about, still live, and the activity answer is kept
    assert (await y.live([{"platform_id": cid}]))[cid]["video_id"] == "v"
    assert y.posted[cid] == posted
    # YouTube says it ended: no longer asked about
    http.answers[0] = ("/videos", {"items": [{"id": "v", "snippet": {"liveBroadcastContent": "none"},
                                              "liveStreamingDetails": {}}]})
    assert await y.live([{"platform_id": cid}]) == {} and y._live_ids == {}


async def test_slow_feed_skips_one_channel_not_the_round():
    a, b = "UC" + "d" * 22, "UC" + "e" * 22
    live = {"items": [{"id": "w", "snippet": {"title": "On air", "liveBroadcastContent": "live"},
                       "liveStreamingDetails": {}}]}
    y = YouTube(FakeHttp([("/videos", live), ("/playlistItems", {"items": []})]), "key")

    async def feed(channel_id):
        if channel_id == a:
            raise asyncio.TimeoutError()
        return [{"video_id": "w", "published": NOW, "title": "On air", "thumb": ""}]

    y.feed = feed
    assert list(await y.live([{"platform_id": a}, {"platform_id": b}])) == [b]


def test_channel_names_are_checked():
    assert handle_ok("twitch", "mochi_moon") and handle_ok("youtube", "@Mochi.Moon") and handle_ok("kick", "a-b")
    assert not handle_ok("twitch", "mochi moon") and not handle_ok("youtube", "https://youtube.com/@x")


# ── loop guards ───────────────────────────────────────────────────────
async def test_the_outbox_reader_survives_a_busy_database():
    store = Store(":memory:")
    d = link.Dispatcher(store, None, None, None, None)
    calls = []

    async def once():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        raise asyncio.CancelledError()

    d.once = once
    link.POLL, old = 0.0, link.POLL
    try:
        try:
            await d.run()
        except asyncio.CancelledError:
            pass
    finally:
        link.POLL = old
    assert len(calls) == 2                       # the error didn't end the loop


async def test_a_task_that_dies_tells_the_owner():
    told = []

    async def tell(text):
        told.append(text)

    async def broken():
        raise RuntimeError("boom")

    task = asyncio.create_task(broken(), name="calendar")
    link.watch_tasks([task], tell)
    await asyncio.sleep(0.01)
    assert told and "calendar" in told[0]


# ── website edits never saved twice ──────────────────────────────────
async def test_an_edit_that_comes_again_is_not_saved_twice():
    s, mochi, kuro = world()
    promo = {"kind": "merch", "title": "Moon mug", "url": "https://shop.example/mug"}
    edits = [{"id": 51, "op": "promo_add", "by": str(TALENT), "data": {"talent": str(mochi), "promo": promo}},
             {"id": 52, "op": "talent_update", "by": "200000000000000004", "data": {"talent": str(mochi), "tagline": "x"}}]

    class LostAck(FakeSite):
        def request(self, method, url, data=None, headers=None):
            if url.endswith("/api/sync/edits/ack") and not self.acks and not getattr(self, "failed", False):
                self.failed = True
                raise OSError("connection reset")      # the first ack never arrives
            return super().request(method, url, data, headers)

    site = LostAck("k" * 40, edits)
    sl = SiteLink(_settings(), s, EditApplier(s, OWNER, manages_other_only), http=site)
    try:
        await sl.tick()
    except Exception:
        pass
    before = len(s.merch(mochi))
    await sl.tick()                                  # the website sends both again
    assert len(s.merch(mochi)) == before            # the mug once
    assert site.acks[-1]["done"] == [51] and site.acks[-1]["refused"][0]["id"] == 52


# ── one backfill at a time ────────────────────────────────────────────
async def test_two_backfills_of_one_week_save_a_stream_once():
    store, ch, w = backfill_world([vod(20, 3, "yt1")], [])
    slow = ch["youtube"].past_streams

    async def past_streams(pid, since, until):
        await asyncio.sleep(0.01)                    # both fills reach this point before either saves
        return await slow(pid, since, until)

    ch["youtube"].past_streams = past_streams
    got = await asyncio.gather(w.backfill(A, A + 7 * 86400, everyone=True), w.backfill(A, A + 7 * 86400, everyone=True))
    assert sorted(got) == [0, 1]
    assert len(store.sessions_between(A, A + 7 * 86400)) == 1


assert Past and Watcher                             # imported for readers: the stand-ins these tests reuse
