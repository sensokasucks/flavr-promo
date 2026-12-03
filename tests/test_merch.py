"""Merch & sponsors per streamer (owner 2026-12-02, flavrpromo/merch.py): entries made with /me promo and
/friend promo, the calendar tags (MERCH DROP, SPONSORED · AD, the DROP day chip) everywhere the calendar is
drawn, the go-live card's fields and the hosts' extra line. No network, no Discord."""

import random
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flavrpromo import groups, hosts, merch
from flavrpromo.calendar import build_week, week_start
from flavrpromo.calendar_post import embed
from flavrpromo.render import merch_pill, page, tiles_card
from flavrpromo.share import discord_text
from flavrpromo.store import Store
from flavrpromo.web import ics

TZ = ZoneInfo("America/New_York")
TODAY = date(2026, 11, 23)


def ts(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


NOW = ts(2026, 11, 23, 12)          # Monday noon


def world():
    store = Store(":memory:")
    groups.init(store)
    lulu = store.add_person("Lulu", "flavr")
    store.add_account(lulu, "youtube", "@luluteala")
    return store, store.person("Lulu")


def test_dates_are_read_and_checked():
    assert merch.parse_date("2026-12-05", TODAY) == "2026-12-05"
    assert merch.parse_date("12/5", TODAY) == "2026-12-05"
    assert merch.parse_date("1/10", TODAY) == "2027-01-10"            # typed in late November = next January
    assert merch.parse_date("today", TODAY) == "2026-11-23"
    assert merch.parse_date("", TODAY) == "" and merch.parse_date("soon", TODAY) is None
    assert merch.parse_days("11/26, 2026-11-28, nope", TODAY) == (["2026-11-26", "2026-11-28"], ["nope"])


def test_add_tidies_and_sponsors_always_carry_a_label():
    store, lulu = world()
    assert "https://" in merch.add(store, lulu, "merch", "Hoodie", link="javascript:alert(1)", today=TODAY)
    assert "before the start" in merch.add(store, lulu, "merch", "Hoodie", starts="11/28", ends="11/26", today=TODAY)
    assert "couldn't read" in merch.add(store, lulu, "sponsor", "GoFast", days="11/26, someday", today=TODAY)
    merch.add(store, lulu, "merch", "Hoodie", line="Cozy!", link="https://shop.example/h", starts="11/26", today=TODAY)
    out = merch.add(store, lulu, "sponsor", "GoFast VPN", line="Use code LULU", label="", days="11/27", today=TODAY,
                    own=True)
    assert out.startswith("Added. Your merch & sponsors:")
    rows = store.merch(lulu["id"])
    assert [r["kind"] for r in rows] == ["merch", "sponsor"]
    assert rows[1]["label"] == "Ad" and rows[0]["label"] == ""          # sponsors: never blank; merch: none
    assert rows[1]["hosts_ok"] == 0                                    # hosts stay quiet unless allowed
    assert "Removed GoFast VPN" in merch.remove(store, lulu, 2)
    assert "No entry 5" in merch.remove(store, lulu, 5)


def test_calendar_tags_everywhere():
    store, lulu = world()
    merch.add(store, lulu, "merch", "Hoodie", starts="11/26", ends="11/30", today=TODAY)
    merch.add(store, lulu, "sponsor", "GoFast VPN", label="Sponsored", days="11/27", today=TODAY)
    store.replace_scheduled(lulu["id"], "youtube", [
        {"key": "v1", "at": ts(2026, 11, 26, 19), "title": "Drop night"},
        {"key": "v2", "at": ts(2026, 11, 27, 19), "title": "Sponsored stream"},
        {"key": "v3", "at": ts(2026, 11, 28, 19), "title": "Just games"}], now=NOW)
    week = build_week(store, "flavr", week_start(NOW, TZ), NOW, TZ)
    drop, ad, plain = sorted(week.tiles(), key=lambda t: t.at)
    assert drop.drop == ["Hoodie"] and not drop.sponsor
    assert ad.sponsor == "GoFast VPN" and ad.ad_label == "Sponsored" and not ad.drop
    assert not plain.drop and not plain.sponsor
    assert week.drops[4] == ["Lulu"] and not any(week.drops[i] for i in (0, 1, 2, 3, 5, 6))   # Thursday's chip
    board = page(week, lambda u: "")
    assert "MERCH DROP" in board and "SPONSORED" in board and "SPONSORED · AD" not in board and "<i>DROP</i>" in board
    assert "MERCH DROP" in tiles_card("flavr", "THURSDAY", [drop], TZ, lambda u: "")
    assert merch_pill(plain) == "" and "SPONSORED" in merch_pill(ad)
    post = "\n".join(v for _, v in embed(week)["fields"])
    assert "merch drop: Hoodie" in post and "Sponsored (Sponsored): GoFast VPN" in post
    assert "merch drop" in discord_text(week)
    assert "Lulu: Drop night · merch drop: Hoodie" in ics([week], NOW)
    # a change of entries redraws the board
    sig = week.signature()
    merch.remove(store, lulu, 1)
    assert build_week(store, "flavr", week_start(NOW, TZ), NOW, TZ).signature() != sig


def test_go_live_fields_and_host_lines():
    store, lulu = world()
    merch.add(store, lulu, "merch", "Hoodie", line="Cozy!", link="https://shop.example/h", code="LULU10",
              starts="11/26", ends="11/30", today=TODAY)
    merch.add(store, lulu, "sponsor", "GoFast VPN", line="Use code LULU for 20% off", days="11/26, 11/27",
              today=TODAY)
    fields = merch.live_fields(store, lulu["id"], "2026-11-26")
    assert fields[0][0] == "🛍️ New today" and "[Hoodie](https://shop.example/h): Cozy! (code `LULU10`)" in fields[0][1]
    assert fields[1] == ("💼 Sponsored · Ad", "**GoFast VPN**: Use code LULU for 20% off")   # the line as typed
    assert merch.live_fields(store, lulu["id"], "2026-11-29") == []
    # hosts: the drop first, then the last day; the sponsor only once the person allows it
    assert merch.host_promo(store, lulu["id"], "2026-11-26") == ("merch_drop", {"merch": "Hoodie"})
    assert merch.host_promo(store, lulu["id"], "2026-11-30") == ("merch_last_chance", {"merch": "Hoodie"})
    assert merch.host_promo(store, lulu["id"], "2026-11-27") == ("", {})
    merch.add(store, lulu, "sponsor", "Snack Co", days="11/28", hosts_ok=True, today=TODAY)
    slot, blanks = merch.host_promo(store, lulu["id"], "2026-11-28")
    assert slot == "sponsor_stream" and blanks == {"sponsor": "Snack Co", "ad_label": "Ad"}
    for key in hosts.HOSTS:
        for seed in range(6):
            line = hosts.promo_line(key, slot, "Lulu", blanks, random.Random(seed))
            assert "Snack Co" in line and ("ad" in line.lower() or "sponsor" in line.lower())


def test_sponsor_line_without_ad_words_gets_labelled():
    hosts._overrides = {"clark": {"sponsor_stream": ["{sponsor} today."]}}
    try:
        assert hosts.promo_line("clark", "sponsor_stream", "Lulu", {"sponsor": "Snack Co", "ad_label": "Ad"}) == \
            "[Ad] Snack Co today."
    finally:
        hosts._overrides = {}
