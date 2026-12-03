"""Pack-up, unpack and the nightly backup (flavrpromo/backup.py) and its page (backup_page.py)."""
import asyncio
import sqlite3
import tarfile

import pytest

from flavrpromo import backup, backup_page
from flavrpromo.backup import BackupError, Backups
from pathlib import Path

from flavrpromo.store import Store

ENV = {"DISCORD_TOKEN": "tok-secret", "OWNER_ID": "7", "TZ": "America/New_York", "NOT_A_SETTING": "x"}


def data_folder(tmp_path):
    """A DATA_DIR like the bot's: a database with two people, a host picture, and things that are NOT packed."""
    data = tmp_path / "data"
    s = Store(data / backup.DB_NAME, home_server=1)
    a = s.add_person("Mochi", "flavr")
    s.add_person("Kuro", "friends")
    s.add_account(a, "twitch", "mochi")
    s.start_session(a, 100.0)
    (data / "hosts" / "clark").mkdir(parents=True)
    (data / "hosts" / "clark" / "happy.webp").write_bytes(b"picture" * 50)
    (data / "cache" / "img").mkdir(parents=True)
    (data / "cache" / "img" / "big.png").write_bytes(b"x" * 500)
    (data / "backups").mkdir(exist_ok=True)
    (data / "backups" / "before-master-list.db").write_bytes(b"old")
    return data, s


def names(path, word=""):
    """The file names inside a pack-up."""
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        tar = path
        if path.name.endswith(backup.LOCKED):
            tar = Path(tmp) / "t.tar.gz"
            backup.unlock(path, tar, word)
        with tarfile.open(tar) as t:
            return set(t.getnames())


def test_locked_pack_round_trip(tmp_path):
    data, _ = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "correct horse", env=ENV, now=1_800_000_000)
    assert out.name.startswith("flavr-promo-") and out.name.endswith(".fpb")
    assert b"tok-secret" not in out.read_bytes() and b"Mochi" not in out.read_bytes()      # really locked
    m = backup.verify(out, "correct horse")
    assert m["counts"] == {"people": 2, "channels": 1, "streams": 1}
    assert names(out, "correct horse") == {"manifest.json", "settings.env", "data/flavr_promo.db",
                                            "data/hosts/clark/happy.webp"}      # no cache, no backups folder
    new = tmp_path / "new-machine"
    got = backup.unpack(out, new, "correct horse")
    assert [p["name"] for p in Store(new / backup.DB_NAME, home_server=1).people()] == ["Kuro", "Mochi"]
    assert (new / "hosts" / "clark" / "happy.webp").read_bytes() == b"picture" * 50
    text = open(got["settings_file"]).read()
    assert "DISCORD_TOKEN=tok-secret" in text and "OWNER_ID=7" in text and "NOT_A_SETTING" not in text
    assert not list(new.glob(".unpacking-*"))


