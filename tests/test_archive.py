"""The website's change archive at home (flavrpromo/archive.py and SiteLink.archive_round): the zip, its
check, the ack, the 6-hourly times, and sending wiki versions back to a website that lost them. A
stand-in website; no network, no Discord."""

import datetime as dt
import json
import zipfile
from zoneinfo import ZoneInfo

from flavrpromo.archive import SiteArchive, next_slot, page_text
from flavrpromo.sitelink import EditApplier, SiteLink, signature

from test_sitelink import OWNER, manages_other_only, world

PIC = "ab" * 16 + ".webp"
KEY = "k" * 40


def settings():
    return type("S", (), {"site_url": "https://example.test", "site_sync_key": KEY, "site_access_id": "",
                          "site_access_secret": "", "site_every": 60, "test_mode": False, "guild_id": 1,
                          "timezone": "America/New_York"})()


def wiki_row(i, lore, at=None):
    return {"id": i, "kind": "talent", "key": "1", "at": at or 1764790000.0 + i, "by": "200000000000000003",
            "by_name": "Mochi", "by_label": "Mochi Moonbeam", "note": "", "restored_from": 0,
            "doc": {"sections": {"lore": lore}, "facts": {"fan_name": "Little moons"},
                    "gallery": [{"name": PIC, "caption": "Art"}]}}


class ArchiveSite:
    """A stand-in website for the archive addresses: hands out ``rows`` until they are acked."""

    def __init__(self, rows, total=None):
        self.rows, self.acked, self.returned, self.pictures_back = rows, [], [], []
        self.total = total               # wiki_total to report (None: as many as rows + acked)

    def request(self, method, url, data=None, headers=None):
        site = self
        path = url.split("example.test", 1)[1]
        body = data or b""
        assert headers["X-VHQ-Signature"] == signature(KEY, headers["X-VHQ-Time"], method, path, body)

        class Resp:
            status = 200

            async def read(self):
                return b"RIFF-gallery"

            async def text(self):
                if path == "/api/sync/archive":
                    waiting = [w for w in site.rows["wiki"] if w["id"] not in site.acked]
                    total = site.total if site.total is not None else len(site.rows["wiki"])
                    return json.dumps({"wiki": waiting, "edits": [], "more": False,
                                       "pictures": [{"name": PIC, "kind": "gallery", "talent": "wiki:talent:1",
                                                     "by": "1", "at": 1.0, "bytes": 12}] if waiting else [],
                                       "waiting": {"wiki_revs": len(waiting)}, "wiki_total": total})
                if path == "/api/sync/archive/ack":
                    site.acked += json.loads(body)["wiki"]
                    return '{"ok": true}'
                if path == "/api/sync/archive/return":
                    site.returned += json.loads(body)["wiki"]
                    return json.dumps({"ok": True, "added": len(json.loads(body)["wiki"]), "missing_pictures": [PIC]})
                if path.startswith("/api/sync/picture/"):
                    site.pictures_back.append((path, body))
                    return '{"ok": true}'
                return '{"ok": true}'

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False
        return Resp()


def test_rounds_are_at_midnight_6_noon_and_6_pm():
    tz = ZoneInfo("America/New_York")
    at = dt.datetime(2026, 12, 3, 13, 40, tzinfo=tz).timestamp()
    assert dt.datetime.fromtimestamp(next_slot(at, tz), tz) == dt.datetime(2026, 12, 3, 18, 0, tzinfo=tz)
    late = dt.datetime(2026, 12, 3, 19, 0, tzinfo=tz).timestamp()
    assert dt.datetime.fromtimestamp(next_slot(late, tz), tz) == dt.datetime(2026, 12, 4, 0, 0, tzinfo=tz)


def test_page_text_is_readable_without_the_website():
    text = page_text(wiki_row(7, "Fell off the moon."))
    assert "Version: 7" in text and "## Lore\nFell off the moon." in text and "Fan name: Little moons" in text
    assert f"pictures/{PIC}  Art" in text


