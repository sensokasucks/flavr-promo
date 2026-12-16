"""The website's channel numbers (Sen 2026-12-16; flavrpromo/counts.py, platforms/twitch.py follower_total,
platforms/youtube.py subscriber_counts, store.stream_totals, sitelink.build_snapshot "counts").
No network: Twitch and YouTube are stand-ins that count their calls."""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from flavrpromo import counts
from flavrpromo.sitelink import build_snapshot
from test_clips import twitch_account
from test_sitelink import world

# Wednesday 2026-12-16 12:00 New York time
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()
HOUR, DAY = 3600, 86400


class FakeTwitch:
    ready = True

    def __init__(self, totals, fail=()):
        self.totals, self.fail, self.calls = totals, set(fail), []

    async def follower_total(self, platform_id):
        self.calls.append(platform_id)
        if platform_id in self.fail:
            raise RuntimeError("HTTP 500")
        return self.totals.get(platform_id, 0)


class FakeYouTube:
    ready = True

    def __init__(self, subs, fail=False):
        self.subs, self.fail, self.calls = subs, fail, []

    async def subscriber_counts(self, ids):
        self.calls.append(list(ids))
        if self.fail:
            raise RuntimeError("HTTP 403 quota")
        return {i: self.subs[i] for i in ids if i in self.subs}


def youtube_account(s, pid, handle, channel_id):
    s.add_account(pid, "youtube", handle)
    acc = next(a for a in s.accounts("youtube") if a["handle"] == handle)
    s.set_account_info(acc["id"], platform_id=channel_id)


def test_followers_and_subscribers_reach_the_push():
    s, mochi, kuro = world()
    twitch_account(s, mochi, "mochitv", "111")
    twitch_account(s, mochi, "mochi_alt", "222")          # two Twitch channels add up
    youtube_account(s, mochi, "@mochiyt", "UCmochi")
    youtube_account(s, kuro, "@kuroyt", "UCkuro")         # hides the number: None, not 0
    tw, yt = FakeTwitch({"111": 1200, "222": 34}), FakeYouTube({"UCmochi": 5600, "UCkuro": None})
    assert asyncio.run(counts.refresh(s, tw, yt, NOW)) == 1
    assert sorted(tw.calls) == ["111", "222"] and sorted(yt.calls[0]) == ["UCkuro", "UCmochi"] and len(yt.calls) == 1   # one YouTube call for both
    snap = build_snapshot(s, tz="America/New_York", now=NOW)
    t = {t["name"]: t for t in snap["talents"]}
    c = t["Mochi"]["counts"]
    assert c["twitch_followers"] == 1234 and c["youtube_subs"] == 5600 and c["checked"] == int(NOW)
    assert c["minutes"] == {"week": 0, "month": 0, "year": 0, "all": 0}
    assert t["Kuro"]["counts"] is None                      # nothing to show for Kuro


def test_a_failed_call_keeps_the_old_number_and_paused_people_are_not_asked():
    s, mochi, kuro = world()
    twitch_account(s, mochi, "mochitv", "111")
    youtube_account(s, mochi, "@mochiyt", "UCmochi")
    asyncio.run(counts.refresh(s, FakeTwitch({"111": 50}), FakeYouTube({"UCmochi": 70}), NOW))
    asyncio.run(counts.refresh(s, FakeTwitch({}, fail={"111"}), FakeYouTube({}, fail=True), NOW + 6 * HOUR))
    c = counts.for_site(s, NOW + 6 * HOUR)[mochi]
    assert c["twitch_followers"] == 50 and c["youtube_subs"] == 70
    tw = FakeTwitch({"111": 60})
    asyncio.run(counts.refresh(s, tw, None, NOW + 12 * HOUR, skip={mochi}))
    assert tw.calls == [] and mochi not in counts.for_site(s, NOW + 12 * HOUR)


def test_stream_minutes_per_week_month_year_and_ever():
    s, mochi, _kuro = world()
    starts = counts.period_starts(NOW, "America/New_York")
    ny = ZoneInfo("America/New_York")
    assert datetime.fromtimestamp(starts["week"], ny).strftime("%a %d %H") == "Sun 13 00"
    assert datetime.fromtimestamp(starts["month"], ny).day == 1
    # Monday this week: 2 h; Dec 2: 1 h (this month, not this week); last year: 3 h; running now: 30 min so far
    for start, length in ((NOW - 2 * DAY, 2 * HOUR), (NOW - 14 * DAY, HOUR), (NOW - 400 * DAY, 3 * HOUR)):
        sid = s.start_session(mochi, start)
        s.update_session(sid, ended_at=start + length, last_seen=start + length)
    live = s.start_session(mochi, NOW - 1800)
    s.update_session(live, last_seen=NOW - 60)
    c = counts.for_site(s, NOW, "America/New_York")[mochi]
    assert c["streams"] == {"week": 2, "month": 3, "year": 3, "all": 4}
    assert c["minutes"] == {"week": 120 + 29, "month": 180 + 29, "year": 180 + 29, "all": 360 + 29}
    assert c["twitch_followers"] is None and c["checked"] == 0
