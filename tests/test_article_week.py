"""The article editor keeps a draft and its pictures on the SAME week (owner 2026-12-13: a "Last week"
article whose opener card said "Nov 22 – 28" while its cover said "Dec 6 – 12"), plus what the code
review of flavrpromo/article_editor.py that came with it found: saves of one draft run one at a time,
"Regen every calendar section" gives the host lines the new numbers, and two small crashes."""

import asyncio

from flavrpromo import article_editor, groups, host_picker, hosts, kobold, tall_page
from flavrpromo.calendar_post import CalendarPoster
from flavrpromo.render import ImageCache

from test_hosts import FakeDiscord, ts, world
from test_settings_round2 import Shooter, _client

DAY = 86400.0


def _poster(tmp_path):
    """A poster whose clock the test can move: ``poster.now[0]`` (starts Friday 2026-11-20 10:05)."""
    store = world()
    groups.init(store)
    now = [ts(2026, 11, 20, 10, 5)]
    p = CalendarPoster(store, FakeDiscord(), ImageCache(tmp_path), None, clock=lambda: now[0])
    p.shooter, p.kobold, p.now = Shooter(), None, now
    store.put("hosts_only", "colette")
    return p


async def test_a_draft_of_an_earlier_week_is_replaced_by_one_for_the_week_shown_now(tmp_path):
    hosts.init(tmp_path / "pics")
    poster = _poster(tmp_path)
    try:
        async with _client(poster, article_editor.add_routes, tall_page.add_routes) as c:
            url = "/settings/article?group=flavr&which=week-1"
            page = await (await c.get(url)).text()
            dkey = article_editor.draft_key("flavr", "week-1")
            old = poster.store.get(dkey)
            assert old["week_of"] == "2026-11-08" and old["facts"]["range"] == "Nov 8 – 14"
            assert "This article covers <b>Nov 8 – 14</b>" in page

            async def act(action, **extra):
                data = {"d": dkey, "action": action, **{f"on_{s['id']}": "1" for s in old["sections"]}, **extra}
                r = await c.post("/settings/article", data=data, allow_redirects=False)
                assert r.status == 303
                return poster.store.get(dkey)

            # the owner's look choices and a text section, then two weeks pass
            p = await act("add_text", host="colette", cover_figure="pointing", day_layout="timeline")
            assert p["texts"] and p["day_layout"] == "timeline"
            p = await act("add_tall")
            tid = next(iter(p["talls"]))
            poster.now[0] += 14 * DAY
            assert article_editor.is_stale(poster, p)
            # a save from the page that was still open changes nothing and goes back to the editor page ...
            r = await c.post("/settings/article", data={"d": dkey, "action": "regen:intro"}, allow_redirects=False)
            assert r.status == 303 and poster.store.get(dkey) == p
            # ... the old week's tall builder too ...
            r = await c.get(f"/settings/tall?d={dkey}&t={tid}", allow_redirects=False)
            assert r.status == 303 and r.headers["Location"].startswith("/settings/article?group=flavr")
            # ... and the editor page starts the new week's draft: same host and look, the old week's parts gone
            page = await (await c.get(url)).text()
            new = poster.store.get(dkey)
            assert new["week_of"] == "2026-11-22" and new["facts"]["range"] == "Nov 22 – 28"
            assert "was for Nov 8 – 14" in page and "This article covers <b>Nov 22 – 28</b>" in page
            assert new["host"] == "colette" and new["cover_figure"] == "pointing" and new["day_layout"] == "timeline"
            assert not new["texts"] and not new.get("talls") and not article_editor.is_stale(poster, new)
            # the opener card and the cover now show the same dates
            await c.get(f"/settings/article/picture?d={dkey}&sec=intro")
            card = poster.shooter.docs[-1]
            await c.get(f"/settings/article/cover?d={dkey}")
            assert "Nov 22 – 28" in card and "Nov 22 – 28" in poster.shooter.docs[-1]
            # opened again in the same week: left alone
            await c.get(url)
            assert poster.store.get(dkey) == new

            # a draft from before "week_of" existed: told apart by the dates in its facts
            legacy = dict(new)
            legacy.pop("week_of")
            poster.store.put(dkey, legacy)
            await c.get(url)
            assert poster.store.get(dkey)["week_of"] == "2026-11-22" and poster.store.get(dkey)["built_at"] == new["built_at"]
            legacy["facts"] = dict(legacy["facts"], range="Nov 8 – 14")
            poster.store.put(dkey, legacy)
            assert "was for Nov 8 – 14" in await (await c.get(url)).text()
            assert poster.store.get(dkey)["facts"]["range"] == "Nov 22 – 28"
            # the Tall pictures page rolls a draft over as well
            poster.now[0] += 7 * DAY
            assert "was for Nov 22 – 28" in await (await c.get("/settings/talls?group=flavr&which=week-1")).text()
            assert poster.store.get(dkey)["week_of"] == "2026-11-29"
    finally:
        hosts.init(None, defaults=False)     # as a fresh process has it (built-in pictures off)