def test_wrong_passphrase_and_damage_are_refused(tmp_path):
    data, _ = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "right", env=ENV)
    with pytest.raises(BackupError, match="Wrong passphrase"):
        backup.verify(out, "wrong")
    with pytest.raises(BackupError, match="locked"):
        backup.verify(out, "")
    blob = bytearray(out.read_bytes())
    cut = tmp_path / "flavr-promo-cut.fpb"
    cut.write_bytes(bytes(blob[:len(blob) // 2]))            # a copy that didn't finish
    with pytest.raises(BackupError):
        backup.verify(cut, "right")
    blob[-5] ^= 1                                            # one flipped bit near the end
    bad = tmp_path / "flavr-promo-bad.fpb"
    bad.write_bytes(bytes(blob))
    with pytest.raises(BackupError):
        backup.verify(bad, "right")


def test_big_file_spans_several_locked_pieces(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "PIECE", 1000)               # tiny pieces: many of them, plus exact-multiple edge
    data, _ = data_folder(tmp_path)
    (data / "hosts" / "big.bin").write_bytes(bytes(range(256)) * 40)
    out = backup.pack(data, tmp_path / "out", "pw", env=ENV)
    assert len(backup.verify(out, "pw")["files"]) == 4
    src, locked, back = tmp_path / "exact", tmp_path / "exact.fpb", tmp_path / "exact.out"
    for size in (0, 1000, 2000, 2001):                       # empty, exactly one piece, exactly two, one byte over
        src.write_bytes(b"a" * size)
        backup.lock(src, locked, "pw")
        backup.unlock(locked, back, "pw")
        assert back.read_bytes() == b"a" * size


def test_plain_pack_leaves_the_settings_out(tmp_path):
    data, _ = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "", env=ENV)
    assert out.name.endswith(".tar.gz")
    assert "settings.env" not in names(out)
    assert backup.verify(out)["locked"] is False
    assert backup.unpack(out, tmp_path / "new")["settings_file"] == ""


def test_pack_while_the_bot_is_writing(tmp_path):
    data, s = data_folder(tmp_path)
    s._db.execute("INSERT INTO people(name, added_at) VALUES('Half', 1)")       # an open, uncommitted change
    out = backup.pack(data, tmp_path / "out", "pw", env=ENV)
    assert backup.verify(out, "pw")["counts"]["people"] == 2                   # the copy is the last saved state
    s._db.commit()


def test_unpack_refuses_a_folder_with_a_database_unless_forced(tmp_path):
    data, _ = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "", env=ENV)
    other = tmp_path / "other"
    Store(other / backup.DB_NAME).add_person("Someone else")
    with pytest.raises(BackupError, match="already has a database"):
        backup.unpack(out, other)
    assert [p["name"] for p in Store(other / backup.DB_NAME).people()] == ["Someone else"]   # untouched
    backup.unpack(out, other, force=True)
    assert len(Store(other / backup.DB_NAME).people()) == 2
    aside = [p for p in other.iterdir() if p.name.startswith("replaced-")]
    con = sqlite3.connect(str(aside[0] / backup.DB_NAME))                      # moved aside, not deleted
    assert con.execute("SELECT name FROM people").fetchone()[0] == "Someone else"


def test_a_changed_file_inside_fails_the_check(tmp_path):
    data, _ = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "", env=ENV)
    work = tmp_path / "work"
    with tarfile.open(out) as t:
        t.extractall(work, filter="data")
    (work / "data" / "hosts" / "clark" / "happy.webp").write_bytes(b"swapped")
    fake = tmp_path / "flavr-promo-fake.tar.gz"
    with tarfile.open(fake, "w:gz") as t:
        for p in sorted(work.rglob("*")):
            if p.is_file():
                t.add(p, arcname=p.relative_to(work).as_posix())
    with pytest.raises(BackupError, match="missing or changed"):
        backup.verify(fake)


def test_prune_keeps_the_newest(tmp_path):
    for day in range(1, 6):
        (tmp_path / f"flavr-promo-2026-12-0{day}-040000.fpb").write_bytes(b"x")
    (tmp_path / "holiday-photos.zip").write_bytes(b"x")                        # not ours: never touched
    assert backup.prune(tmp_path, 2) == ["flavr-promo-2026-12-03-040000.fpb", "flavr-promo-2026-12-02-040000.fpb",
                                         "flavr-promo-2026-12-01-040000.fpb"]
    assert [r["name"] for r in backup.listing(tmp_path)] == ["flavr-promo-2026-12-05-040000.fpb",
                                                            "flavr-promo-2026-12-04-040000.fpb"]
    assert (tmp_path / "holiday-photos.zip").exists()


async def test_nightly_run_records_the_result_and_prunes(tmp_path):
    data, s = data_folder(tmp_path)
    told = []

    async def notify(text):
        told.append(text)

    clock = [1_800_000_000.0]
    b = Backups(s, data, tmp_path / "out", "pw", keep=2, hour=4, notify=notify, clock=lambda: clock[0])
    for _ in range(3):
        r = await b.run_once()
        clock[0] += 86400
    assert r["ok"] and r["counts"]["people"] == 2 and told == []
    assert len(backup.listing(tmp_path / "out")) == 2
    assert b.last()["file"] == r["file"] and b.last_good() == r["at"]


async def test_failed_backup_tells_the_owner_and_keeps_the_last_good_time(tmp_path):
    data, s = data_folder(tmp_path)
    told = []

    async def notify(text):
        told.append(text)

    b = Backups(s, data, tmp_path / "out", "pw", notify=notify, clock=lambda: 1000.0)
    assert (await b.run_once())["ok"]
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the backup folder should be")              # e.g. the share isn't mounted
    b.out_dir, b.clock = blocker, (lambda: 2000.0)
    r = await b.run_once()
    assert not r["ok"] and "backup folder" in r["error"]
    assert len(told) == 1 and "backup failed" in told[0]
    assert b.last_good() == 1000.0 and b.last()["ok"] is False


