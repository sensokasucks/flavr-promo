"""The website link (flavrpromo/sitelink.py): what the website is sent, how its changes are checked again
before they are saved, and one whole round against a stand-in website. No network, no Discord."""

import json
import time

from flavrpromo import groups, merch
from flavrpromo.sitelink import (INVITE_LOOKUPS_PER_ROUND, AutoPictures, EditApplier, Refused, SiteLink, auto_in_use, build_snapshot,
                                 pictures_in_use, signature, site_key)
from flavrpromo.store import Store

HOME, OTHER = 100000000000000001, 100000000000000002
OWNER, MANAGER, TALENT, STRANGER = 200000000000000001, 200000000000000002, 200000000000000003, 200000000000000004


def world():
    s = Store(":memory:", home_server=HOME)
    groups.init(s)
    s.server_add(HOME, "FlaVR Official", "1")
    s.server_add(OTHER, "Art Pals HQ", "9")
    mochi = s.add_person("Mochi", "flavr")
    s.set_talent(mochi, discord_user=str(TALENT))
    with s.as_server(OTHER):
        s.add_person("Mochi")                    # Art Pals follows Mochi too, in its "main" group
        kuro = s.add_person("Kuro")
    s.merch_add(mochi, kind="merch", name="Moon hoodie", link="https://shop.example/h", ends="2026-12-07")
    s.merch_add(mochi, kind="sponsor", name="GoFast", link="http://gofast.example", label="Sponsored",
                days="2026-12-01,2026-12-04", hosts_ok=1)
    return s, mochi, kuro


async def manages_other_only(server_id, user_id):
    """Stand-in for PromoBot.may_manage: MANAGER has Manage Server in OTHER only."""
    return user_id == MANAGER and server_id == OTHER


def test_signature_matches_the_website():
    # the same message and key as vtuberhq-site tests: hex HMAC-SHA256 of "time\nMETHOD\npath\n" + body
    sig = signature("k" * 40, "1700000000", "post", "/api/sync/snapshot", b'{"a":1}')
    assert len(sig) == 64 and sig == signature("k" * 40, "1700000000", "POST", "/api/sync/snapshot", b'{"a":1}')
    assert sig != signature("k" * 40, "1700000001", "POST", "/api/sync/snapshot", b'{"a":1}')


def test_group_keys_are_one_list_for_the_whole_site():
    assert site_key("flavr", HOME, HOME) == "flavr"
    assert site_key("main", OTHER, HOME) == "main-0002"
    assert len(site_key("x" * 31, OTHER, HOME)) == 31


def test_snapshot_has_every_server_group_and_talent():
    s, mochi, kuro = world()
    with s.as_server(OTHER):
        s.set_hidden(kuro, True)                 # hidden in Art Pals: no group there
    snap = build_snapshot(s)
    assert [x["name"] for x in snap["servers"]] == ["FlaVR Official", "Art Pals HQ"]
    keys = {g["key"]: g for g in snap["groups"]}
    assert keys["flavr"]["home_server"] == str(HOME) and keys["main-0002"]["title"] == "Art Pals HQ"
    t = {t["name"]: t for t in snap["talents"]}
    assert t["Mochi"]["groups"] == ["flavr", "main-0002"] and t["Mochi"]["discord_id"] == str(TALENT)
    assert t["Kuro"]["groups"] == []
    hoodie, gofast = t["Mochi"]["promos"]
    assert hoodie["title"] == "Moon hoodie" and hoodie["id"] == "1" and hoodie["label"] == "" and hoodie["ends"] == "2026-12-07"
    assert gofast["days"] == ["2026-12-01", "2026-12-04"] and gofast["label"] == "Sponsored" and gofast["hosts_ok"] is True
    assert set(hoodie) == {"id", "kind", "title", "url", "line", "code", "picture", "starts", "ends", "days", "label",
                           "hosts_ok", "hidden"} and snap["edits_through"] == 0
    json.dumps(snap)                              # plain JSON


async def test_who_may_change_what():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731
    # the talent themselves: their own page, not hiding
    await a.apply(edit("talent_update", TALENT, talent=str(mochi), tagline="Moon bunny", bio="Hi!\n\n\n\nThere"))
    p = s.person("Mochi")
    assert p["tagline"] == "Moon bunny" and p["bio"] == "Hi!\n\nThere"
    for bad in (edit("promo_hide", TALENT, talent=str(mochi), promo="1", hidden=True),
                edit("talent_update", TALENT, talent=str(kuro), tagline="x"),
                edit("talent_update", STRANGER, talent=str(mochi), tagline="x"),
                edit("group_update", MANAGER, group="flavr", title="Mine now")):
        try:
            await a.apply(bad)
            raise AssertionError(bad)
        except Refused:
            pass
    # a manager of a server that follows Mochi may hide; the owner may do anything
    await a.apply(edit("promo_hide", MANAGER, talent=str(mochi), promo="1", hidden=True))
    assert s.merch_row(1)["hidden"] == 1
    await a.apply(edit("group_update", MANAGER, group="main-0002", title="Art Pals", blurb="We draw.", colour="#ABCDEF"))
    with s.as_server(OTHER):
        g = groups.all_groups()["main"]
        assert (g["name"], g["blurb"], g["colour"]) == ("Art Pals", "We draw.", "#abcdef")
    await a.apply(edit("group_update", OWNER, group="flavr", blurb="The crew"))
    assert groups.all_groups()["flavr"]["blurb"] == "The crew"


