"""
VTuberHQ settings. Every one is an environment variable, set in the Portainer stack on the Nanode
(site/.env.example lists them with examples; keep the two in step). Nothing is hard-coded to
vtuberhq.com so the test copy (test.vtuberhq.com) and a renamed site run from the same code.

Who reads it: vtuberhq/app.py (make_app) and vtuberhq/__main__.py call ``Settings.from_env()`` once
at start-up; tests build ``Settings(...)`` by hand.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional, Tuple


def _flag(value: str) -> bool:
    """'1', 'true', 'yes', 'on' (any case) count as on; anything else, including empty, is off."""
    return value.strip().lower() in ("1", "true", "yes", "on")


def _hosts(value: str) -> Tuple[str, ...]:
    """SITE_HOSTS: comma-separated host names, lower case, no port. '*.vtuberhq.com' allows every
    subdomain (one level or more) but not the bare vtuberhq.com, so list both."""
    return tuple(h.strip().lower() for h in value.split(",") if h.strip())


@dataclass(frozen=True)
class Settings:
    # the site's name in titles, the header and the footer. One setting so a later rename is easy
    # (owner 2026-12-03: "VTuberHQ", matches the domain).
    site_name: str = "VTuberHQ"
    # one line under the name on the landing page
    tagline: str = "Schedules, live streams and profiles for VTuber groups."
    # port inside the container (the cloudflared container reaches it over the stack's own network;
    # nothing is opened on the Nanode). The test stack uses 8081 so both can run side by side.
    port: int = 8080
    # host names the site answers to (Cloudflare passes the visitor's host through). Any other host
    # gets 404, so the site never shows up under a stranger's domain pointed at it.
    # Empty = answer to every host (only sensible on your own computer while trying it out).
    hosts: Tuple[str, ...] = ()
    # the site's main address, used for the canonical link (search engines) and the privacy page
    base_url: str = ""
    # an invite link for a "Join our Discord" button on the landing page. Empty = no button.
    discord_url: str = ""
    # a contact address shown on the privacy page (for removal requests). Empty = "ask in Discord".
    contact: str = ""
    # the TEST copy (test.vtuberhq.com, docs/WEBSITE.md "Test website"): orange TEST bar on every
    # page, noindex on every response, robots.txt blocks everything, ?group= picks a group
    test_mode: bool = False
    # the stack's name (container names, shown in the TEST bar so you can tell copies apart)
    stack_name: str = "vtuberhq-site"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        env = os.environ if env is None else env
        port = env.get("SITE_PORT", "").strip()
        return cls(
            site_name=env.get("SITE_NAME", "").strip() or cls.site_name,
            tagline=env.get("SITE_TAGLINE", "").strip() or cls.tagline,
            port=int(port) if port.isdigit() else cls.port,
            hosts=_hosts(env.get("SITE_HOSTS", "")),
            base_url=env.get("SITE_BASE_URL", "").strip().rstrip("/"),
            discord_url=env.get("SITE_DISCORD_URL", "").strip(),
            contact=env.get("SITE_CONTACT", "").strip(),
            test_mode=_flag(env.get("SITE_TEST_MODE", "")),
            stack_name=env.get("SITE_STACK_NAME", "").strip() or cls.stack_name,
        )

    def host_allowed(self, host: str) -> bool:
        """Is this request's Host header one of SITE_HOSTS? ``host`` may carry a port, which is
        ignored. Called by app.py's page_headers middleware for every request except /health."""
        if not self.hosts:
            return True
        name = host.split(":", 1)[0].strip().lower().rstrip(".")
        for allowed in self.hosts:
            if allowed.startswith("*."):
                if name.endswith(allowed[1:]):
                    return True
            elif name == allowed:
                return True
        return False
