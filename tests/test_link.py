"""The link between the Data and Discord containers (flavrpromo/link.py): events, state, jobs, health."""
import asyncio
import time

import pytest

from flavrpromo import config, link
from flavrpromo.link import Dispatcher, EventWriter, JobWorker, Jobs, LinkError, RemoteWatcher
from flavrpromo.store import Store
from flavrpromo.watcher import RESTART_GRACE, Watcher


class FakeChecker:
    """A platform client that says whoever is in ``now`` is live (the same idea as tests/test_watcher.py)."""
    ready = True

    def __init__(self):
        self.now, self.upcoming, self.search_every = {}, {}, 0.0

    async def resolve(self, handles):
        return {h: {"platform_id": h.lower(), "display": h, "avatar": ""} for h in handles}

    async def live(self, accounts):
        return {k: v for k, v in self.now.items() if k in {a["platform_id"] for a in accounts}}

    async def schedule(self, platform_id):
        return []


def live(title="Hi", started=9_900.0):
    return {"title": title, "url": "u", "thumb": "t", "viewers": 5, "started_at": started}


class Halves:
    """Both containers on one database file: the Data side (a real Watcher writing events) and the
    Discord side (a Dispatcher calling a pretend bot that records what it was asked to do)."""

    def __init__(self, tmp_path):
        self.clock = {"t": 10_000.0}
        now = lambda: self.clock["t"]                                   # noqa: E731
        path = tmp_path / "flavr_promo.db"
        self.data = Store(path, home_server=1)                          # the Data container's connection
        lulu = self.data.add_person("Lulu", "flavr")
        self.data.add_account(lulu, "twitch", "lulu")
        sen = self.data.add_person("Sen", "flavr", is_owner=True)
        self.data.add_account(sen, "twitch", "sen")
        self.checker = FakeChecker()
        self.watcher = Watcher(self.data, {"twitch": self.checker}, {}, clock=now)
        ev = EventWriter(self.data, clock=now)
        self.watcher.on_start, self.watcher.on_change = ev.on_start, ev.on_change
        self.watcher.on_end, self.watcher.on_scheduled = ev.on_end, ev.on_scheduled
        self.discord = Store(path, home_server=1)                       # the Discord container's own connection
        self.calls = []

        async def on_start(person, session, live_on):
            self.calls.append(("start", person["name"], sorted(live_on)))
            return "55", "99"

        async def on_change(person, session, live_on):
            self.calls.append(("change", person["name"], session["title"], session["post_message"]))

        async def on_end(person, session):
            self.calls.append(("end", person["name"], session["post_message"]))

        async def on_scheduled(person, item):
            self.calls.append(("scheduled", person["name"], item["title"]))

        self.dispatcher = Dispatcher(self.discord, on_start, on_change, on_end, on_scheduled, clock=now)

    async def check(self):
        await self.watcher.check("twitch")
        link.snapshot(self.data, self.watcher)


async def test_go_live_travels_from_the_data_side_to_the_discord_side(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live()}
    await h.check()
    assert h.calls == []                                     # the Data side posted nothing itself
    assert [e["kind"] for e in h.discord.outbox_next()] == ["start"]
    assert await h.dispatcher.once() == 1
    assert h.calls == [("start", "Lulu", ["twitch"])]
    sid = h.data.open_session(1)["id"]
    assert h.data.session(sid)["post_message"] == "99"       # where it was posted, saved by the Discord side
    assert h.discord.outbox_next() == []

    h.checker.now = {"lulu": live(title="New title")}
    h.clock["t"] += 120
    await h.check()
    await h.dispatcher.once()
    # the change event was written by the Data side, which never knew the post id: the Discord side fills it in
    assert h.calls[-1] == ("change", "Lulu", "New title", "99")

    h.checker.now = {}
    h.clock["t"] += RESTART_GRACE + 60
    await h.check()
    h.clock["t"] += 60
    await h.check()
    await h.dispatcher.once()
    assert h.calls[-1] == ("end", "Lulu", "99")