async def test_promos_and_names_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    add = {"id": 5, "op": "promo_add", "by": str(TALENT), "data": {"talent": str(mochi), "promo": {
        "id": "s-0123456789", "kind": "sponsor", "title": "GoFast VPN", "url": "https://gofast.example",
        "line": "Use code\nMOCHI", "days": ["2026-12-05"], "ends": "", "hidden": False}}}
    await a.apply(add)
    row = s.merch(mochi)[-1]
    assert (row["name"], row["kind"], row["label"], row["added_by"]) == ("GoFast VPN", "sponsor", "Ad", f"website:{TALENT}")
    assert row["line"] == "Use code MOCHI" and row["days"] == "2026-12-05" and row["hosts_ok"] == 0
    # changed on the website before the next push: found by its website id; hidden stays as it was
    upd = json.loads(json.dumps(add))
    upd["op"], upd["data"]["promo"]["label"], upd["data"]["promo"]["hosts_ok"] = "promo_update", "Paid partnership", True
    upd["data"]["promo"]["hidden"] = True
    await a.apply(upd)
    row = s.merch(mochi)[-1]
    assert (row["label"], row["hosts_ok"], row["hidden"]) == ("Paid partnership", 1, 0)
    bad_dates = json.loads(json.dumps(upd))
    bad_dates["data"]["promo"].update(starts="2026-12-09", ends="2026-12-01")
    try:
        await a.apply(bad_dates)
        raise AssertionError
    except Refused as why:
        assert "before" in str(why)
    # removed on the website before the next push: found by its website id
    await a.apply({"id": 6, "op": "promo_remove", "by": str(TALENT),
                   "data": {"talent": str(mochi), "promo": "s-0123456789"}})
    assert all(r["name"] != "GoFast VPN" for r in s.merch(mochi))
    bad_link = json.loads(json.dumps(add))
    bad_link["data"]["promo"]["url"] = "javascript:alert(1)"
    try:
        await a.apply(bad_link)
        raise AssertionError
    except Refused as why:
        assert "https" in str(why)
    try:
        await a.apply({"id": 7, "op": "talent_update", "by": str(OWNER), "data": {"talent": str(mochi), "name": "kuro"}})
        raise AssertionError
    except Refused as why:
        assert "taken" in str(why)
    await a.apply({"id": 8, "op": "talent_update", "by": str(OWNER), "data": {"talent": str(mochi), "name": "Mochi M"}})
    assert s.person("Mochi M") is not None


def test_hidden_merch_shows_nowhere():
    s, mochi, kuro = world()
    s.merch_add(mochi, kind="merch", name="Drop", starts="2026-12-05", link="https://x.example")
    rows = s.merch(mochi)
    assert [r["name"] for r in merch.drops_on(rows, "2026-12-05")] == ["Drop"]
    s.merch_set_hidden(rows[-1]["id"], True)
    assert merch.drops_on(s.merch(mochi), "2026-12-05") == []
    assert "hidden" in merch.describe(s.merch(mochi)[-1])


class FakeSite:
    """A stand-in website: checks each request's signature like vtuberhq/sync.py and remembers pushes."""

    def __init__(self, key, edits, invites=None):
        self.key, self.edits, self.pushes, self.acks = key, edits, [], []
        self.invites = invites                  # fan Discord card codes the edits answer lists (None = older website)

    def request(self, method, url, data=None, headers=None):
        site = self
        path = url.split("example.test", 1)[1]
        body = data or b""
        assert headers["X-VHQ-Signature"] == signature(site.key, headers["X-VHQ-Time"], method, path, body)
        assert headers["CF-Access-Client-Id"] == "id.access"

        class Resp:
            status = 200

            async def text(self):
                if path == "/api/sync/edits":
                    got = {"edits": site.edits}
                    if site.invites is not None:
                        got["invites"] = site.invites
                    return json.dumps(got)
                if path == "/api/sync/edits/ack":
                    site.acks.append(json.loads(body))
                else:
                    site.pushes.append(json.loads(body))
                return '{"ok": true}'

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False
        return Resp()


async def test_one_round_pulls_checks_acks_and_pushes():
    s, mochi, kuro = world()
    settings = type("S", (), {"site_url": "https://example.test", "site_sync_key": "k" * 40,
                              "site_access_id": "id.access", "site_access_secret": "secret",
                              "site_every": 60, "test_mode": False, "guild_id": HOME})()
    edits = [{"id": 41, "op": "talent_update", "by": str(TALENT), "by_name": "Mochi",
              "data": {"talent": str(mochi), "tagline": "Hello"}},
             {"id": 42, "op": "talent_update", "by": str(STRANGER), "by_name": "?",
              "data": {"talent": str(mochi), "tagline": "Hacked"}}]
    site = FakeSite("k" * 40, edits)
    link = SiteLink(settings, s, EditApplier(s, OWNER, manages_other_only), http=site)
    assert SiteLink.on(settings)
    counts = await link.tick()
    assert counts == {"done": 1, "refused": 1, "pushed": 1}
    assert site.acks[0]["done"] == [41] and site.acks[0]["refused"][0]["id"] == 42
    assert site.pushes[0]["edits_through"] == 42
    assert next(t for t in site.pushes[0]["talents"] if t["name"] == "Mochi")["tagline"] == "Hello"
    site.edits = []
    assert (await link.tick())["pushed"] == 0          # nothing changed: nothing sent
    assert s.get("site_status")["talents"] == 2


# ── fan Discord card (2026-12-16, website feature "fancard") ─────────
def _settings():
    return type("S", (), {"site_url": "https://example.test", "site_sync_key": "k" * 40,
                          "site_access_id": "id.access", "site_access_secret": "secret",
                          "site_every": 60, "test_mode": False, "guild_id": HOME})()


async def test_invites_the_website_lists_are_looked_up_and_pushed():
    """The edits answer lists invite codes; each is looked up (at most a few a round) and the push carries
    the server's name, counts and ok; a dead invite (None) is pushed as ok false; bad codes are dropped."""
    s, mochi, kuro = world()
    asked = []

    async def lookup(code):
        asked.append(code)
        if code == "gone":
            return None
        return {"name": "Mochi Club", "members": 120, "online": 30, "icon_url": ""}

    site = FakeSite("k" * 40, [], invites=["mochiclub", "gone", "bad code!", 7])
    link = SiteLink(_settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, invite_lookup=lookup)
    await link.tick()
    assert sorted(asked) == ["gone", "mochiclub"]
    inv = site.pushes[-1]["invites"]
    assert inv["mochiclub"]["name"] == "Mochi Club" and inv["mochiclub"]["members"] == 120 and inv["mochiclub"]["ok"]
    assert inv["gone"]["ok"] is False and "bad code!" not in inv
    asked.clear()
    await link.tick()
    assert asked == []                                       # checked moments ago: not asked again