def test_next_run_is_the_next_backup_hour(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/New_York")
    b = Backups(Store(":memory:"), tmp_path, tmp_path, hour=4, tz="America/New_York")
    before = datetime(2026, 12, 3, 1, 30, tzinfo=tz).timestamp()
    after = datetime(2026, 12, 3, 4, 0, tzinfo=tz).timestamp()
    assert datetime.fromtimestamp(b.next_run(before), tz) == datetime(2026, 12, 3, 4, 0, tzinfo=tz)
    assert datetime.fromtimestamp(b.next_run(after), tz) == datetime(2026, 12, 4, 4, 0, tzinfo=tz)


async def test_overdue_backup_runs_soon_after_start(tmp_path, monkeypatch):
    data, s = data_folder(tmp_path)
    b = Backups(s, data, tmp_path / "out", "", clock=lambda: 1_800_000_000.0)
    slept = []

    async def fake_sleep(sec):
        slept.append(sec)
        if len(slept) > 1:
            raise asyncio.CancelledError            # stop the loop at the wait for the next night

    monkeypatch.setattr(backup.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await b.run()
    assert slept[0] == backup.START_DELAY and b.last()["ok"]


def test_command_line_pack_verify_unpack(tmp_path, monkeypatch, capsys):
    data, _ = data_folder(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("BACKUP_PASSPHRASE", "pw")
    monkeypatch.setenv("DISCORD_TOKEN", "tok-secret")
    assert backup.main(["pack"]) == 0
    assert "2 people, 1 channels, 1 streams" in capsys.readouterr().out
    f = backup.listing(tmp_path / "out")[0]["path"]
    assert backup.main(["verify", str(f)]) == 0
    assert backup.main(["list"]) == 0 and f.name in capsys.readouterr().out
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "fresh"))
    assert backup.main(["unpack", str(f)]) == 0
    assert "restored-settings.env" in capsys.readouterr().out
    assert backup.main(["unpack", str(f)]) == 1                               # second time: already has a database
    assert "already has a database" in capsys.readouterr().err
    monkeypatch.setenv("BACKUP_PASSPHRASE", "nope")
    assert backup.main(["verify", str(f)]) == 1


def test_restored_settings_file_is_not_packed_again(tmp_path):
    data, _ = data_folder(tmp_path)
    (data / "restored-settings.env").write_text("DISCORD_TOKEN=tok-secret\n")   # left behind after a move
    out = backup.pack(data, tmp_path / "out", "", env=ENV)
    assert not any("restored-settings" in n for n in names(out))
    assert b"tok-secret" not in out.read_bytes()


async def test_backup_page_shows_status_and_packs(tmp_path):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    data, s = data_folder(tmp_path)
    b = Backups(s, data, tmp_path / "out", "", clock=lambda: 1_800_000_000.0)
    assert "No backup yet" in backup_page.page(b) and "Not locked" in backup_page.page(b)
    app = web.Application()
    backup_page.add_routes(app, b)
    async with TestClient(TestServer(app)) as client:
        r = await client.post("/settings/backup", data={"action": "pack"})
        html = await r.text()
    assert "Packed up and checked" in html and "Last backup worked" in html and "2 people" in html
    assert "flavr-promo-" in html
    b.passphrase = "pw"
    page = backup_page.page(b)
    assert "Locked with your passphrase" in page and "pw" not in page.split("Locked with your passphrase")[1][:40]


# ── download, upload and restore from the page ───────────────────────────

def test_safe_name_only_lets_pack_up_names_through():
    assert backup.safe_name("flavr-promo-2026-12-03-040000.fpb") == "flavr-promo-2026-12-03-040000.fpb"
    for bad in ("../flavr-promo-x.fpb", "flavr-promo-/../../etc/passwd.tar.gz", "flavr_promo.db", "", None,
                "flavr-promo-a\\b.fpb", "flavr-promo-x.zip"):
        assert backup.safe_name(bad) == ""


def test_upload_name_goes_by_the_first_bytes():
    assert backup.upload_name(b"FPB1....", "flavr-promo-2026-01-01-000000.fpb") == "flavr-promo-2026-01-01-000000.fpb"
    # a renamed download ("backup (1).fpb"), or an ending that doesn't match what the file is
    assert backup.upload_name(b"FPB1....", "backup (1).fpb", now=0).startswith("flavr-promo-uploaded-")
    assert backup.upload_name(b"\x1f\x8b...", "flavr-promo-x.fpb", now=0).endswith(".tar.gz")
    assert backup.upload_name(b"PK\x03\x04", "flavr-promo-x.fpb") == ""


def test_restore_at_start_up_swaps_the_data_and_keeps_the_old(tmp_path):
    data, s = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "pw", env=ENV)
    s.add_person("Later Person", "friends")             # added after the pack-up: must be gone after
    assert backup.restore_pending(data, tmp_path / "out", "pw") is None      # no note: nothing happens
    backup.ask_restore(data, out.name)
    assert backup.restore_waiting(data)
    res = backup.restore_pending(data, tmp_path / "out", "pw")
    assert res["ok"] and res["file"] == out.name and res["counts"]["people"] == 2
    assert not backup.restore_waiting(data)
    assert backup.restore_result(data)["ok"]
    s2 = Store(data / backup.DB_NAME)
    assert "Later Person" not in [p["name"] for p in s2.people()]
    aside = Path(res["aside"])
    assert aside.name.startswith("replaced-") and (aside / backup.DB_NAME).is_file()
    # neither the moved-aside data nor the restore notes go into the next pack-up
    again = names(backup.pack(data, tmp_path / "out2", "pw", env=ENV), "pw")
    assert not any("replaced-" in n or "restore-" in n for n in again)


