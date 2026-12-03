"""
Tests for the 2026-12-03 round:
  - taking one person out of the website archive zips (flavrpromo/archive.py scrub / SiteArchive.forget,
    sitelink.forget_person, and the website's "forget" list in SiteLink.tick)
  - /me schedule-picture's data side (sitelink.set_schedule_picture / schedule_weeks)
No network, no Discord.
"""

import datetime as dt
import json
import zipfile
from zoneinfo import ZoneInfo

import pytest

from flavrpromo import sitelink
from flavrpromo.archive import REMOVED, SiteArchive, scrub
from flavrpromo.sitelink import EditApplier, PictureCopies, Refused, SiteLink

from test_archive import ArchiveSite, settings, wiki_row
from test_sitelink import OWNER, manages_other_only, world

MOCHI_ID = "200000000000000003"          # wiki_row's "by"
OTHER_ID = "200000000000000009"
TZ = ZoneInfo("America/New_York")


def edit_row(i, by, name):
    return {"id": i, "at": 1764790000 + i, "by": by, "by_name": name, "op": "talent_link", "status": "done",
            "note": "", "data": {"talent": "1", "discord_id": by}}


# ---- the archive ----

def test_scrub_takes_out_ids_and_names_only():
    row = edit_row(1, MOCHI_ID, "Mochi")
    row["hidden_by"], row["hidden_name"] = OTHER_ID, "Kuro"
    clean = scrub(row, frozenset({MOCHI_ID}))
    assert clean["by"] == "" and clean["by_name"] == REMOVED and clean["data"]["discord_id"] == ""
    assert clean["hidden_by"] == OTHER_ID and clean["hidden_name"] == "Kuro"     # someone else stays
    assert clean["op"] == "talent_link" and clean["data"]["talent"] == "1"


async def test_forget_rewrites_old_zips_and_later_ones_leave_them_out(tmp_path):
    s, *_ = world()
    archive = SiteArchive(tmp_path / "site_archive")
    site = ArchiveSite({"wiki": [wiki_row(1, "Mochi's lore"), wiki_row(2, "v2")]})
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, archive=archive)
    await link.archive_round(now=1764790000.0)
    # a second zip from someone else only: left untouched
    other = archive.write({"wiki": [], "pictures": [], "edits": [edit_row(5, OTHER_ID, "Kuro")]}, {},
                          "https://example.test", now=1764800000.0)
    before_other = other.read_bytes()

    got = sitelink.forget_person(s, archive, MOCHI_ID)
    assert got["zips"] == 1 and s.get("site_forgotten") == [MOCHI_ID]
    first = archive.files()[0]
    with zipfile.ZipFile(first) as z:
        assert z.testzip() is None
        everything = b"".join(z.read(n) for n in z.namelist())
        assert MOCHI_ID.encode() not in everything and b"Mochi\"" not in everything
        wiki = json.loads(z.read("wiki/talent/1/1.json"))
        assert wiki["by"] == "" and wiki["by_name"] == REMOVED
        assert wiki["doc"]["sections"]["lore"] == "Mochi's lore"            # the page itself stays
        assert f"by {REMOVED}" in z.read("wiki/talent/1/1.txt").decode()    # the readable copy too
        assert json.loads(z.read("index.json"))["wiki"][0]["by_name"] == REMOVED
    assert other.read_bytes() == before_other
    assert archive.wiki_count() == 2                                       # nothing lost
    # doing it again changes nothing; the id is listed once
    assert sitelink.forget_person(s, archive, MOCHI_ID)["zips"] == 0 and s.get("site_forgotten") == [MOCHI_ID]
    # a later zip with them in it leaves them out from the start
    later = archive.write({"wiki": [], "pictures": [], "edits": [edit_row(6, MOCHI_ID, "Mochi")]}, {},
                          "https://example.test", now=1764810000.0, forgotten=s.get("site_forgotten"))
    with zipfile.ZipFile(later) as z:
        assert MOCHI_ID.encode() not in b"".join(z.read(n) for n in z.namelist())
    with pytest.raises(ValueError):
        sitelink.forget_person(s, archive, "../../etc")


async def test_the_websites_forget_list_is_done_and_acked(tmp_path):
    s, *_ = world()
    archive = SiteArchive(tmp_path / "site_archive")
    archive.write({"wiki": [wiki_row(1, "lore")], "pictures": [], "edits": []}, {}, "https://example.test",
                  now=1764790000.0)
    acks = []

    class Site:
        def request(self, method, url, data=None, headers=None):
            path = url.split("example.test", 1)[1]

            class Resp:
                status = 200

                async def text(self):
                    if path == "/api/sync/edits":
                        return json.dumps({"edits": [], "forget": [MOCHI_ID, "nonsense"]})
                    if path == "/api/sync/edits/ack":
                        acks.append(json.loads(data))
                    return '{"ok": true}'

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False
            return Resp()
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), http=Site(), archive=archive)
    await link.tick()
    assert acks == [{"done": [], "refused": [], "forgotten": [MOCHI_ID]}]
    with zipfile.ZipFile(archive.files()[0]) as z:
        assert MOCHI_ID.encode() not in z.read("wiki/talent/1/1.json")


# ---- /me schedule-picture ----

def test_schedule_weeks_match_the_website():
    # Thursday Dec 3 2026: this week (Nov 29 - Dec 5) by default, shown until the end of Sunday Dec 6
    thu = dt.datetime(2026, 12, 3, 12, 0, tzinfo=TZ).timestamp()
    weeks = sitelink.schedule_weeks(thu, TZ)
    assert [w["start"] for w in weeks] == [dt.date(2026, 11, 29), dt.date(2026, 12, 6)]
    assert weeks[0]["default"] and not weeks[1]["default"]
    assert dt.datetime.fromtimestamp(weeks[0]["until"], TZ) == dt.datetime(2026, 12, 7, 0, 0, tzinfo=TZ)
    # Friday: next week by default
    fri = dt.datetime(2026, 12, 4, 12, 0, tzinfo=TZ).timestamp()
    assert sitelink.schedule_weeks(fri, TZ)[1]["default"]


def test_set_schedule_picture(tmp_path):
    s, mochi, _ = world()
    copies = PictureCopies(tmp_path / "site_pictures")
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 100
    thu = dt.datetime(2026, 12, 3, 12, 0, tzinfo=TZ).timestamp()
    name, week = sitelink.set_schedule_picture(s, copies, mochi, png, None, TZ, now=thu)
    assert sitelink.PICTURE_NAME_RE.match(name) and copies.has(name) and week["start"] == dt.date(2026, 11, 29)
    person = next(p for p in s.everyone() if p["id"] == mochi)
    assert person["schedule_pic"] == name and person["schedule_until"] == week["until"]
    # the next push carries it, so the website asks for the file (kind "schedule")
    snap = sitelink.build_snapshot(s, 0)
    assert sitelink.pictures_in_use(snap)[name] == "schedule"
    _, nxt = sitelink.set_schedule_picture(s, copies, mochi, png, 1, TZ, now=thu)
    assert nxt["start"] == dt.date(2026, 12, 6)
    for bad in (b"<html>not a picture", b"\x89PNG\r\n\x1a\n" + b"x" * (sitelink.MAX_PICTURE + 1)):
        with pytest.raises(Refused):
            sitelink.set_schedule_picture(s, copies, mochi, bad, None, TZ, now=thu)