async def test_invite_lookups_are_rate_limited_and_retry_after_errors():
    s, mochi, kuro = world()
    calls = []

    async def lookup(code):
        calls.append(code)
        raise RuntimeError("rate limited")

    T0 = 1796300000.0
    codes = ["c%02d" % i for i in range(INVITE_LOOKUPS_PER_ROUND + 3)]
    link = SiteLink(_settings(), s, EditApplier(s, OWNER, manages_other_only), http=FakeSite("k" * 40, []),
                    invite_lookup=lookup)
    link._note_invites(codes)
    assert await link._invite_lookups(now=T0) == INVITE_LOOKUPS_PER_ROUND
    assert len(calls) == INVITE_LOOKUPS_PER_ROUND
    assert build_snapshot(s)["invites"] == {}                # failed tries are never pushed as an answer
    assert await link._invite_lookups(now=T0 + 60) == 3   # the rest; the failed ones wait INVITE_RETRY
    link._note_invites([])
    await link._invite_lookups(now=T0 + 5000)
    assert s.get("site_invites") == {}                       # codes the website no longer lists are dropped


async def test_older_website_without_invites_asks_nothing():
    s, mochi, kuro = world()

    async def lookup(code):
        raise AssertionError("must not be asked")

    site = FakeSite("k" * 40, [])
    link = SiteLink(_settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, invite_lookup=lookup)
    await link.tick()
    assert site.pushes[-1]["invites"] == {}


# ── the talent page facts (2026-12-03, the website's public pages) ─────
def test_snapshot_carries_talent_page_facts():
    s, mochi, kuro = world()
    now = 1796300000.0                                      # a Thursday, 2026-12-03 in New York
    s.add_account(mochi, "twitch", "mochitv")
    s.add_account(mochi, "youtube", "@mochiyt")
    s.set_x(mochi, "mochi_x")
    s.signoff_add(mochi, "otsu-mochi", "🌙")
    live = s.start_session(kuro, now - 600, title="Boss rush", url="https://kick.com/kuro", game="Elden Ring")
    done = s.start_session(mochi, now - 86400, title="Farm day", url="https://twitch.tv/mochitv")
    s.update_session(done, ended_at=now - 80000, vod_url="https://twitch.tv/videos/1")
    s.replace_scheduled(mochi, "twitch", [{"key": "a", "at": now + 3600, "title": "Art night"},
                                          {"key": "b", "at": now - 86400 + 300, "title": "Farm day"}], now=now - 2 * 86400)
    s.replace_scheduled(mochi, "youtube", [{"key": "c", "at": now + 3600 + 60, "title": "Art night (YT)"}], now=now - 86400)
    s.add_manual(kuro, 5, 20 * 60, "Friday games")          # Fridays 8 PM
    snap = build_snapshot(s, tz="America/New_York", now=now)
    assert snap["tz"] == "America/New_York"
    t = {t["name"]: t for t in snap["talents"]}
    m, k = t["Mochi"], t["Kuro"]
    assert m["x_handle"] == "mochi_x" and m["x_feed"] is True and m["links"] == []
    assert {c["url"] for c in m["channels"]} == {"https://twitch.tv/mochitv", "https://www.youtube.com/@mochiyt"}
    assert m["signoffs"] == [{"line": "otsu-mochi", "emoji": "🌙"}]
    assert [x["title"] for x in m["streams"]] == ["Art night"]      # twin on YouTube folded, the done one left out
    assert m["past"][0]["url"] == "https://twitch.tv/videos/1" and m["live"] is None
    assert k["live"]["title"] == "Boss rush" and k["live"]["since"] == int(now - 600)
    assert k["streams"][0]["title"] == "Friday games"
    assert json.dumps(snap)                                  # plain JSON all the way down


def test_snapshot_carries_played_games_peak_and_game_facts(tmp_path):
    """Sen 2026-12-10 (talent page panache): a finished stream's games in order with minutes and its peak,
    each game's IGDB page / genres / year / cover (an automatic picture) and its newest VODs."""
    s, mochi, kuro = world()
    now = 1796300000.0
    done = s.start_session(mochi, now - 7200, title="Farm day", url="https://twitch.tv/mochitv")
    s.segment_add(done, mochi, "Just Chatting", now - 7200)
    s.segment_close(done, now - 7200 + 17 * 60)
    s.segment_add(done, mochi, "Stardew Valley", now - 7200 + 17 * 60)
    s.segment_close(done, now - 600)
    s.update_session(done, ended_at=now - 600, vod_url="https://twitch.tv/videos/7", viewers=42)
    s.put("game_info.stardew valley", {"name": "Stardew Valley", "link": "https://www.igdb.com/games/stardew-valley",
                                        "genres": ["Simulator", "RPG", "Indie", "More"], "year": "2016",
                                        "cover": "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg",
                                        "v": 3, "at": now})
    auto = AutoPictures(tmp_path)
    snap = build_snapshot(s, tz="America/New_York", now=now, auto=auto)
    m = next(t for t in snap["talents"] if t["name"] == "Mochi")
    p = m["past"][0]
    assert p["played"] == [{"game": "Just Chatting", "min": 17}, {"game": "Stardew Valley", "min": 93}]
    assert p["peak"] == 42
    g = next(g for g in m["games"] if g["name"] == "Stardew Valley")
    assert g["link"].startswith("https://www.igdb.com/") and g["genres"] == ["Simulator", "RPG", "Indie"]
    assert g["year"] == "2016" and g["vods"] == [{"at": int(now - 7200), "url": "https://twitch.tv/videos/7",
                                                  "title": "Farm day"}]
    assert g["cover"] == "" and list(auto.wanted.values()) == ["https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"]
    auto.save(next(iter(auto.wanted)), b"jpg")                              # fetched like any platform picture
    snap = build_snapshot(s, tz="America/New_York", now=now, auto=auto)
    g = next(g for g in next(t for t in snap["talents"] if t["name"] == "Mochi")["games"] if g["name"] == "Stardew Valley")
    assert g["cover"] and auto_in_use(snap)[g["cover"]] == "cover"
    jc = next(g for g in m["games"] if g["name"] == "Just Chatting")
    assert jc["link"] == "" and jc["cover"] == ""                           # nothing known: plain
    # the stats strip: last 30 days (one 1 h 50 min stream; Just Chatting never counts as the top game)
    assert m["stats"] == {"streams": 1, "minutes": 110, "longest": 110, "top_game": "Stardew Valley"}
    k = next(t for t in snap["talents"] if t["name"] == "Kuro")
    assert k["stats"] is None and k["partners"] == []