def test_failed_restore_changes_nothing_and_is_not_tried_again(tmp_path):
    data, s = data_folder(tmp_path)
    out = backup.pack(data, tmp_path / "out", "pw", env=ENV)
    before = (data / backup.DB_NAME).read_bytes()
    backup.ask_restore(data, out.name)
    res = backup.restore_pending(data, tmp_path / "out", "wrong")
    assert not res["ok"] and res["error"]
    assert (data / backup.DB_NAME).read_bytes() == before and not list(data.glob("replaced-*"))
    assert backup.restore_pending(data, tmp_path / "out", "pw") is None      # the note is gone
    assert "didn't happen" in backup_page.page(Backups(s, data, tmp_path / "out", "pw"))


async def test_page_download_upload_and_restore(tmp_path):
    from aiohttp import FormData, web
    from aiohttp.test_utils import TestClient, TestServer
    data, s = data_folder(tmp_path)
    made = backup.pack(data, tmp_path / "made", "pw", env=ENV)
    b = Backups(s, data, tmp_path / "out", "pw", clock=lambda: 1_800_000_000.0)
    stopped = []

    async def restart():
        stopped.append(True)
    b.restart = restart
    app = web.Application(client_max_size=1024)         # uploads must not depend on the form limit
    backup_page.add_routes(app, b)
    async with TestClient(TestServer(app)) as client:
        # upload: kept under its own name after the check
        form = FormData()
        form.add_field("file", made.read_bytes(), filename=made.name)
        html = await (await client.post("/settings/backup/upload", data=form)).text()
        assert "Uploaded and checked" in html and (tmp_path / "out" / made.name).is_file()
        # a second copy, junk and a file locked with another passphrase are not kept
        for body, fname, say in ((made.read_bytes(), made.name, "already"), (b"hello there", "x.fpb", "isn&#x27;t a FlaVR Promo backup"),
                                 (backup.pack(data, tmp_path / "other", "other-pw", env=ENV, now=1_700_000_000).read_bytes(),
                                  "flavr-promo-other.fpb", "wasn&#x27;t kept")):
            form = FormData()
            form.add_field("file", body, filename=fname)
            html = await (await client.post("/settings/backup/upload", data=form)).text()
            assert say in html, html[-600:]
        assert [p.name for p in (tmp_path / "out").iterdir()] == [made.name]     # no left-over upload files
        # download: the same bytes; names that aren't pack-ups are not served
        r = await client.get(f"/settings/backup/file/{made.name}")
        assert r.status == 200 and await r.read() == made.read_bytes()
        assert "attachment" in r.headers["Content-Disposition"]
        assert (await client.get("/settings/backup/file/flavr_promo.db")).status == 404
        assert (await client.get("/settings/backup/file/..%2Fdata%2Fflavr_promo.db")).status == 404
        # restore: needs the tick; then the note is left and the bot is told to stop
        html = await (await client.post("/settings/backup", data={"action": "restore", "file": made.name})).text()
        assert "tick the box" in html and not (data / backup.RESTORE_MARK).exists()
        html = await (await client.post("/settings/backup", data={"action": "restore", "file": made.name, "sure": "1"})).text()
        assert "Restoring" in html and (data / backup.RESTORE_MARK).is_file()
        await asyncio.sleep(1.2)
        assert stopped == [True]
