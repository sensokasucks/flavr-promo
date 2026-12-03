"""
The Backups page: http://<this PC>:3871/settings/backup (Bot > Backups in the panel menu,
flavrpromo/panel.py NAV). The web side of flavrpromo/backup.py.

Shows
  Last backup   when the nightly run last ran, whether the new file passed its check, how big it is
                and what it holds (people, channels, streams), or the error in plain words; when the
                next one runs (BACKUP_HOUR); whether the files are locked (BACKUP_PASSPHRASE)
  Pack up now   one button: the same run as the nightly one (pack, check, drop old files), for right
                before moving the server or a risky change. The page waits for it (seconds).
  Files         what is in BACKUP_DIR, newest first (the newest BACKUP_KEEP are kept)
  Getting it back   the unpack command, since unpacking is done on a stopped bot / a new machine and
                so can't be a button here (docs/BACKUP.md has the whole moving-day list)

It never shows or takes the passphrase: that is only ever the stack setting.
No password, like the rest of port 3871 (home network only; never forward the port).
Who calls it: flavrpromo/__main__.py (``add_routes`` on the web server, with the bot's Backups).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

from aiohttp import web

from .backup import OVERDUE_HOURS, listing
from .panel import _e, frame

HEADING = "💾 Backups"          # the label in panel.NAV
STYLE = (".bk{border-left:4px solid var(--teal);background:#0e0f14;border-radius:10px;padding:10px 14px;margin:8px 0}"
         ".bk.bad{border-left-color:#ff5c5c}.bk.warn{border-left-color:#ffc83d}.bk b{font-size:17px}"
         "table.files{border-collapse:collapse;width:100%}table.files td{padding:5px 10px 5px 0;border-bottom:1px solid #2a1f29}"
         "table.files td.n{font-family:monospace}")


def _when(ts: float, tz: Any) -> str:
    """"Wed Dec 3, 4:00 AM" in the bot's time zone."""
    d = datetime.fromtimestamp(float(ts), tz)
    return f"{d:%a %b} {d.day}, {d.hour % 12 or 12}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def _size(n: float) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{max(1, round(n / 1e3))} KB"


def page(backups: Any, saved: str = "") -> str:
    """The whole page. ``backups``: flavrpromo/backup.py Backups."""
    last, now = backups.last(), backups.clock()
    if not last:
        status = '<div class="bk warn"><b>No backup yet.</b> The first one runs a few minutes after the bot starts.</div>'
    elif last.get("ok"):
        c = last.get("counts") or {}
        status = (f'<div class=bk><b>✅ Last backup worked</b> · {_e(_when(last["at"], backups.tz))}<br>'
                  f'{_e(last.get("file"))} · {_size(float(last.get("size") or 0))} · {int(c.get("people", 0))} people, '
                  f'{int(c.get("channels", 0))} channels, {int(c.get("streams", 0))} streams. '
                  "It was opened again after it was made and everything in it checked out.</div>")
    else:
        status = (f'<div class="bk bad"><b>⚠️ Last backup failed</b> · {_e(_when(last["at"], backups.tz))}<br>'
                  f'{_e(last.get("error"))}</div>')
    good = backups.last_good()
    if last and good and now - good > OVERDUE_HOURS * 3600:
        status += (f'<div class="bk warn">The newest backup that passed its check is from '
                   f'{_e(_when(good, backups.tz))}.</div>')
    lock = ("🔒 Locked with your passphrase. The stack's settings (tokens, keys) are inside, so a new machine "
            "can be rebuilt from one file." if backups.passphrase else
            "🔓 <b>Not locked.</b> BACKUP_PASSPHRASE is empty, so the files are plain archives and the stack's "
            "settings (tokens, keys) are left out. Set it in Portainer (Stacks → flavr-promo → Environment "
            "variables) and keep the passphrase in your password manager: without it a locked backup can't be opened.")
    top = (f"<section><h2>Last backup</h2>{status}<p>{lock}</p>"
           f"<p class=help>Next one: {_e(_when(backups.next_run(now), backups.tz))}, then every night "
           f"(BACKUP_HOUR). The newest {backups.keep} are kept (BACKUP_KEEP). Folder inside the container: "
           f"<code>{_e(backups.out_dir)}</code>. A failed backup sends you a DM.</p>"
           "<form method=post><input type=hidden name=action value=pack>"
           "<button>Pack up now</button> <small style='display:inline'>Takes a few seconds; the bot keeps running.</small>"
           "</form></section>")
    rows = "".join(f"<tr><td class=n>{_e(r['name'])}</td><td>{_size(r['size'])}</td>"
                   f"<td>{'🔒 locked' if r['locked'] else '🔓 plain'}</td></tr>" for r in listing(backups.out_dir))
    files = ("<section><h2>Files</h2>" + (f"<table class=files>{rows}</table>" if rows else
             "<p class=help>Nothing in the backup folder yet.</p>") +
             "<p class=help>A backup that only lives on this PC is lost when the PC is wiped: point the "
             "folder at another machine (docs/BACKUP.md, BACKUP_FOLDER).</p></section>")
    back = ("<section><h2>Getting it back</h2><p>Unpacking is done while the bot is stopped (a new machine, "
            "or after a wipe), so it is a command and not a button. From that PC's terminal; the passphrase is asked for:</p>"
            "<pre>docker run --rm -it -v flavr-promo_flavr-promo-data:/data -v /path/to/backups:/backup \\\n"
            "  flavr-promo:latest python -m flavrpromo.backup unpack /backup/flavr-promo-&lt;date&gt;.fpb</pre>"
            "<p class=help>The full moving-day list is in docs/BACKUP.md.</p></section>")
    return frame("Backups · FlaVR Promo", HEADING, top + files + back, saved, STYLE)


def add_routes(app: web.Application, backups: Any) -> None:
    """GET /settings/backup (the page) and POST /settings/backup (action = pack)."""

    async def get(request: web.Request) -> web.Response:
        return web.Response(text=page(backups, request.query.get("saved", "")), content_type="text/html")

    async def post(request: web.Request) -> web.Response:
        form = await request.post()
        note = ""
        if str(form.get("action") or "") == "pack":
            result = await backups.run_once()       # a failure also DMs the owner (Backups.run_once)
            note = (f"Packed up and checked: {result['file']}." if result.get("ok")
                    else f"The backup failed: {result.get('error')}")
        raise web.HTTPSeeOther("/settings/backup" + (f"?saved={quote(note)}" if note else ""))

    app.router.add_get("/settings/backup", get)
    app.router.add_post("/settings/backup", post)