async def test_a_card_is_posted_before_its_edit_even_when_both_wait(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live()}
    await h.check()
    h.checker.now = {"lulu": live(title="Second")}
    h.clock["t"] += 120
    await h.check()                                          # two events waiting: the Discord side was busy
    assert await h.dispatcher.once() == 2
    assert [c[0] for c in h.calls] == ["start", "change"] and h.calls[1][3] == "99"


async def test_a_stream_that_ended_while_discord_was_off_is_not_announced_late(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live()}
    await h.check()
    h.checker.now = {}
    h.clock["t"] += RESTART_GRACE + 60
    await h.check()
    h.clock["t"] += 60
    await h.check()                                          # started and ended; the Discord container is off
    h.clock["t"] += 3600
    await h.dispatcher.once()                                # ... and comes back an hour later
    assert [c[0] for c in h.calls] == ["end"]                # no late "is live" card
    assert h.discord.outbox_next() == []


async def test_a_stream_still_live_is_announced_when_discord_returns(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live()}
    await h.check()
    h.clock["t"] += 3600                                     # an hour's outage, the stream is still on
    await h.dispatcher.once()
    assert [c[0] for c in h.calls] == ["start"]


async def test_one_failing_event_does_not_block_the_rest(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live(), "sen": live()}
    await h.check()
    real = h.dispatcher.on_start

    async def flaky(person, session, live_on):
        if person["name"] == "Lulu":
            raise RuntimeError("Discord said no")
        return await real(person, session, live_on)

    h.dispatcher.on_start = flaky
    assert await h.dispatcher.once() == 2
    assert h.calls == [("start", "Sen", ["twitch"])] and h.discord.outbox_next() == []


async def test_event_for_a_removed_person_is_skipped(tmp_path):
    h = Halves(tmp_path)
    h.checker.now = {"lulu": live()}
    await h.check()
    h.discord.remove_person("Lulu")                          # /friend remove before the event was handled
    assert await h.dispatcher.handle(h.discord.outbox_next()[0]) == "skipped: that stream is gone"


async def test_new_scheduled_stream_reaches_the_calendar(tmp_path):
    h = Halves(tmp_path)
    await h.watcher._save_scheduled(1, "twitch", [{"key": "a", "at": 20_000.0, "title": "Karaoke"}])
    await h.dispatcher.once()
    assert h.calls == [("scheduled", "Lulu", "Karaoke")]


async def test_remote_watcher_answers_from_what_the_data_side_wrote(tmp_path):
    h = Halves(tmp_path)
    now = lambda: h.clock["t"]                                           # noqa: E731
    remote = RemoteWatcher(h.discord, {"twitch": FakeChecker()}, Jobs(h.discord, clock=now), clock=now)
    lulu, sen = h.discord.person("Lulu"), h.discord.person("Sen")
    assert remote.live_on(lulu) == {} and remote.owner_live() is None    # nothing heard from the Data side yet
    assert remote.status()["data"] == {"alive": False, "age": None}
    h.data.put("data_heartbeat", h.clock["t"])
    h.checker.now = {"lulu": live(title="On air")}
    await h.check()
    remote._snap_at = 0.0
    lulu = h.discord.person("Lulu")                                      # its channel id was looked up by the check
    assert remote.live_on(lulu)["twitch"]["title"] == "On air"
    assert remote.live_on(lulu) == h.watcher.live_on(lulu)               # the same answer as the real watcher
    assert remote.owner_live() is False                                  # Sen was checked and isn't live
    st = remote.status()
    assert st["data"]["alive"] and st["platforms"]["twitch"]["last_check"] == h.clock["t"]
    # the Data container stops: after a while nobody counts as live, and "is the owner live" is unknown
    h.clock["t"] += 1200
    remote._snap_at = 0.0
    assert remote.live_on(lulu) == {} and remote.owner_live() is None
    assert remote.status()["data"]["alive"] is False
    with pytest.raises(LinkError):
        await remote.check("twitch")


