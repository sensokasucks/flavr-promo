"""
Starts the VTuberHQ website: ``python -m vtuberhq`` (site/Dockerfile's CMD).

Listens on 0.0.0.0:SITE_PORT (default 8080) inside the container. Only the stack's cloudflared
container reaches it (site/docker-compose.yml); nothing is published on the Nanode's own ports.
"""

from __future__ import annotations

import logging

from aiohttp import web

from .app import make_app
from .config import Settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    log = logging.getLogger("vtuberhq")
    log.info("%s starting on port %s%s; host names: %s", settings.site_name, settings.port,
             " in TEST mode" if settings.test_mode else "",
             ", ".join(settings.hosts) or "any (SITE_HOSTS is empty)")
    # access_log off: Cloudflare already logs visits; keeping no visitor IPs here matches /privacy
    web.run_app(make_app(settings), host="0.0.0.0", port=settings.port, access_log=None,
                print=None)


if __name__ == "__main__":
    main()
