"""
VTuberHQ's HTML. Plain Python strings, every outside value passed through ``esc`` (html.escape), no
template engine and no JavaScript at all in round 1.

  layout(...)        the page shell every page uses: <head>, the TEST bar (test mode), header, footer.
                     A new page calls it, so the TEST bar, the stylesheet and the footer links are
                     never forgotten.
  landing_page(...)  vtuberhq.com (and, for now, every group subdomain): name, tagline, "coming soon",
                     what the site will hold, optional Discord button.
  privacy_page(...)  /privacy: what the site keeps (round 1: nothing; no cookies at all).
  not_found_page()   the 404 page.

Who calls it: vtuberhq/app.py's handlers. Styles live in vtuberhq/static/site.css (served at
/static/site.css); the class names used here must stay in step with it.
"""

from __future__ import annotations

import datetime as _dt
from html import escape
from typing import Optional

from .config import Settings


def esc(value: object) -> str:
    """Text for HTML (both element text and quoted attribute values)."""
    return escape(str(value), quote=True)


def layout(settings: Settings, title: str, body: str, *, canonical_path: str = "/",
           group: Optional[str] = None) -> str:
    """The full HTML document around ``body`` (already-escaped HTML made by a page function).

    ``title``: the page's own title ("" = just the site name). ``canonical_path``: the path for the
    canonical link (only written when SITE_BASE_URL is set). ``group``: the group key being shown,
    or None; only used by the TEST bar for now.
    The TEST bar comes from SITE_TEST_MODE; app.py adds the matching noindex header."""
    name = esc(settings.site_name)
    full_title = f"{esc(title)} · {name}" if title else name
    canonical = ""
    if settings.base_url and not settings.test_mode:
        canonical = f'<link rel="canonical" href="{esc(settings.base_url + canonical_path)}">'
    robots = '<meta name="robots" content="noindex, nofollow">' if settings.test_mode else ""
    test_bar = ""
    if settings.test_mode:
        shown = f" · group: {esc(group)}" if group else ""
        test_bar = (f'<div class="test-bar">TEST SITE · {esc(settings.stack_name)}{shown} · '
                    'not the real site, may change or break at any time</div>')
    year = _dt.date.today().year
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title>
<meta name="description" content="{esc(settings.tagline)}">
<meta name="color-scheme" content="dark">
{robots}
{canonical}
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/static/site.css">
</head>
<body>
{test_bar}
<header class="top"><a class="brand" href="/"><span class="mark" aria-hidden="true">HQ</span>{name}</a></header>
<main>
{body}
</main>
<footer class="foot">
<a href="/privacy">Privacy</a>
<span>© {year} {name}</span>
</footer>
</body>
</html>
"""


# what the landing page says is coming (plan doc "FlaVR Promo on 5 Discord servers": public pages)
COMING = (
    ("Live now", "See which VTubers in a group are streaming right now, on Twitch, YouTube or Kick."),
    ("Weekly calendars", "Every group's streams for the week, in your own time zone, collabs marked."),
    ("Talent pages", "One page per VTuber with their links, schedule, recent streams and merch."),
)


def landing_page(settings: Settings, group: Optional[str] = None) -> str:
    """The landing page. ``group`` (from groups.group_for_request) is not used for the content yet:
    every group subdomain shows this same page until group pages exist."""
    cards = "".join(
        f'<li class="card"><h3>{esc(head)}</h3><p>{esc(text)}</p></li>' for head, text in COMING)
    discord = ""
    if settings.discord_url.startswith("https://"):
        # rel: the invite opens a new tab and Discord gets no window handle back to us
        discord = (f'<p class="cta"><a class="button" href="{esc(settings.discord_url)}" '
                   'rel="noopener noreferrer" target="_blank">Join our Discord</a></p>')
    body = f"""
<section class="hero">
<p class="pill">Coming soon</p>
<h1>{esc(settings.site_name)}</h1>
<p class="tagline">{esc(settings.tagline)}</p>
{discord}
</section>
<section class="coming">
<h2>What you'll find here</h2>
<ul class="cards">{cards}</ul>
</section>
"""
    return layout(settings, "", body, canonical_path="/", group=group)


def privacy_page(settings: Settings) -> str:
    """/privacy. Round 1 sets no cookies and runs no scripts, so there is little to say. Update this
    page when sign-in or embeds arrive (plan doc "Cookies and privacy", "Where login data is held")."""
    name = esc(settings.site_name)
    contact = (f'by email at <a href="mailto:{esc(settings.contact)}">{esc(settings.contact)}</a>'
               if settings.contact else "by asking in our Discord")
    body = f"""
<section class="text">
<h1>Privacy</h1>
<p>{name} is a simple page right now. It does not set any cookies, does not use trackers or
analytics scripts, does not load anything from other websites, and has no accounts or sign-in.</p>
<p>Our hosting and network provider (Cloudflare) handles each visit and may keep standard
technical logs, such as your IP address and browser type, for security and to keep the site running.
We don't use these logs to follow you around or sell anything to anyone.</p>
<p>When sign-in, talent pages or embedded videos and posts are added later, this page will be
updated first, and anything optional will ask for your choice.</p>
<p>Questions or removal requests: contact us {contact}.</p>
</section>
"""
    return layout(settings, "Privacy", body, canonical_path="/privacy")


def not_found_page(settings: Settings) -> str:
    body = """
<section class="text">
<h1>Page not found</h1>
<p>There's nothing here yet. <a href="/">Back to the front page</a>.</p>
</section>
"""
    return layout(settings, "Not found", body, canonical_path="/")
