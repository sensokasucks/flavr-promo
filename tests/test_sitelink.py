"""The website link (flavrpromo/sitelink.py): what the website is sent, how its changes are checked again
before they are saved, and one whole round against a stand-in website. No network, no Discord."""

import json

from flavrpromo import groups, merch
from flavrpromo.sitelink import EditApplier, Refused, SiteLink, build_snapshot, signature, site_key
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

    def __init__(self, key, edits):
        self.key, self.edits, self.pushes, self.acks = key, edits, [], []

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
                    return json.dumps({"edits": site.edits})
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