def test_snapshot_names_collab_partners():
    s, mochi, kuro = world()
    now = 1796300000.0
    for n in range(2):
        s.collab_add(mochi, now - (n + 1) * 86400, [{"kind": "person", "key": str(kuro), "name": "Kuro"}],
                     state="confirmed")
    s.collab_add(mochi, now - 3 * 86400, [{"kind": "person", "key": str(kuro), "name": "Kuro"}], state="suggested")
    snap = build_snapshot(s, tz="America/New_York", now=now)
    t = {t["name"]: t for t in snap["talents"]}
    assert t["Mochi"]["partners"] == [{"id": str(kuro), "times": 2}]       # only confirmed ones count
    assert t["Kuro"]["partners"] == [{"id": str(mochi), "times": 2}]       # both ways


def test_igdb_cover_is_kept_with_the_game():
    from flavrpromo import gameinfo
    row = gameinfo.shape({"name": "Stardew Valley", "cover": {"image_id": "co1abc"}, "url": "https://www.igdb.com/games/x"})
    assert row["cover"] == "https://images.igdb.com/igdb/image/upload/t_cover_big/co1abc.jpg" and row["v"] == 3
    assert gameinfo.shape({"name": "X", "cover": {"image_id": "../../x"}})["cover"] == ""


async def test_talent_page_fields_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    s.signoff_add(mochi, "old line")
    s.signoff_add(mochi, "keep me", "✨")
    keep_id = [r["id"] for r in s.signoffs(mochi) if r["line"] == "keep me"][0]
    await a.apply({"op": "talent_update", "by": str(TALENT), "data": {
        "talent": str(mochi), "x_handle": "new_x", "x_feed": False,
        "links": [{"label": "Rumble", "url": "https://rumble.com/c/mochi"}, {"label": "", "url": "https://niche.example"}],
        "signoffs": [{"line": "keep me", "emoji": "🌙"}, {"line": "brand new", "emoji": ""}]}})
    p = next(p for p in s.everyone() if p["id"] == mochi)
    assert p["x_handle"] == "new_x" and p["x_feed"] == 0
    assert json.loads(p["links"])[0] == {"label": "Rumble", "url": "https://rumble.com/c/mochi"}
    rows = s.signoffs(mochi)
    assert [(r["line"], r["emoji"]) for r in rows] == [("keep me", "🌙"), ("brand new", "")]
    assert rows[0]["id"] == keep_id                          # an unchanged line keeps its row
    for bad in ({"x_handle": "not a handle!"}, {"links": [{"url": "javascript:alert(1)"}]},
                {"links": [{"url": "http://plain.example"}]}, {"signoffs": [{"line": ""}]},
                {"x_feed": "yes"}, {"links": [{"url": "https://a.example"}] * 13}):
        try:
            await a.apply({"op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), **bad}})
        except Refused:
            continue
        raise AssertionError(f"accepted {bad}")
    assert next(p for p in s.everyone() if p["id"] == mochi)["x_handle"] == "new_x"     # nothing changed
    try:
        await a.apply({"op": "talent_update", "by": str(STRANGER), "data": {"talent": str(mochi), "x_handle": "evil"}})
        raise AssertionError("a stranger changed it")
    except Refused:
        pass


# ── pictures and Discord account links from the website (2026-12-03) ──
NAME_A, NAME_B = "a" * 32 + ".webp", "b" * 32 + ".webp"


async def test_pictures_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    await a.apply({"op": "talent_picture", "by": str(TALENT), "data": {"talent": str(mochi), "kind": "picture", "name": NAME_A}})
    # Mochi is followed by two servers: their pictures are shared, so a manager may not (helper scan 2026-12-17)
    try:
        await a.apply({"op": "talent_picture", "by": str(MANAGER),
                       "data": {"talent": str(mochi), "kind": "schedule", "name": NAME_B, "until": 1765000000}})
        raise AssertionError("a manager changed a shared talent's picture")
    except Refused as r:
        assert "another server" in str(r)
    await a.apply({"op": "talent_picture", "by": str(OWNER),
                   "data": {"talent": str(mochi), "kind": "schedule", "name": NAME_B, "until": 1765000000}})
    t = next(t for t in build_snapshot(s)["talents"] if t["name"] == "Mochi")
    assert (t["picture"], t["schedule_picture"], t["schedule_until"], t["banner"]) == (NAME_A, NAME_B, 1765000000, "")
    for bad in ({"kind": "picture", "name": "../x.webp"}, {"kind": "avatar", "name": NAME_A},
                {"kind": "schedule", "name": NAME_A, "until": "soon"}):
        try:
            await a.apply({"op": "talent_picture", "by": str(TALENT), "data": {"talent": str(mochi), **bad}})
            assert False, bad
        except Refused:
            pass
    try:
        await a.apply({"op": "talent_picture", "by": str(STRANGER), "data": {"talent": str(mochi), "kind": "picture", "name": ""}})
        assert False
    except Refused:
        pass
    await a.apply({"op": "talent_picture", "by": str(TALENT), "data": {"talent": str(mochi), "kind": "schedule", "name": ""}})
    t = next(t for t in build_snapshot(s)["talents"] if t["name"] == "Mochi")
    assert t["schedule_picture"] == "" and t["schedule_until"] == 0


async def test_discord_links_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    new = "200000000000000009"
    # the talent can't link (or unlink) themselves; a manager of one of their servers can
    try:
        await a.apply({"op": "talent_link", "by": str(TALENT), "data": {"talent": str(mochi), "discord_id": ""}})
        assert False
    except Refused:
        pass
    await a.apply({"op": "talent_link", "by": str(MANAGER), "data": {"talent": str(kuro), "discord_id": new, "via": "invite"}})
    assert next(p for p in s.everyone() if p["id"] == kuro)["discord_user"] == new
    # one account, one talent
    try:
        await a.apply({"op": "talent_link", "by": str(OWNER), "data": {"talent": str(kuro), "discord_id": str(TALENT)}})
        assert False
    except Refused as why:
        assert "Mochi" in str(why)
    await a.apply({"op": "talent_link", "by": str(OWNER), "data": {"talent": str(mochi), "discord_id": ""}})
    assert next(p for p in s.everyone() if p["id"] == mochi)["discord_user"] == ""


async def test_email_linked_talent_from_the_website():
    """vtuberhq-site feature "emailtalents" (2026-12-10): a manager links an email sign-in ("m" + 16 hex) to
    a talent; from then on that person's own page edits are accepted, and nothing else from them."""
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    me, other = "m0123456789abcdef", "mfedcba9876543210"
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731

    async def refused(e):
        try:
            await a.apply(e)
        except Refused as why:
            return str(why)
        raise AssertionError(f"{e['op']} by {e['by']} was saved")

    # not linked yet: refused; the talent themselves can't link an email, a manager can
    assert "not allowed" in await refused(edit("talent_update", me, talent=str(kuro), tagline="x"))
    await refused(edit("talent_email_link", TALENT, talent=str(mochi), person=me, via="invite"))
    await a.apply(edit("talent_email_link", MANAGER, talent=str(kuro), person=me, via="invite"))
    assert next(p for p in s.everyone() if p["id"] == kuro)["discord_user"] in ("", None)   # never a Discord id
    await a.apply(edit("talent_update", me, talent=str(kuro), tagline="Night owl"))
    assert s.person_anywhere("Kuro")["tagline"] == "Night owl"
    # only their own talent, only their own page's changes
    await refused(edit("talent_update", me, talent=str(mochi), tagline="x"))
    await refused(edit("promo_hide", me, talent=str(kuro), promo="1", hidden=True))
    await refused(edit("talent_link", me, talent=str(kuro), discord_id=""))
    await refused(edit("community_public", me, talent=str(kuro), on=True))
    await refused(edit("talent_update", other, talent=str(kuro), tagline="x"))
    # one email person, one talent; bad ids refused; unlinking stops their edits
    assert "Kuro" in await refused(edit("talent_email_link", OWNER, talent=str(mochi), person=me))
    await refused(edit("talent_email_link", OWNER, talent=str(mochi), person="someone@example.com"))
    await a.apply(edit("talent_email_link", MANAGER, talent=str(kuro), person="", via="manager"))
    await refused(edit("talent_update", me, talent=str(kuro), tagline="x"))


async def test_picture_copies_download_and_send_back(tmp_path):
    from flavrpromo.sitelink import PictureCopies
    s, mochi, kuro = world()
    s.set_pictures(mochi, picture=NAME_A, banner=NAME_B)
    copies = PictureCopies(tmp_path / "site_pictures")
    copies.save(NAME_B, b"RIFF-banner")
    settings = type("S", (), {"site_url": "https://example.test", "site_sync_key": "k" * 40,
                              "site_access_id": "id.access", "site_access_secret": "secret",
                              "site_every": 60, "test_mode": False, "guild_id": HOME})()

    class PicSite(FakeSite):
        """Has picture A, lost picture B (says so in the push answer)."""
        def request(self, method, url, data=None, headers=None):
            path = url.split("example.test", 1)[1]
            if "/api/sync/picture/" not in path and path != "/api/sync/snapshot":
                return super().request(method, url, data, headers)
            assert headers["X-VHQ-Signature"] == signature(self.key, headers["X-VHQ-Time"], method, path, data or b"")
            site = self

            class Resp:
                status = 200

                async def read(self):
                    return b"RIFF-picture-a"

                async def text(self):
                    if path == "/api/sync/snapshot":
                        site.pushes.append(json.loads(data))
                        return json.dumps({"ok": True, "missing_pictures": [NAME_B]})
                    site.sent_back = (path, data)
                    return '{"ok": true}'

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False
            return Resp()

    site = PicSite("k" * 40, [])
    link = SiteLink(settings, s, EditApplier(s, OWNER, manages_other_only), http=site, copies=copies)
    await link.tick()
    assert copies.path(NAME_A).read_bytes() == b"RIFF-picture-a"
    assert site.sent_back == (f"/api/sync/picture/{NAME_B}?kind=banner", b"RIFF-banner")
    # an unused copy goes only after a year
    s.set_pictures(mochi, picture="")
    assert copies.tidy({NAME_B}) == 0 and copies.tidy({NAME_B}, now=time.time() + 400 * 86400) == 1


# ── the website group page extras (2026-12-03): "Join our Discord" and the mascot ──
async def test_group_page_extras_from_the_website():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731
    pic = "ab" * 16 + ".webp"
    await a.apply(edit("group_update", MANAGER, group="main-0002", discord="https://discord.gg/abc123",
                       mascot_name="Colette", mascot_lines=["Hello!", "Hello!", "  Bye  "], mascot_picture=pic))
    with s.as_server(OTHER):
        g = groups.all_groups()["main"]
        assert (g["discord"], g["mascot_name"], g["mascot_lines"], g["mascot_picture"]) == \
            ("https://discord.gg/abc123", "Colette", ["Hello!", "Bye"], pic)
    # a built-in group starts without them, and a bad value changes nothing at all
    assert groups.all_groups()["flavr"]["discord"] == "" and groups.all_groups()["flavr"]["mascot_lines"] == []
    for bad in (dict(discord="https://evil.example/x"), dict(mascot_lines="one line"),
                dict(mascot_lines=[f"l{n}" for n in range(groups.MAX_MASCOT_LINES + 1)]),
                dict(mascot_picture="../x.webp"), dict(title="New name", discord="nope")):
        try:
            await a.apply(edit("group_update", OWNER, group="flavr", **bad))
            raise AssertionError(bad)
        except Refused:
            pass
    assert groups.all_groups()["flavr"]["name"] == "FlaVR"
    # they go out with the next push, and the mascot picture is one the bot keeps a copy of
    snap = build_snapshot(s)
    main = next(g for g in snap["groups"] if g["key"] == "main-0002")
    assert main["discord"] == "https://discord.gg/abc123" and main["mascot_lines"] == ["Hello!", "Bye"]
    assert next(g for g in snap["groups"] if g["key"] == "flavr")["mascot_picture"] == ""
    assert pictures_in_use(snap)[pic] == "mascot"
    # a hide from the website is an ordinary change from a manager
    await a.apply(edit("talent_update", MANAGER, talent=str(mochi), bio="old bio", hides=7))
    assert s.person("Mochi")["bio"] == "old bio"


# ── a group's colour scheme on the website (2026-12-03, vtuberhq-site vtuberhq/themes.py) ──
async def test_group_scheme_from_the_website_is_kept_and_sent_back():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731
    assert groups.all_groups()["flavr"]["scheme"] == ""                          # the website's own
    await a.apply(edit("group_update", OWNER, group="flavr", scheme="ocean"))
    assert groups.all_groups()["flavr"]["scheme"] == "ocean"
    snap = build_snapshot(s)
    assert next(g for g in snap["groups"] if g["key"] == "flavr")["scheme"] == "ocean"
    # only the shape is checked here (the website keeps the list); a bad one changes nothing
    for bad in ("Ocean;}", "../x", 5, "x" * 30):
        try:
            await a.apply(edit("group_update", OWNER, group="flavr", scheme=bad))
            raise AssertionError(bad)
        except Refused:
            pass
    await a.apply(edit("group_update", OWNER, group="flavr", scheme=""))         # back to the website's own
    assert groups.all_groups()["flavr"]["scheme"] == ""


# ── hiding a group from the website (Sen 2026-12-10: /group website or the website's group page) ──
async def test_group_hidden_from_the_website_is_sent_and_kept():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda op, by, **d: {"id": 1, "op": op, "by": str(by), "data": d}      # noqa: E731
    flags = lambda: {g["key"]: g["site_hidden"] for g in build_snapshot(s)["groups"]}     # noqa: E731
    assert not any(flags().values())                                             # shown by default
    groups.update("friends", site_hidden=True)                                   # what /group website does
    assert flags()["friends"] is True and flags()["flavr"] is False
    await a.apply(edit("group_update", OWNER, group="friends", site_hidden=False))     # the website's box
    assert flags()["friends"] is False
    for bad in ("yes", 1, None):
        try:
            await a.apply(edit("group_update", OWNER, group="friends", site_hidden=bad))
            raise AssertionError(bad)
        except Refused:
            pass
    assert groups.all_groups()["friends"]["site_hidden"] is False


# ── automatic pictures (Sen 2026-12-10): avatars, thumbnails, wrap pictures, the week board ──
async def test_automatic_pictures_fetched_named_and_sent(tmp_path):
    """The snapshot names an automatic picture only once its file is in DATA_DIR/site_auto; the round
    fetches the wanted platform pictures, and the next one sends what the website lacks with its kind.
    The week board comes with its clickable spots; a wrap picture lands on its finished stream."""
    from flavrpromo.sitelink import AutoPictures, auto_in_use, avatar_url, recap_key
    s, mochi, kuro = world()
    now = time.time()
    s.add_account(mochi, "youtube", "@mochiyt")
    acc = next(a for a in s.person("Mochi")["accounts"] if a["platform"] == "youtube")
    s.set_account_info(acc["id"], avatar="https://yt3.ggpht.com/abc=s88-c-k-c0x00ffffff-no-rj")
    assert avatar_url(s.person("Mochi")) == "https://yt3.ggpht.com/abc=s400-c-k-c0x00ffffff-no-rj"
    done = s.start_session(mochi, now - 9000, title="Farm day", thumb="https://i.ytimg.com/vi/x/hqdefault.jpg")
    s.update_session(done, ended_at=now - 3000)
    s.replace_scheduled(mochi, "twitch", [{"key": "a", "at": now + 7200, "title": "Art night",
                                           "thumb": "https://static-cdn.jtvnw.net/ttv-boxart/1-285x380.jpg"},
                                          {"key": "b", "at": now + 90000, "title": "Waiting room",
                                           "thumb": "https://i.ytimg.com/vi/w/hqdefault.jpg"}], now=now - 60)
    auto = AutoPictures(tmp_path / "site_auto")
    auto.save(auto.name(recap_key(done)), b"PNG-wrap")          # bot.py _end_here keeps it like this

    class Images:
        async def fetch(self, url):
            f = tmp_path / ("img" + str(abs(hash(url))))
            f.write_bytes(b"JPG:" + url.encode())
            return f

    class Boards:
        async def site_board(self, group, last_sig):
            if group != "flavr" or last_sig == "sig1":
                return None
            return "2026-12-06", "sig1", b"PNG-board", [{"x": 0.1, "y": 0.2, "w": 0.2, "h": 0.3, "talent": str(mochi),
                                                         "url": "https://twitch.tv/mochitv", "label": "Mochi · 7 PM"}]

    sent = {}

    class AutoSite(FakeSite):
        def request(self, method, url, data=None, headers=None):
            path = url.split("example.test", 1)[1]
            if "/api/sync/picture/" not in path and path != "/api/sync/snapshot":
                return super().request(method, url, data, headers)
            site = self

            class Resp:
                status = 200

                async def text(self):
                    if path == "/api/sync/snapshot":
                        snap = json.loads(data)
                        site.pushes.append(snap)
                        return json.dumps({"ok": True, "missing_pictures": sorted(auto_in_use(snap))})
                    sent[path] = data
                    return '{"ok": true}'

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False
            return Resp()

    settings = type("S", (), {"site_url": "https://example.test", "site_sync_key": "k" * 40,
                              "site_access_id": "id.access", "site_access_secret": "secret",
                              "site_every": 60, "test_mode": False, "guild_id": HOME})()
    site = AutoSite("k" * 40, [])
    link = SiteLink(settings, s, EditApplier(s, OWNER, manages_other_only), http=site,
                    auto=auto, images=Images(), boards=Boards())
    await link.tick()
    first = next(t for t in site.pushes[0]["talents"] if t["name"] == "Mochi")
    assert first["auto_picture"] == ""                              # not fetched yet: not named
    assert first["past"][0]["recap"] == auto.name(recap_key(done))
    link._last_push = 0
    await link.tick()                                               # fetched last round: named and sent now
    snap = site.pushes[-1]
    m = next(t for t in snap["talents"] if t["name"] == "Mochi")
    assert m["auto_picture"] and m["past"][0]["thumb"]
    art, room = sorted(m["streams"], key=lambda x: x["at"])
    assert art["thumb"] == "" and room["thumb"]                     # a Twitch box art is no stream picture
    board = next(g for g in snap["groups"] if g["key"] == "flavr")["board"]
    assert board["week"] == "2026-12-06" and board["spots"][0]["url"] == "https://twitch.tv/mochitv"
    kinds = {p.split("kind=")[1] for p in sent}
    assert kinds == {"picture", "thumb", "recap", "board"}
    assert sent[f"/api/sync/picture/{board['picture']}?kind=board"] == b"PNG-board"
    assert json.dumps(snap)


def test_board_boxes_carry_their_stream_key():
    """render.py marks every stream box with data-spot = Tile.key (Screenshotter.png_spots reads them
    for the website's clickable board)."""
    from flavrpromo import render
    from flavrpromo.calendar import Tile
    t = Tile(kind="scheduled", name="Mochi", at=1796300000.0, person_id=7)
    assert f'data-spot="{t.key}"' in render._spot(t)


async def test_talent_add_from_the_website_admin_page():
    """The website's "Add a talent" (vtuberhq-site dashboard.talents_add, op talent_add): followed in the
    group's server like /friend add, only by the owner or a manager of that server."""
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda by, **d: {"id": 1, "op": "talent_add", "by": str(by), "data": d}      # noqa: E731

    async def refused(e):
        try:
            await a.apply(e)
        except Refused as why:
            return str(why)
        raise AssertionError(f"{e['data']} by {e['by']} was saved")

    new = dict(group="flavr", name="Nova", platform="twitch", handle="novanight")
    assert "not allowed" in await refused(edit(TALENT, **new))
    assert "not allowed" in await refused(edit(MANAGER, **new))          # MANAGER manages OTHER only
    await a.apply(edit(OWNER, **new))
    nova = s.person("Nova")
    assert nova is not None and nova["grp"] == "flavr" and s.account_owner("twitch", "novanight") == nova["id"]
    # the same channel again: already on the list here
    assert "already on the list as Nova" in await refused(edit(OWNER, **dict(new, name="Nova Again")))
    # a manager of OTHER adds the same channel there: Art Pals now follows Nova under her own name
    await a.apply(edit(MANAGER, group="main-0002", name="Somebody", platform="twitch", handle="NovaNight"))
    with s.as_server(OTHER):
        assert s.person("Nova") is not None and s.person("Somebody") is None
    # a name another server follows, with a channel it doesn't have: only the owner may
    await a.apply(edit(OWNER, group="flavr", name="Lumi", platform="youtube", handle="@lumi"))
    assert "another server" in await refused(edit(MANAGER, group="main-0002", name="Lumi", platform="kick", handle="lumi"))
    for bad in (dict(new, group="nope"), dict(new, platform="myspace"), dict(new, handle=""), dict(new, name=5)):
        await refused(edit(OWNER, **bad))
    # "Independent (no group)" (vtuberhq-site, Sen 2026-12-10): the home server's Friends list, owner or a
    # manager of the home server only
    solo = dict(group="independent", name="Sola", platform="twitch", handle="solastreams")
    assert "not allowed" in await refused(edit(MANAGER, **solo))
    await a.apply(edit(OWNER, **solo))
    assert s.person("Sola")["grp"] == "friends"
    # Sen 2026-12-12: someone already followed in FlaVR made Independent is MOVED to Friends, whether the
    # name typed matches the list's or not (Nova was added to FlaVR above), keeping their own name
    await a.apply(edit(OWNER, group="independent", name="Nova Again", platform="twitch", handle="novanight"))
    assert s.person("Nova")["grp"] == "friends" and s.person("Nova Again") is None
    await a.apply(edit(OWNER, group="independent", name="Lumi", platform="youtube", handle="@lumi"))
    assert s.person("Lumi")["grp"] == "friends"
    pushed = {t["name"]: t["groups"] for t in build_snapshot(s)["talents"]}
    assert pushed["Lumi"] == ["friends"]                    # only in a list now: Independent on the website
    assert pushed["Nova"] == ["friends", "main-0002"]       # Art Pals' own group stays (not Independent there)


def test_snapshot_says_which_groups_are_lists():
    """Each group's "kind" (the website's Independent section): the built-in Friends / Community are lists."""
    s, mochi, kuro = world()
    kinds = {g["key"]: g["kind"] for g in build_snapshot(s)["groups"]}
    assert kinds["flavr"] == "group" and kinds["friends"] == "friends"
    assert kinds["community"] == "community" and kinds["main-0002"] == "group"
    assert kinds["friends-0002"] == "friends"


class FakeGames:
    """gameinfo.GameInfo stand-in: remembers each look-up and keeps a row with a cover."""
    def __init__(self, store):
        self.store, self.asked = store, []

    async def lookup(self, game, force=False):
        self.asked.append((game, force))
        row = {"name": game, "v": 3, "cover": f"https://images.igdb.com/igdb/image/upload/t_cover_big/{game[:3]}.jpg", "at": 1}
        self.store.put(f"game_info.{game.lower()}", row)
        return row


async def test_old_game_rows_get_covers_and_the_admin_can_ask_again():
    """Sen 2026-12-10: games looked up before covers were kept (row v < 3, but with a page link) kept their
    letter; they are asked again by themselves now, and the site admin's games_recheck asks every game
    without a cover again, also fresh rows IGDB had no cover for."""
    from flavrpromo import sitelink
    from test_archive import settings
    s, mochi, kuro = world()
    fake = FakeGames(s)
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), game_info=fake)
    s.put("game_info.rimworld", {"name": "RimWorld", "v": 2, "link": "https://www.igdb.com/games/rimworld", "at": 1})
    s.put("game_info.gauntlet", {"name": "Gauntlet", "v": 3, "link": "https://www.igdb.com/games/gauntlet", "at": 9e12})
    snap = {"talents": [{"games": [{"name": n} for n in ("Just Chatting", "RimWorld", "Gauntlet", "R.E.P.O.")]}]}
    await link._game_lookups(snap)
    assert fake.asked == [("RimWorld", False), ("R.E.P.O.", False)]          # old row + never asked; not Gauntlet
    fake.asked.clear()
    await link._game_lookups(snap)
    assert fake.asked == []                                                     # all known now
    # only the owner may ask; then every game without a cover once, forced
    try:
        await link.applier.apply({"op": "games_recheck", "by": str(MANAGER), "data": {}})
        assert False
    except Refused:
        pass
    await link.applier.apply({"op": "games_recheck", "by": str(OWNER), "data": {}})
    s.put("game_info.gauntlet", {"name": "Gauntlet", "v": 3, "at": 9e12})      # IGDB had no cover for it
    await link._game_lookups(snap)
    assert fake.asked == [("Gauntlet", True)] and s.get(sitelink.RECHECK_KEY) is None    # done


