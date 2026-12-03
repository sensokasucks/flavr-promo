"""
Tests for the VTuberHQ website (vtuberhq/, round 1 = landing page only): settings from env, allowed
host names, security headers, the test mode hooks (TEST bar, noindex, robots.txt, ?group=), escaping.
"""

from aiohttp.test_utils import TestClient, TestServer

from vtuberhq.app import CSP, make_app
from vtuberhq.config import Settings
from vtuberhq.groups import group_key

LIVE = Settings(hosts=("vtuberhq.com", "www.vtuberhq.com", "*.vtuberhq.com"),
                base_url="https://vtuberhq.com")


async def get(settings, path, host="vtuberhq.com"):
    async with TestClient(TestServer(make_app(settings))) as client:
        resp = await client.get(path, headers={"Host": host})
        return resp.status, resp.headers, await resp.text()


def test_settings_from_env():
    s = Settings.from_env({"SITE_PORT": "8081", "SITE_HOSTS": " Test.VTuberHQ.com , ",
                           "SITE_TEST_MODE": "yes", "SITE_BASE_URL": "https://test.vtuberhq.com/",
                           "SITE_STACK_NAME": "vtuberhq-site-test"})
    assert s.port == 8081 and s.hosts == ("test.vtuberhq.com",) and s.test_mode
    assert s.base_url == "https://test.vtuberhq.com" and s.stack_name == "vtuberhq-site-test"
    d = Settings.from_env({})
    assert d.port == 8080 and d.hosts == () and not d.test_mode and d.site_name == "VTuberHQ"


def test_host_allowed():
    assert LIVE.host_allowed("vtuberhq.com:443")
    assert LIVE.host_allowed("flavr.vtuberhq.com")
    assert not LIVE.host_allowed("evil.com")
    assert not LIVE.host_allowed("vtuberhq.com.evil.com")
    assert not LIVE.host_allowed("notvtuberhq.com")
    assert Settings().host_allowed("anything")          # empty SITE_HOSTS = any host


def test_group_key():
    assert group_key("flavr.vtuberhq.com", "vtuberhq.com") == "flavr"
    assert group_key("vtuberhq.com", "vtuberhq.com") is None
    assert group_key("www.vtuberhq.com", "vtuberhq.com") is None
    assert group_key("a.b.vtuberhq.com", "vtuberhq.com") is None
    assert group_key("flavr.other.com", "vtuberhq.com") is None


async def test_landing_page_and_headers():
    status, headers, text = await get(LIVE, "/")
    assert status == 200 and "VTuberHQ" in text and "Coming soon" in text
    assert headers["Content-Security-Policy"] == CSP and "script-src" not in CSP
    assert headers["X-Frame-Options"] == "DENY"
    assert "X-Robots-Tag" not in headers and "TEST SITE" not in text
    assert '<link rel="canonical" href="https://vtuberhq.com/">' in text
    assert "<script" not in text and "Set-Cookie" not in headers
    assert "Join our Discord" not in text                # no SITE_DISCORD_URL


async def test_group_subdomain_shows_landing():
    status, _, text = await get(LIVE, "/", host="flavr.vtuberhq.com")
    assert status == 200 and "Coming soon" in text


async def test_unknown_host_refused_but_health_answers():
    status, _, text = await get(LIVE, "/", host="evil.com")
    assert status == 404 and "VTuberHQ" not in text
    status, _, text = await get(LIVE, "/health", host="127.0.0.1:8080")
    assert status == 200 and '"ok": true' in text


async def test_404_page_and_static():
    status, headers, text = await get(LIVE, "/nope")
    assert status == 404 and "Page not found" in text and headers["Content-Security-Policy"] == CSP
    status, headers, text = await get(LIVE, "/static/site.css")
    assert status == 200 and ".test-bar" in text and "max-age=3600" in headers["Cache-Control"]
    status, _, _ = await get(LIVE, "/static/../app.py")
    assert status == 404


async def test_privacy_and_robots_live():
    status, _, text = await get(LIVE, "/privacy")
    assert status == 200 and "does not set any cookies" in text
    _, _, text = await get(LIVE, "/robots.txt")
    assert "Allow: /" in text


async def test_test_mode_hooks():
    test = Settings(hosts=("test.vtuberhq.com",), base_url="https://test.vtuberhq.com",
                    test_mode=True, stack_name="vtuberhq-site-test")
    status, headers, text = await get(test, "/?group=flavr", host="test.vtuberhq.com")
    assert status == 200 and headers["X-Robots-Tag"] == "noindex, nofollow"
    assert "TEST SITE" in text and "vtuberhq-site-test" in text and "group: flavr" in text
    assert 'content="noindex, nofollow"' in text and "canonical" not in text
    _, headers, text = await get(test, "/robots.txt", host="test.vtuberhq.com")
    assert "Disallow: /" in text and headers["X-Robots-Tag"] == "noindex, nofollow"
    # ?group= only counts in test mode, and odd values are ignored
    _, _, text = await get(test, "/?group=<b>x", host="test.vtuberhq.com")
    assert "<b>x" not in text and "group:" not in text


async def test_discord_button_and_escaping():
    s = Settings(discord_url='https://discord.gg/abc"><script>', site_name="V<HQ>",
                 contact="a@b.c")
    _, _, text = await get(s, "/")
    assert "Join our Discord" in text and "<script>" not in text and "V&lt;HQ&gt;" in text
    _, _, text = await get(Settings(discord_url="javascript:alert(1)"), "/")
    assert "Join our Discord" not in text                # only https:// links
    _, _, text = await get(s, "/privacy")
    assert "mailto:a@b.c" in text