async def test_regen_all_gives_the_host_lines_the_new_numbers(tmp_path):
    hosts.init(tmp_path / "pics")
    poster = _poster(tmp_path)
    try:
        async with _client(poster, article_editor.add_routes) as c:
            await c.get("/settings/article?group=flavr&which=week")
            dkey = article_editor.draft_key("flavr", "week")
            p = poster.store.get(dkey)
            # as if the draft was made while the week had other numbers, with one typed line and one ✨ line
            real = dict(p["facts"])
            p["facts"] = dict(real, streams=real["streams"] + 5, streams_text=f"{real['streams'] + 5} streams")
            p["picks"] = {"opener": "My own opener.", "desk_nudge": p["candidates"]["desk_nudge"][-1]}
            p["candidates"]["desk_signoff"].insert(0, "An old ✨ line.")
            p["candidates"]["note9"] = ["a note that is gone"]
            p["ai"] = ["An old ✨ line."]
            poster.store.put(dkey, p)
            data = {"d": dkey, "action": "regen_all", **{f"on_{s['id']}": "1" for s in p["sections"]}}
            r = await c.post("/settings/article", data=data, allow_redirects=False)
            assert "numbers%20changed" in r.headers["Location"]
            p = poster.store.get(dkey)
            assert p["facts"] == real and host_picker.chosen(p, "opener") == "My own opener."
            assert "desk_nudge" not in p["picks"] and "note9" not in p["candidates"]
            assert "An old ✨ line." not in p["candidates"]["desk_signoff"] and not p["ai"]
            assert p["candidates"]["opener"] == hosts.review_candidates("colette", real)["opener"]
            # nothing moved: a second regen leaves the lines and picks alone
            p["picks"]["desk_nudge"] = p["candidates"]["desk_nudge"][-1]
            poster.store.put(dkey, p)
            r = await c.post("/settings/article", data=dict(data, desk_nudge=p["picks"]["desk_nudge"]), allow_redirects=False)
            assert "numbers" not in r.headers["Location"]
            assert poster.store.get(dkey)["picks"]["desk_nudge"] == p["picks"]["desk_nudge"]
            # ✨ for a note that is no longer among the notes asks without it instead of crashing
            assert article_editor._ask_of(dict(p, notes=[]), "note2")[2]["kind"] == "note"
            # a review has 4 days: a day picture past them is "not found", not a crash
            assert (await c.get(f"/settings/article/day?d={dkey}&day=6")).status == 404
    finally:
        hosts.init(None, defaults=False)     # as a fresh process has it (built-in pictures off)


async def test_a_slow_save_does_not_write_over_what_was_saved_meanwhile(tmp_path):
    hosts.init(tmp_path / "pics")
    poster = _poster(tmp_path)
    try:
        async with _client(poster, article_editor.add_routes) as c:
            await c.get("/settings/article?group=flavr&which=week")
            dkey = article_editor.draft_key("flavr", "week")
            p = poster.store.get(dkey)
            base = {"d": dkey, **{f"on_{s['id']}": "1" for s in p["sections"]}}
            asked, go = asyncio.Event(), asyncio.Event()

            class Kob(kobold.Kobold):
                async def generate(self, text, max_length=200):     # KoboldCpp takes its time
                    asked.set()
                    await go.wait()
                    return '"A brand new nudge!"]'
            poster.kobold = Kob(None, "http://pc:5001", per_slot=1)
            slow = asyncio.create_task(c.post("/settings/article", data=dict(base, action="ask:desk_nudge"),
                                              allow_redirects=False))
            await asked.wait()
            # while it waits: the page saves a menu by itself, and a background writer adds its line
            quick = asyncio.create_task(c.post("/settings/article", data=dict(base, action="save", day_layout="timeline"),
                                               allow_redirects=False))

            async def writer():
                async with host_picker.draft_lock(dkey):
                    d = poster.store.get(dkey)
                    d["candidates"]["opener"].insert(0, "Written in the background.")
                    poster.store.put(dkey, d)
            bg = asyncio.create_task(writer())
            await asyncio.sleep(0.05)
            assert not quick.done() and not bg.done()               # both wait for the slow one
            go.set()
            await asyncio.gather(slow, quick, bg)
            p = poster.store.get(dkey)
            assert host_picker.chosen(p, "desk_nudge") == "A brand new nudge!"
            assert p["day_layout"] == "timeline" and p["candidates"]["opener"][0] == "Written in the background."
    finally:
        hosts.init(None, defaults=False)     # as a fresh process has it (built-in pictures off)
