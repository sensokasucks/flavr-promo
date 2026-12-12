"""The website's Stream channels editor (Sen 2026-12-12: "there's no way for talents to edit their stream channels
once they save it the first time"): the edit talent_channels (sitelink.EditApplier._talent_channels, saved by
Store.set_accounts in one go) and the "id" / "typed" fields the push carries for it. No network."""

import time

from flavrpromo.sitelink import EditApplier, Refused, build_snapshot
from test_sitelink import HOME, MANAGER, OTHER, OWNER, STRANGER, TALENT, manages_other_only, world


def edit(by, **d):
    return {"id": 1, "op": "talent_channels", "by": str(by), "data": d}


async def refused(a, e):
    try:
        await a.apply(e)
    except Refused as r:
        return str(r)
    raise AssertionError("should have been refused")


def chans(s, name="Mochi"):
    return sorted((a["platform"], a["handle"]) for a in s.person_anywhere(name)["accounts"])


def pushed(s, name="Mochi"):
    return next(t for t in build_snapshot(s)["talents"] if t["name"] == name)["channels"]


async def test_the_talent_adds_changes_and_removes_their_channels():
    s, mochi, kuro = world()
    s.add_account(mochi, "twitch", "mochimoon")
    s.add_account(mochi, "youtube", "@mochiOld")
    s.add_account(mochi, "youtube", "UCmochi2ndchannel")
    s.set_main(mochi, "youtube")
    yt = [c for c in pushed(s) if c["platform"] == "youtube"]
    s.set_account_info(int(yt[0]["id"]), display="Mochi Moon Ch.")
    # the push says which row is which and what was typed (pages still show the channel's own name)
    first = {c["typed"]: c for c in pushed(s)}
    assert first["@mochiOld"]["handle"] == "Mochi Moon Ch." and first["mochimoon"]["id"].isdigit()
    # an upcoming stream of the YouTube channel that changes goes; the Twitch one stays
    now = time.time()
    for plat in ("youtube", "twitch"):
        s._db.execute("INSERT INTO scheduled(person_id, platform, item_key, at, first_seen) VALUES(?,?,?,?,?)",
                      (mochi, plat, plat + "1", now + 3600, now))
    a = EditApplier(s, OWNER, manages_other_only)
    await a.apply(edit(TALENT, talent=str(mochi), main="kick", channels=[
        {"id": first["mochimoon"]["id"], "platform": "twitch", "handle": "mochimoon"},       # kept
        {"id": first["@mochiOld"]["id"], "platform": "youtube", "handle": "@mochiNew"},     # changed
        {"id": "", "platform": "kick", "handle": "mochi"},                                    # added
        {"id": "", "platform": "kick", "handle": "MOCHI"}]))                                  # typed twice: once
    # the second YouTube channel was left out: no longer followed
    assert chans(s) == [("kick", "mochi"), ("twitch", "mochimoon"), ("youtube", "@mochiNew")]
    p = s.person_anywhere("Mochi")
    assert p["main_platform"] == "kick"
    yt_row = next(x for x in p["accounts"] if x["platform"] == "youtube")
    assert yt_row["display"] == "" and yt_row["id"] == int(first["@mochiOld"]["id"])     # looked up again
    left = {r[0] for r in s._db.execute("SELECT platform FROM scheduled WHERE person_id=?", (mochi,))}
    assert left == {"twitch"}
    # saved again before the next push (the new Kick row has no id yet): nothing doubles
    await a.apply(edit(TALENT, talent=str(mochi), channels=[
        {"id": "", "platform": "kick", "handle": "mochi"},
        {"id": first["mochimoon"]["id"], "platform": "twitch", "handle": "mochimoon"}]))
    assert chans(s) == [("kick", "mochi"), ("twitch", "mochimoon")]
    # the main platform lost its channel: back to automatic
    await a.apply(edit(TALENT, talent=str(mochi), channels=[{"id": "", "platform": "twitch", "handle": "mochimoon"}]))
    assert s.person_anywhere("Mochi")["main_platform"] == ""


async def test_bad_or_taken_channels_change_nothing():
    s, mochi, kuro = world()
    s.add_account(mochi, "twitch", "mochimoon")
    s.add_account(kuro, "twitch", "kurocat")
    a = EditApplier(s, OWNER, manages_other_only)
    tw = pushed(s)[0]["id"]
    base = {"id": tw, "platform": "twitch", "handle": "mochimoon"}
    for bad in ([], "nope", [{"platform": "myspace", "handle": "x"}], [{"platform": "twitch", "handle": "  "}],
                [{"platform": "kick", "handle": 5}],
                [dict(base, id=7)], [base] * 10):
        await refused(a, edit(TALENT, talent=str(mochi), channels=bad))
    assert "keep at least one" in await refused(a, edit(TALENT, talent=str(mochi), channels=[]))
    # someone else's channel (any case): the whole edit is refused, the kept rows untouched
    msg = await refused(a, edit(TALENT, talent=str(mochi), channels=[
        dict(base, handle="mochi2"), {"id": "", "platform": "twitch", "handle": "KuroCat"}]))
    assert "someone else" in msg and chans(s) == [("twitch", "mochimoon")]
    # a main platform they have no channel on
    await refused(a, edit(TALENT, talent=str(mochi), main="youtube", channels=[base]))
    await refused(a, edit(TALENT, talent=str(mochi), main="myspace", channels=[base]))


async def test_who_may_change_channels():
    s, mochi, kuro = world()
    s.add_account(mochi, "twitch", "mochimoon")
    s.add_account(kuro, "kick", "kurocat")
    a = EditApplier(s, OWNER, manages_other_only)
    one = lambda h: [{"id": "", "platform": "twitch", "handle": h}]     # noqa: E731
    await refused(a, edit(STRANGER, talent=str(mochi), channels=one("x1")))
    # Mochi is followed by two servers: a manager of one of them may not change their channels (like
    # /friend edit), the talent and the owner may
    assert "another server" in await refused(a, edit(MANAGER, talent=str(mochi), channels=one("x2")))
    await a.apply(edit(TALENT, talent=str(mochi), channels=one("mochi_tv")))
    await a.apply(edit(OWNER, talent=str(mochi), channels=one("mochimoon")))
    assert chans(s) == [("twitch", "mochimoon")]
    # Kuro is followed only by OTHER, where MANAGER has Manage Server
    await a.apply(edit(MANAGER, talent=str(kuro), channels=[{"id": "", "platform": "kick", "handle": "kurocat"},
                                                            {"id": "", "platform": "twitch", "handle": "kuro"}]))
    assert chans(s, "Kuro") == [("kick", "kurocat"), ("twitch", "kuro")]
    # an email-linked talent: their own talent only
    me = "m0123456789abcdef"
    s.put("site_email_people", {str(mochi): me})
    await a.apply({"id": 2, "op": "talent_channels", "by": me,
                   "data": {"talent": str(mochi), "channels": one("mochi_email")}})
    assert chans(s) == [("twitch", "mochi_email")]
    await refused(a, {"id": 3, "op": "talent_channels", "by": me, "data": {"talent": str(kuro), "channels": one("k")}})
    assert HOME and OTHER
