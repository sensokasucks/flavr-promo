"""The website's "Top clips this week" (Sen 2026-12-16; flavrpromo/clips.py, platforms/twitch.py top_clips,
sitelink.build_snapshot "clips"). No network: Twitch is a stand-in that counts its calls."""

import asyncio

from flavrpromo import clips
from flavrpromo.sitelink import AutoPictures, auto_in_use, build_snapshot
from test_sitelink import world

NOW = 1796300000.0
DAY = 86400


class FakeTwitch:
    ready = True

    def __init__(self, by_channel, fail=()):
        self.by_channel, self.fail, self.calls = by_channel, set(fail), []

    async def top_clips(self, platform_id, since, until, first=20):
        self.calls.append((platform_id, since, until, first))
        if platform_id in self.fail:
            raise RuntimeError("HTTP 500")
        return list(self.by_channel.get(platform_id, []))


def clip(n, views, at=NOW - DAY):
    return {"clip_id": str(n), "url": f"https://clips.twitch.tv/Clip{n}", "title": f"Clip {n}", "views": views,
            "at": at, "length": 30.5, "thumb": f"https://clips-media-assets2.twitch.tv/{n}-preview-480x272.jpg",
            "by": "fan"}


def twitch_account(s, pid, handle, platform_id):
    s.add_account(pid, "twitch", handle)
    acc = next(a for a in s.accounts("twitch") if a["handle"] == handle)
    s.set_account_info(acc["id"], platform_id=platform_id)


def test_top_clips_go_to_the_website_with_our_own_pictures(tmp_path):
    s, mochi, _kuro = world()
    twitch_account(s, mochi, "mochitv", "111")
    twitch_account(s, mochi, "mochi_alt", "222")       # two channels: the best of both
    tw = FakeTwitch({"111": [clip(n, 10 * n) for n in range(1, 6)], "222": [clip(9, 500), clip(1, 10)]})
    assert asyncio.run(clips.refresh(s, tw, NOW)) == 1
    assert len(tw.calls) == 2 and tw.calls[0][1] == NOW - 7 * DAY
    kept = clips.for_site(s, NOW)[mochi]
    assert [c["title"] for c in kept] == ["Clip 9", "Clip 5", "Clip 4", "Clip 3", "Clip 2", "Clip 1"]
    assert kept[0]["length"] == 30
    # the push: thumbnails only once the automatic picture file is here
    auto = AutoPictures(tmp_path)
    snap = build_snapshot(s, tz="UTC", now=NOW, auto=auto)
    m = next(t for t in snap["talents"] if t["name"] == "Mochi")
    assert len(m["clips"]) == 6 and m["clips"][0]["thumb"] == "" and auto.wanted
    for name in list(auto.wanted):
        auto.save(name, b"\x89PNG\r\n\x1a\n...")
    snap = build_snapshot(s, tz="UTC", now=NOW, auto=auto)
    m = next(t for t in snap["talents"] if t["name"] == "Mochi")
    assert m["clips"][0]["thumb"].endswith(".webp") and auto_in_use(snap)[m["clips"][0]["thumb"]] == "thumb"
    # a week later the old clips are gone from the push, even before the next refresh
    assert clips.for_site(s, NOW + 8 * DAY) == {}


def test_a_failed_call_keeps_what_was_there():
    s, mochi, _kuro = world()
    twitch_account(s, mochi, "mochitv", "111")
    asyncio.run(clips.refresh(s, FakeTwitch({"111": [clip(1, 5)]}), NOW))
    asyncio.run(clips.refresh(s, FakeTwitch({}, fail={"111"}), NOW + 3600))
    assert [c["title"] for c in clips.for_site(s, NOW + 3600)[mochi]] == ["Clip 1"]
    asyncio.run(clips.refresh(s, FakeTwitch({"111": []}), NOW + 7200))       # answered with none: none
    assert clips.for_site(s, NOW + 7200) == {}
