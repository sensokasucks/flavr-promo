"""The website's talent status (vtuberhq-site feature "status", Sen 2026-12-16): the edit talent_status
(sitelink.EditApplier._talent_status), the watcher leaving paused people out (talent_status.paused_ids) and
the push's "partners_all" for the collab web. No network."""

from flavrpromo import talent_status as ts
from flavrpromo.sitelink import EditApplier, build_snapshot
from flavrpromo.watcher import Watcher
from test_sitelink import HOME, MANAGER, OTHER, OWNER, STRANGER, TALENT, manages_other_only, world
from test_talent_channels import refused


def edit(by, **d):
    return {"id": 1, "op": "talent_status", "by": str(by), "data": d}


async def test_hiatus_resume_and_graduation_rules():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    assert "not allowed" in await refused(a, edit(STRANGER, talent=str(mochi), do="state", state="hiatus"))
    await a.apply(edit(TALENT, talent=str(mochi), do="state", state="hiatus"))
    assert ts.state_of(s, mochi) == "hiatus" and ts.paused_ids(s) == {mochi}
    await a.apply(edit(TALENT, talent=str(mochi), do="state", state="active"))
    assert ts.paused_ids(s) == set()
    await a.apply(edit(TALENT, talent=str(mochi), do="state", state="graduated"))
    # the talent alone can't undo a graduation; a manager of one of their servers can
    assert "undo" in await refused(a, edit(TALENT, talent=str(mochi), do="state", state="active"))
    await a.apply(edit(MANAGER, talent=str(mochi), do="state", state="active"))
    assert ts.state_of(s, mochi) == "active"
    assert "not understood" in await refused(a, edit(TALENT, talent=str(mochi), do="state", state="gone"))


async def test_go_independent_moves_them_to_that_servers_friends():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    assert "not allowed" in await refused(a, edit(MANAGER, talent=str(mochi), do="independent", leave="flavr"))
    await a.apply(edit(TALENT, talent=str(mochi), do="independent", leave="flavr"))
    grp = {int(f["server_id"]): f["grp"] for f in s.followers(mochi)}
    assert grp[HOME] == "friends" and grp[OTHER] == "main"        # Art Pals still has them in its own group
    assert "aren't in that group" in await refused(a, edit(TALENT, talent=str(mochi), do="independent", leave="flavr"))


async def test_a_move_needs_both_groups_managers():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    other_main = next(t for t in build_snapshot(s)["groups"] if t["home_server"] == str(OTHER) and t["kind"] == "group")["key"]
    # Kuro: Art Pals main -> FlaVR. MANAGER manages Art Pals only, so the FlaVR side needs the owner.
    bad = edit(MANAGER, talent=str(kuro), do="move", **{"from": other_main, "to": "flavr"},
               approved_by={"from": str(MANAGER), "to": str(MANAGER)})
    assert "both groups" in await refused(a, bad)
    by_other = edit(STRANGER, talent=str(kuro), do="move", **{"from": other_main, "to": "flavr"},
                    approved_by={"from": str(MANAGER), "to": str(OWNER)})
    assert "only an approver" in await refused(a, by_other)
    await a.apply(edit(MANAGER, talent=str(kuro), do="move", **{"from": other_main, "to": "flavr"},
                       approved_by={"from": str(MANAGER), "to": str(OWNER)}))
    assert [(int(f["server_id"]), f["grp"]) for f in s.followers(kuro)] == [(HOME, "flavr")]


async def test_watcher_leaves_paused_people_out():
    s, mochi, kuro = world()
    s.add_account(mochi, "twitch", "mochimoon")
    s.add_account(kuro, "twitch", "kurokuro")
    for acc in s.accounts("twitch"):
        s.set_account_info(acc["id"], platform_id="id-" + acc["handle"])

    class Twitch:
        ready = True
        asked = []

        async def resolve(self, handles):
            return {}

        async def live(self, accounts):
            Twitch.asked = sorted(a["handle"] for a in accounts)
            return {}

    w = Watcher(s, {"twitch": Twitch()}, {})
    ts.set_state(s, mochi, "hiatus")
    await w.check("twitch")
    assert Twitch.asked == ["kurokuro"]
    ts.set_state(s, mochi, "active")
    await w.check("twitch")
    assert Twitch.asked == ["kurokuro", "mochimoon"]


def test_partners_all_counts_every_collab():
    s, mochi, kuro = world()
    now = 1796300000.0
    for days_ago in (400, 200, 2):        # two of them are older than the 90 days "partners" covers
        s.collab_add(mochi, now - days_ago * 86400, [{"kind": "person", "key": str(kuro), "name": "Kuro"}],
                     state="confirmed")
    t = {t["name"]: t for t in build_snapshot(s, tz="America/New_York", now=now)["talents"]}
    assert t["Mochi"]["partners"] == [{"id": str(kuro), "times": 1}]
    assert t["Mochi"]["partners_all"] == [{"id": str(kuro), "times": 3}]
    assert t["Kuro"]["partners_all"] == [{"id": str(mochi), "times": 3}]