async def test_schedule_reads_youtube_waiting_rooms_from_the_snapshot(tmp_path):
    h = Halves(tmp_path)
    yt_data = FakeChecker()
    yt_data.upcoming = {"lulu-yt": [{"at": 99_000.0, "title": "Premiere"}]}
    h.watcher.checkers["youtube"] = yt_data
    h.data.add_account(1, "youtube", "lulu-yt")
    h.data.set_account_info(h.data.accounts("youtube")[0]["id"], "lulu-yt")
    link.snapshot(h.data, h.watcher)
    remote = RemoteWatcher(h.discord, {"twitch": FakeChecker(), "youtube": FakeChecker()}, Jobs(h.discord),
                           clock=lambda: h.clock["t"])
    assert [i["title"] for i in await remote.schedule(h.discord.person("Lulu"))] == ["Premiere"]


async def test_backfill_job_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(link, "JOB_POLL", 0.01)
    h = Halves(tmp_path)
    asked = []

    async def backfill(start, end, everyone=False):
        asked.append((start, end, everyone))
        return 3

    worker = asyncio.create_task(JobWorker(h.data, {"backfill": backfill}).run())
    try:
        remote = RemoteWatcher(h.discord, {}, Jobs(h.discord))
        assert await remote.backfill(1.0, 2.0, everyone=True) == 3
        assert asked == [(1.0, 2.0, True)]
    finally:
        worker.cancel()


async def test_job_failure_and_no_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(link, "JOB_POLL", 0.01)
    h = Halves(tmp_path)
    jobs = Jobs(h.discord)

    async def boom(**kw):
        raise ValueError("Twitch is down")

    worker = JobWorker(h.data, {"backfill": boom})
    call = asyncio.create_task(jobs.call("backfill", {"start": 1}, timeout=5))
    await asyncio.sleep(0.02)
    assert await worker.once() is True
    with pytest.raises(LinkError, match="Twitch is down"):
        await call
    call = asyncio.create_task(jobs.call("something-new", {}, timeout=5))
    await asyncio.sleep(0.02)
    await worker.once()
    with pytest.raises(LinkError, match="different versions"):
        await call
    with pytest.raises(LinkError, match="didn't answer"):          # nobody is working the jobs
        await jobs.call("backfill", {}, timeout=0.03)
    assert h.data.job_claim() is None                              # the unanswered ask was withdrawn


def test_jobs_left_running_by_a_dead_container_are_failed(tmp_path):
    s = Store(tmp_path / "x.db")
    jid = s.job_put("backfill", {}, now=100.0)
    assert s.job_claim()["id"] == jid
    s.job_clean(before=0, stuck_before=200.0)
    assert s.job_get(jid)["state"] == "failed"
    s.job_clean(before=300.0)
    assert s.job_get(jid) is None