async def test_a_round_writes_a_checked_zip_and_only_then_acks(tmp_path):
    s, *_ = world()
    archive = SiteArchive(tmp_path / "site_archive")
    site = ArchiveSite({"wiki": [wiki_row(1, "v1"), wiki_row(2, "v2")]})
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, archive=archive)
    await link._archive_if_due(now=1764790000.0)
    assert site.acked == [1, 2]
    [zip_path] = archive.files()
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        assert {"index.json", "wiki/talent/1/1.txt", "wiki/talent/1/2.json", f"pictures/{PIC}"} <= names
        assert z.read(f"pictures/{PIC}") == b"RIFF-gallery"
        index = json.loads(z.read("index.json"))
        assert [w["id"] for w in index["wiki"]] == [1, 2] and index["website"] == "https://example.test"
    state = s.get("site_archive")
    assert state["items"] == 3 and state["file"] == zip_path.name and state["next"] > 1764790000.0
    # not due again until the next slot; nothing new = no zip
    await link._archive_if_due(now=1764790060.0)
    assert len(archive.files()) == 1
    await link._archive_if_due(now=state["next"] + 1)
    assert len(archive.files()) == 1 and s.get("site_archive")["items"] == 0


async def test_a_broken_round_acks_nothing(tmp_path, monkeypatch):
    s, *_ = world()
    archive = SiteArchive(tmp_path / "site_archive")
    site = ArchiveSite({"wiki": [wiki_row(1, "v1")]})
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, archive=archive)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(archive, "write", broken)
    await link._archive_if_due(now=1764790000.0)
    assert site.acked == [] and "disk full" in s.get("site_archive")["error"]
    assert not s.get("site_archive").get("next")           # tried again at the next tick


async def test_versions_go_back_to_a_website_that_lost_them(tmp_path):
    s, *_ = world()
    archive = SiteArchive(tmp_path / "site_archive")
    site = ArchiveSite({"wiki": [wiki_row(1, "v1"), wiki_row(2, "v2")]})
    link = SiteLink(settings(), s, EditApplier(s, OWNER, manages_other_only), http=site, archive=archive)
    await link.archive_round(now=1764790000.0)
    assert archive.wiki_count() == 2 and site.returned == []
    # a new website: nothing archived there any more
    fresh = ArchiveSite({"wiki": []}, total=0)
    link.http = fresh
    out = await link.archive_round(now=1764800000.0)
    assert [w["doc"]["sections"]["lore"] for w in fresh.returned] == ["v1", "v2"] and out["returned"] == 2
    assert fresh.pictures_back == [(f"/api/sync/picture/{PIC}?kind=gallery", b"RIFF-gallery")]
    assert len(archive.files()) == 1                          # nothing new to archive from it


def test_article_saves_and_writer_changes_go_into_the_zip_and_can_be_forgotten(tmp_path):
    """Website feature "articles" (2026-12-03): every article save and Sen's writer changes are in the zip
    (readable .txt + exact .json), the zip check counts them, and forget takes the writer's id and name
    out while the public pen name stays."""
    writer = "200000000000000007"
    got = {"wiki": [], "edits": [], "pictures": [],
           "articles": [{"id": 4, "article": 2, "at": 1764790000.0, "by": writer, "by_name": "PenDiscord",
                         "byline": "Pen Name", "section": "news", "group": "flavr", "title": "FlaVR night",
                         "body": "It was **great**.", "status": "published", "what": "published"},
                        {"id": "x", "article": 2}],            # not an int id: left out
           "writers": [{"id": 9, "at": 1764780000.0, "by": OWNER, "by_name": "Sen", "writer": writer,
                        "data": {"byline": "Pen Name", "groups": ["flavr"], "mode": "check"}}]}
    batch = SiteLink._archive_rows(got)
    assert [a["id"] for a in batch["articles"]] == [4] and [w["id"] for w in batch["writers"]] == [9]
    archive = SiteArchive(tmp_path)
    path = archive.write(batch, {}, "https://example.test", now=1764790000.0)
    with zipfile.ZipFile(path) as z:
        text = z.read("articles/2/4.txt").decode()
        index = json.loads(z.read("index.json"))
        assert json.loads(z.read("writers/9.json"))["data"]["groups"] == ["flavr"]
    assert "FlaVR night" in text and "Byline: Pen Name" in text and "It was **great**." in text
    assert [a["file"] for a in index["articles"]] == ["articles/2/4.txt"] and len(index["writers"]) == 1
    assert archive.forget(writer) == {"zips": 1, "files": 4}       # index, article .json + .txt, writer row
    with zipfile.ZipFile(path) as z:
        everything = b"".join(z.read(n) for n in z.namelist())
    assert writer.encode() not in everything and b"PenDiscord" not in everything and b"Pen Name" in everything