async def test_fact_file_from_the_website():
    # vtuberhq-site feature "facts" (Sen 2026-12-12): the whole Fact file in a talent_update, checked field by
    # field (sitelink.FACT_LIMITS = the website's sitedata.FACT_LIMITS), kept in people.facts and pushed back
    from flavrpromo.sitelink import FACT_LIMITS
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    blank = {k: "" for k in FACT_LIMITS}
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"] == {}
    good = dict(blank, debut="2024-03-01", birthday="02-29", fan_name="Moonbeams", hashtag="ムーン_1", mark="🌙",
                art_url="https://art.example/ink")
    await a.apply({"id": 1, "op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "facts": good}})
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"] == good
    # "pronoun" (Sen 2026-12-15): she / he / they or empty; an older website's Fact file without the key is
    # taken as empty; kobold.pronoun_note tells the hosts about the people a request names
    from flavrpromo import kobold
    she = dict(good, pronoun="she")
    await a.apply({"id": 3, "op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "facts": she}})
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"]["pronoun"] == "she"
    note = kobold.pronoun_note(s, "3 streams, Mochi did 2 shows, Kuro didn't stream.")
    assert "Mochi is she/her" in note and "Kuro" not in note
    assert kobold.pronoun_note(s, "3 streams, Mochimochi did 2 shows.") == ""      # only a whole name counts
    assert kobold.pronoun_note(None, "Mochi") == ""
    # a mix (Sen 2026-12-16, the website's tick boxes): kept as sent, read out as "either is fine"
    mix = dict(good, pronoun="she/they")
    await a.apply({"id": 5, "op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "facts": mix}})
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"]["pronoun"] == "she/they"
    assert "Mochi is she/her or they/them (either is fine)" in kobold.pronoun_note(s, "Mochi did 2 shows.")
    assert kobold.pronoun_words("she/he/they") == "fine with any of she/her, he/him or they/them"
    assert kobold.pronoun_words("she/she") == "" == kobold.pronoun_words("she/it") and kobold.pronoun_words("he") == "he/him"
    old = {k: v for k, v in good.items() if k != "pronoun"}
    await a.apply({"id": 4, "op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "facts": old}})
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"]["pronoun"] == ""
    good = dict(good, pronoun="")
    for bad in (dict(good, debut="2024-02-30"), dict(good, birthday="13-01"), dict(good, hashtag="two words"),
                dict(good, art_url="http://plain.example"), dict(good, fan_name="x" * 41), {"debut": ""},
                dict(good, extra="no"), dict(good, pronoun="it"), dict(good, pronoun="they/she"), "nonsense"):
        try:
            await a.apply({"id": 2, "op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "facts": bad}})
            raise AssertionError(bad)
        except Refused:
            pass
    assert {t["name"]: t for t in build_snapshot(s)["talents"]}["Mochi"]["facts"] == good


async def test_talent_picks_their_own_end_wait():
    """Sen 2026-12-15: My page's "When a stream ends" (talent_update "end_wait", minutes 5-15, 0 = default)."""
    from flavrpromo.watcher import END_WAIT_KEY
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    await a.apply({"op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "end_wait": 12}})
    assert s.get(END_WAIT_KEY) == {str(mochi): 12}
    snap = build_snapshot(s, end_default=7)
    assert snap["end_wait_default"] == 7
    assert next(t for t in snap["talents"] if t["id"] == str(mochi))["end_wait"] == 12
    assert next(t for t in snap["talents"] if t["id"] == str(kuro))["end_wait"] == 0
    for bad in (4, 16, "10", True, 7.5):
        try:
            await a.apply({"op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "end_wait": bad}})
        except Refused:
            continue
        raise AssertionError(f"accepted {bad!r}")
    await a.apply({"op": "talent_update", "by": str(TALENT), "data": {"talent": str(mochi), "end_wait": 0}})
    assert s.get(END_WAIT_KEY) == {}                         # back to the bot's default
