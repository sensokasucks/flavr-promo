"""
VTuberHQ: the public website (vtuberhq.com and each group's subdomain, e.g. flavr.vtuberhq.com).

It runs on the Akamai Nanode, NOT on the home Linux PC, in its own small Docker stack (site/Dockerfile,
site/docker-compose.yml, docs/WEBSITE.md). It shares this repo with the FlaVR Promo bot but none of
its code: no Discord token, no platform keys and no bot database ever reach the Nanode.

Round 1 (owner 2026-12-03): a landing page only. Sign-in, talent pages and the data the home bot
will push here come later, after they have been tried on the test website (SITE_TEST_MODE,
test.vtuberhq.com) first.

Files:
  config.py   every setting, read from environment variables (site/.env.example lists them)
  groups.py   which group a visitor asked for (from the host name; ?group= on the test site)
  pages.py    the HTML: one shared page shell (layout) and the pages themselves
  app.py      the aiohttp web app: routes, security headers, allowed host names, robots.txt
  __main__.py starts it: python -m vtuberhq
"""
