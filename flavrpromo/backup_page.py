"""
The Backups page: http://<this PC>:3871/settings/backup (Bot > Backups in the panel menu,
flavrpromo/panel.py NAV). The web side of flavrpromo/backup.py.

Shows
  Last backup   when the nightly run last ran, whether the new file passed its check, how big it is
                and what it holds (people, channels, streams), or the error in plain words; when the
                next one runs (BACKUP_HOUR); whether the files are locked (BACKUP_PASSPHRASE)
  Pack up now   one button: the same run as the nightly one (pack, check, drop old files), for right
                before moving the server or a risky change. The page waits for it (seconds).
  Files         what is in BACKUP_DIR, newest first (the newest BACKUP_KEEP are kept). Each row has
                Download (the file as it is: a locked one stays locked) and Restore.
  Upload        put a backup file from this computer into BACKUP_DIR (a new machine, or one kept
                elsewhere). It is checked with the stack's passphrase before it is kept.
  Restore       replaces what the bot has now with a file's contents. The running bot can't swap its
                own open database, so: the file is checked, a note is left in DATA_DIR, the bot stops,
                Docker starts it again and flavrpromo/__main__.py unpacks before it opens anything
                (backup.restore_pending). What was there moves to DATA_DIR/replaced-<date>/. The page
                then shows how it went. A tick box guards the button against a slip.
  Copy from the live bot   only on the TEST stack (TEST_MODE with LIVE_URL and LINK_KEY, docs/TEST_STACK.md):
                asks the live stack's /export (flavrpromo/server.py) for a fresh copy of its data, checks
                it, and restores it here like the Restore button. One way: nothing is sent to the live bot.
  By hand       the unpack command, for when the page can't be reached (docs/BACKUP.md)

It never shows or takes the passphrase: that is only ever the stack setting. A file locked with a
different passphrase is refused until the stack's BACKUP_PASSPHRASE matches it.
No password, like the rest of port 3871 (home network only; never forward the port): anyone on the
home network can download a backup (a locked one is useless without the passphrase) or restore one.
Who calls it: flavrpromo/__main__.py (``add_routes`` on the web server, with the bot's Backups).
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import web

from .backup import (OVERDUE_HOURS, PLAIN, PREFIX, UPLOAD_MAX, BackupError, listing, restore_result, safe_name,
                     upload_name, verify)
from .panel import _e, frame

HEADING = "💾 Backups"          # the label in panel.NAV
STYLE = (".bk{border-left:4px solid var(--teal);background:#0e0f14;border-radius:10px;padding:10px 14px;margin:8px 0}"
         ".bk.bad{border-left-color:#ff5c5c}.bk.warn{border-left-color:#ffc83d}.bk b{font-size:17px}"
         "table.files{border-collapse:collapse;width:100%}table.files td{padding:5px 10px 5px 0;border-bottom:1px solid #2a1f29}"
         "table.files td.n{font-family:monospace}table.files form{display:inline;margin:0}"
         "table.files label{display:inline;font-weight:normal}")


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
    # how the last Restore from this page went (written at start-up by backup.restore_pending)
    res, restored = restore_result(backups.data_dir), ""
    if res.get("ok"):
        c = res.get("counts") or {}
        restored = (f'<div class=bk><b>✅ Restored</b> · {_e(res.get("file"))} · {_e(_when(res.get("at") or 0, backups.tz))}<br>'
                    f'The bot now runs on that backup: {int(c.get("people", 0))} people, {int(c.get("channels", 0))} channels, '
                    f'{int(c.get("streams", 0))} streams. What it had before was moved aside, not deleted'
                    + (f' (<code>{_e(res.get("aside"))}</code> inside the container)' if res.get("aside") else "") + "."
                    + (f'<br>The stack\'s settings from that backup are in <code>{_e(res.get("settings_file"))}</code>: '
                       "paste what you need into Portainer, then delete that file." if res.get("settings_file") else "")
                    + "</div>")
    elif res:
        restored = (f'<div class="bk bad"><b>⚠️ The restore didn\'t happen</b> · {_e(res.get("file"))} · '
                    f'{_e(_when(res.get("at") or 0, backups.tz))}<br>{_e(res.get("error"))} '
                    "Nothing was changed: the bot is running on the data it had.</div>")
    rows = "".join(
        f"<tr><td class=n>{_e(r['name'])}</td><td>{_size(r['size'])}</td>"
        f"<td>{'🔒 locked' if r['locked'] else '🔓 plain'}</td>"
        f"<td><a href=\"/settings/backup/file/{quote(r['name'])}\" download>Download</a></td>"
        "<td><form method=post><input type=hidden name=action value=restore>"
        f"<input type=hidden name=file value=\"{_e(r['name'])}\">"
        "<label><input type=checkbox name=sure value=1 required> replace what the bot has now</label> "
        "<button>Restore</button></form></td></tr>" for r in listing(backups.out_dir))
    files = ("<section><h2>Files</h2>" + restored + (f"<table class=files>{rows}</table>" if rows else
             "<p class=help>Nothing in the backup folder yet.</p>") +
             "<p class=help><b>Download</b> saves the file to the computer you are on; keep a copy somewhere "
             "that isn't this PC, because a backup that only lives here is lost when the PC is wiped "
             "(or point the folder at another machine: docs/BACKUP.md, BACKUP_FOLDER). "
             "<b>Restore</b> swaps what the bot has now for that backup: tick the box, press the button, and "
             "the bot restarts itself (about half a minute; this page comes back on its own). What it had "
             "before is moved aside, never deleted.</p>"
             "<h3>Upload a backup</h3>"
             "<form method=post enctype=multipart/form-data action=/settings/backup/upload>"
             "<input type=file name=file accept=.fpb,.gz required> <button>Upload</button></form>"
             "<p class=help>For a new machine, or to bring back a file you kept elsewhere. The file is opened "
             "and checked before it is kept, then shows up in the list above with its own Restore button. "
             "A locked file needs the same BACKUP_PASSPHRASE in the stack as when it was made.</p></section>")
    live = ""
    if getattr(backups, "live_url", "") and getattr(backups, "link_key", ""):
        live = ("<section><h2>🧪 Copy from the live bot</h2><p>This is the test stack. The button fetches a fresh copy "
                f"of the live bot's data from <code>{_e(backups.live_url)}</code>, checks it and swaps it in here "
                "(the test bot restarts, about half a minute). Nothing is sent to the live bot, and the copy "
                "carries no tokens or keys.</p>"
                "<form method=post><input type=hidden name=action value=copy>"
                "<label><input type=checkbox name=sure value=1 required> replace what the test bot has now</label> "
                "<button>Copy from the live bot</button></form></section>")
    back = ("<section><h2>By hand</h2><p>If this page can't be reached, the same can be done from that PC's "
            "terminal while the bot is stopped; the passphrase is asked for:</p>"
            "<pre>docker run --rm -it -v flavr-promo_flavr-promo-data:/data -v /path/to/backups:/backup \\\n"
            "  flavr-promo:latest python -m flavrpromo.backup unpack --force /backup/flavr-promo-&lt;date&gt;.fpb</pre>"
            "<p class=help>The full moving-day list is in docs/BACKUP.md.</p></section>")
    return frame("Backups · FlaVR Promo", HEADING, top + live + files + back, saved, STYLE)


WAITING = """<!doctype html><meta charset=utf-8><title>Restoring · FlaVR Promo</title>
<body style="background:#14101a;color:#eee;font-family:system-ui;padding:40px;max-width:640px">
<h2>Restoring %s</h2>
<p id=s>The bot is restarting to swap in that backup. This usually takes about half a minute; the
Backups page opens again by itself and says how it went.</p>
<script>
// Wait for the bot to go away, then for it to come back, then open the Backups page again.
let gone = false, tries = 0;
async function look() {
  tries++;
  try { await fetch("/health", {cache: "no-store"}); if (gone || tries > 20) { location = "/settings/backup"; return; } }
  catch (e) { gone = true; }
  if (tries > 150) document.getElementById("s").textContent =
    "The bot hasn't come back yet. Look at the container in Portainer: if it is stopped, start it.";
  setTimeout(look, 2000);
}
setTimeout(look, 1500);
</script>"""


def add_routes(app: web.Application, backups: Any) -> None:
    """GET /settings/backup (the page), POST /settings/backup (action = pack | restore),
    GET /settings/backup/file/<name> (download) and POST /settings/backup/upload (one file)."""

    pending: list = []      # the "stop the bot" task of a Restore, held so it isn't garbage-collected

    def back_with(note: str) -> web.HTTPSeeOther:
        return web.HTTPSeeOther("/settings/backup" + (f"?saved={quote(note)}" if note else ""))

    async def get(request: web.Request) -> web.Response:
        return web.Response(text=page(backups, request.query.get("saved", "")), content_type="text/html")

    async def post(request: web.Request) -> web.Response:
        form = await request.post()
        action, note = str(form.get("action") or ""), ""
        if action == "pack":
            result = await backups.run_once()       # a failure also DMs the owner (Backups.run_once)
            note = (f"Packed up and checked: {result['file']}." if result.get("ok")
                    else f"The backup failed: {result.get('error')}")
        elif action == "copy":
            if not form.get("sure"):
                raise back_with("Nothing was copied: tick the box next to the button first.")
            try:
                name = await fetch_live()
                await asyncio.to_thread(backups.ask_restore, name)
            except BackupError as e:
                raise back_with(f"Nothing was copied: {e}")
            return await restart_for(name)
        elif action == "restore":
            if not form.get("sure"):
                raise back_with("Nothing was restored: tick the box next to the button first.")
            try:
                # opens and checks the whole file (seconds), so off the event loop
                name = await asyncio.to_thread(backups.ask_restore, str(form.get("file") or ""))
            except BackupError as e:
                raise back_with(f"Nothing was restored: {e}")
            return await restart_for(name)
        raise back_with(note)

    async def restart_for(name: str) -> web.Response:
        """The restore note for ``name`` is left: stop the bot (Docker starts it again and it unpacks)
        and show the waiting page."""
        if backups.restart is None:
            raise back_with(f"{name} is checked and will be restored the next time the bot starts. Restart it now.")

        async def stop_soon() -> None:
            await asyncio.sleep(1.0)            # let the waiting page reach the browser first
            await backups.restart()
        pending.append(asyncio.create_task(stop_soon(), name="restore-restart"))
        return web.Response(text=WAITING % _e(name), content_type="text/html")

    async def fetch_live() -> str:
        """The test stack's "Copy from the live bot": download the live stack's /export into BACKUP_DIR
        as flavr-promo-live-<date>.tar.gz and return that name. BackupError says what went wrong."""
        if not (getattr(backups, "live_url", "") and getattr(backups, "link_key", "")):
            raise BackupError("LIVE_URL and LINK_KEY aren't both set on this stack.")
        out_dir = Path(backups.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        name = f"{PREFIX}live-{time.strftime('%Y-%m-%d-%H%M%S', time.localtime(backups.clock()))}{PLAIN}"
        tmp = out_dir / f".{name}.uploading"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600)) as http:
                async with http.get(backups.live_url + "/export", headers={"X-Promo-Key": backups.link_key}) as r:
                    if r.status == 404:
                        raise BackupError("the live bot said no. Check that LINK_KEY is the same on both stacks "
                                          "and that the live stack is updated.")
                    if r.status != 200:
                        raise BackupError(f"the live bot answered with error {r.status}.")
                    with tmp.open("wb") as f:
                        async for chunk in r.content.iter_chunked(1024 * 1024):
                            f.write(chunk)
            tmp.rename(out_dir / name)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise BackupError(f"couldn't reach the live bot at {backups.live_url} ({type(e).__name__}).") from e
        finally:
            tmp.unlink(missing_ok=True)
        return name

    async def download(request: web.Request) -> web.StreamResponse:
        # safe_name: only a pack-up's own name, so nothing outside BACKUP_DIR can be asked for
        name = safe_name(request.match_info.get("name"))
        path = Path(backups.out_dir) / name
        if not name or not path.is_file():
            raise web.HTTPNotFound(text="There is no such backup file.")
        return web.FileResponse(path, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                               "Content-Type": "application/octet-stream"})

    async def upload(request: web.Request) -> web.Response:
        """One file, streamed to BACKUP_DIR/<random>.uploading (so the size isn't held in memory and the
        server's 10 MB body limit, which is for forms, doesn't apply), checked, then given its name."""
        out_dir = Path(backups.out_dir)
        try:
            reader = await request.multipart()
            part = await reader.next()
            while part is not None and part.name != "file":
                part = await reader.next()
        except (ValueError, AssertionError):
            part = None
        if part is None or not part.filename:
            raise back_with("Nothing was uploaded: choose a backup file first.")
        out_dir.mkdir(parents=True, exist_ok=True)
        tmp = out_dir / f".{os.urandom(6).hex()}.uploading"
        size, first = 0, b""
        try:
            with tmp.open("wb") as f:
                while True:
                    chunk = await part.read_chunk(1024 * 1024)
                    if not chunk:
                        break
                    first = first or bytes(chunk[:8])
                    size += len(chunk)
                    if size > UPLOAD_MAX:
                        raise BackupError("That file is too big to be a backup of this bot.")
                    f.write(chunk)
            name = upload_name(first, part.filename, backups.clock())
            if not name:
                raise BackupError("That isn't a FlaVR Promo backup (a .fpb or .tar.gz file made by this page).")
            if (out_dir / name).exists():
                raise BackupError(f"There already is a {name} in the list.")
            keep = tmp.with_name("." + name)        # verify() tells locked from plain by the ending
            tmp.rename(keep)
            tmp = keep
            m = await asyncio.to_thread(verify, tmp, backups.passphrase)
            tmp.rename(out_dir / name)
        except BackupError as e:
            raise back_with(f"The upload wasn't kept: {e}")
        finally:
            tmp.unlink(missing_ok=True)             # gone already when it was kept
        c = m.get("counts") or {}
        raise back_with(f"Uploaded and checked: {name} ({int(c.get('people', 0))} people, "
                        f"{int(c.get('streams', 0))} streams). It is in the list with its own Restore button.")

    app.router.add_get("/settings/backup", get)
    app.router.add_post("/settings/backup", post)
    app.router.add_get("/settings/backup/file/{name}", download)
    app.router.add_post("/settings/backup/upload", upload)