async def test_run_checks_rereads_the_youtube_setting_and_writes_the_state(tmp_path, monkeypatch):
    h = Halves(tmp_path)
    yt = FakeChecker()
    h.watcher.checkers["youtube"] = yt
    h.discord.put("youtube_deep_check", "daily")                   # /setup youtube-check on the Discord side

    async def stop(sec):
        raise asyncio.CancelledError

    monkeypatch.setattr(link.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await link.run_checks(h.data, h.watcher, "youtube")
    assert yt.search_every == 24 * 3600.0
    assert h.discord.get("watcher_state")["last_check"]["youtube"] == h.clock["t"]


def test_both_containers_can_write_the_same_database(tmp_path):
    a, b = Store(tmp_path / "x.db", home_server=1), Store(tmp_path / "x.db", home_server=1)
    assert a._db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    for i in range(50):
        a.put(f"a{i}", i)
        b.put(f"b{i}", i)
        b.outbox_put("start", {"n": i})
    assert a.get("b49") == 49 and b.get("a49") == 49 and len(a.outbox_next(100)) == 50


def test_health_check_follows_the_heartbeat(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert link.main(["health"]) == 1                              # no database yet
    s = Store(tmp_path / "flavr_promo.db")
    assert link.main(["health"]) == 1                              # a database, but no mark yet
    s.put("data_heartbeat", time.time())
    assert link.main(["health"]) == 0
    s.put("data_heartbeat", time.time() - link.DATA_GONE - 5)
    assert link.main(["health"]) == 1
    assert link.main([]) == 2


async def test_discord_side_waits_for_the_data_side(tmp_path, monkeypatch):
    slept = []

    async def nap(sec):
        slept.append(sec)

    monkeypatch.setattr(link.asyncio, "sleep", nap)
    assert await link.wait_for_data(tmp_path / "flavr_promo.db", patience=20) is False     # gives up, starts anyway
    assert sum(slept) == 20
    Store(tmp_path / "flavr_promo.db").put("data_heartbeat", time.time())
    assert await link.wait_for_data(tmp_path / "flavr_promo.db", patience=20) is True


async def test_heartbeat_marks(tmp_path, monkeypatch):
    s = Store(tmp_path / "x.db")

    async def stop(sec):
        raise asyncio.CancelledError

    monkeypatch.setattr(link.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await link.heartbeat(s, clock=lambda: 123.0)
    assert s.get("data_heartbeat") == 123.0


def test_role_setting():
    assert config.load({}).role == "all"
    assert config.load({"PROMO_ROLE": "Data"}).role == "data"
    assert config.load({"PROMO_ROLE": "nonsense"}).role == "all"
    assert config.problems(config.load({"PROMO_ROLE": "data"})) == []            # no Discord token needed there
    assert len(config.problems(config.load({"PROMO_ROLE": "discord"}))) == 2


def test_stack_file_runs_both_roles_from_one_image():
    yaml = pytest.importorskip("yaml")
    from pathlib import Path
    stack = yaml.safe_load((Path(__file__).parent.parent / "docker-compose.yml").read_text())["services"]
    data, bot = stack["flavr-promo-data"], stack["flavr-promo"]
    assert data["environment"]["PROMO_ROLE"] == "data" and bot["environment"]["PROMO_ROLE"] == "discord"
    assert data["image"] == bot["image"]
    assert "DISCORD_TOKEN" not in data["environment"]                           # the Data side never gets the bot token
    assert "flavr-promo-data:/data" in data["volumes"] and "flavr-promo-data:/data" in bot["volumes"]
    assert bot["depends_on"]["flavr-promo-data"]["condition"] == "service_healthy"


async def test_data_side_lets_go_for_a_restore_and_waits_it_out(tmp_path):
    """The Backups page's Restore with two containers: the Data side's look-out ends when the note
    appears, and its start-up waits until the Discord side has unpacked."""
    import json
    from flavrpromo import backup
    data = tmp_path / "data"
    data.mkdir()
    watch = asyncio.create_task(link.restore_watch(data, every=0.01))
    await asyncio.sleep(0.05)
    assert not watch.done()
    backup.ask_restore(data, "flavr-promo-x.fpb")
    await asyncio.wait_for(watch, 1)
    wait = asyncio.create_task(link.wait_for_restore(data, every=0.01))
    await asyncio.sleep(0.05)
    assert not wait.done()
    (data / backup.RESTORE_MARK).rename(data / backup.RESTORE_RUNNING)      # the unpack is going on
    await asyncio.sleep(0.05)
    assert not wait.done()
    (data / backup.RESTORE_RUNNING).unlink()
    await asyncio.wait_for(wait, 1)
    # a restore it slept through: the result's time changed
    watch = asyncio.create_task(link.restore_watch(data, every=0.01))
    await asyncio.sleep(0.03)
    (data / backup.RESTORE_RESULT).write_text(json.dumps({"ok": True, "at": 5}))
    await asyncio.wait_for(watch, 1)
