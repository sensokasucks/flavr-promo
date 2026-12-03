"""Community streams on the public website (flavrpromo/promo.py PUBLIC_KEY, flavrpromo/sitelink.py
``_community`` and the "community_public" edit): only people who said yes are sent, with the platform
channel's name and never a Discord name or id. No network, no Discord."""

import json
import time

import pytest

from flavrpromo.promo import public_ids, set_public
from flavrpromo.sitelink import EditApplier, Refused, build_snapshot, forget_person

from test_sitelink import MANAGER, OWNER, STRANGER, TALENT, manages_other_only, world

FAN = 200000000000000009          # a community member who isn't a talent


def add_rows(s, now):
    """Two community streams by the talent, one by a fan, one still waiting for a time."""
    base = {"added_at": now, "added_by": "x", "post_channel": "1", "post_message": "2"}
    s.promo_add(platform="twitch", item_key="mochi@1", channel="mochi", platform_id="11", state="scheduled",
                at=now + 3600, title="Art night", url="https://twitch.tv/mochi", name="Mochi", author_id=str(TALENT), **base)
    s.promo_add(platform="kick", item_key="mochi@2", channel="mochi", platform_id="mochi", state="past",
                at=now - 86400, end_at=now - 80000, title="Farm day", url="https://kick.com/mochi/videos",
                name="Mochi's Discord name", author_id=str(TALENT), **base)
    s.promo_add(platform="youtube", item_key="abcdefghijk", channel="UCx", platform_id="UCx", state="live",
                at=now - 600, title="Fan stream", url="https://youtu.be/abcdefghijk", name="Fan Channel",
                author_id=str(FAN), **base)
    s.promo_add(platform="twitch", item_key="fan@w1", channel="fan", platform_id="12", state="waiting",
                at=now, until=now + 3600, name="fan", author_id=str(FAN), **base)


def test_nothing_goes_to_the_website_without_a_yes():
    s, mochi, _ = world()
    now = time.time()
    add_rows(s, now)
    snap = build_snapshot(s, now=now)
    assert snap["community"] == []
    assert {t["name"]: t["community_public"] for t in snap["talents"]}["Mochi"] is False


def test_only_people_who_said_yes_and_never_their_discord():
    s, mochi, _ = world()
    now = time.time()
    add_rows(s, now)
    assert set_public(s, FAN, True) and not set_public(s, FAN, True)
    snap = build_snapshot(s, now=now)
    [live] = snap["community"]                      # the fan's waiting row has no time yet: left out
    assert live == {"group": "community", "talent": "", "platform": "youtube", "name": "Fan Channel",
                    "title": "Fan stream", "game": "", "url": "https://youtu.be/abcdefghijk",
                    "at": int(now - 600), "end": 0, "state": "live"}
    set_public(s, TALENT, True)
    snap = build_snapshot(s, now=now)
    mine = [c for c in snap["community"] if c["talent"] == str(mochi)]
    assert [(c["state"], c["name"]) for c in mine] == [("past", "mochi"), ("planned", "Mochi")]
    assert {t["name"]: t["community_public"] for t in snap["talents"]}["Mochi"] is True
    assert str(TALENT) not in json.dumps(snap["community"]) and str(FAN) not in json.dumps(snap["community"])
    # taking the yes back: gone with the next push
    set_public(s, FAN, False)
    assert public_ids(s) == {str(TALENT)}
    assert all(c["talent"] == str(mochi) for c in build_snapshot(s, now=now)["community"])


async def test_only_the_talent_themselves_can_tick_the_box():
    s, mochi, kuro = world()
    a = EditApplier(s, OWNER, manages_other_only)
    edit = lambda by, **d: {"id": 1, "op": "community_public", "by": str(by), "data": d}      # noqa: E731
    for bad in (edit(OWNER, talent=str(mochi), on=True), edit(MANAGER, talent=str(mochi), on=True),
                edit(STRANGER, talent=str(mochi), on=True), edit(TALENT, talent=str(kuro), on=True),
                edit(TALENT, talent=str(mochi), on="yes")):
        with pytest.raises(Refused):
            await a.apply(bad)
    assert public_ids(s) == set()
    await a.apply(edit(TALENT, talent=str(mochi), on=True))
    assert public_ids(s) == {str(TALENT)}
    await a.apply(edit(TALENT, talent=str(mochi), on=False))
    assert public_ids(s) == set()


def test_delete_my_data_takes_the_yes_back():
    s, *_ = world()
    set_public(s, FAN, True)
    forget_person(s, None, str(FAN))
    assert public_ids(s) == set()
