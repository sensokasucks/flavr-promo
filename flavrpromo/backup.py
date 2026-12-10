"""
Pack-up, unpack and the nightly backup (owner 2026-12-03: the home server will be rebuilt on new
hardware with a full wipe, so moving must be a routine job, and "a backup that only lives on the
server is lost in a wipe").

What a pack-up is: ONE dated file holding everything this bot keeps in DATA_DIR, taken safely while
the bot runs:
  manifest.json        when it was made, the counts (people, channels, streams) and a SHA-256 of every
                       file in it, so a copy can check itself
  data/flavr_promo.db  the database, copied with SQLite's own backup call (never the live file)
  data/...             every other file in DATA_DIR (the hosts' uploaded pictures and so on), except
                       SKIP_DIRS: the picture cache (downloaded again when needed), DATA_DIR/backups and
                       DATA_DIR/site_auto (the website's automatic pictures: made again, and the website keeps them)
  settings.env         the stack's settings as KEY=value lines (config.ENV_NAMES), tokens and keys
                       included, ready to paste into Portainer on the new machine. ONLY in a locked
                       file (a passphrase was given); a plain pack-up never holds secrets.

Two file kinds, by BACKUP_PASSPHRASE:
  flavr-promo-<date>.fpb      locked with the passphrase (the format is under LOCKED FILES below)
  flavr-promo-<date>.tar.gz   no passphrase set: a plain archive any tool opens, without settings.env

Who uses it
  * ``Backups.run`` (started by flavrpromo/__main__.py): once a night at BACKUP_HOUR it packs up into
    BACKUP_DIR (/backup in Docker, a volume or a folder on another PC: docs/BACKUP.md), checks the new
    file by opening it again (``verify``), keeps the newest BACKUP_KEEP and removes older ones. A
    failed or missed night DMs the owner. The last result is kv "backup_last".
  * The Backups page (flavrpromo/backup_page.py): the same, on a button. It also downloads a file,
    takes one as an upload (checked before it is kept) and restores one: ``Backups.ask_restore``
    leaves a note, the bot stops, Docker starts it again and ``restore_pending`` unpacks at start-up.
  * By hand, also on a machine where the bot isn't running:
        python -m flavrpromo.backup pack   [--out FOLDER]
        python -m flavrpromo.backup verify FILE
        python -m flavrpromo.backup unpack FILE [--force]
        python -m flavrpromo.backup list   [--out FOLDER]
    The passphrase comes from BACKUP_PASSPHRASE, or is asked for.

LOCKED FILES (.fpb), so the format can be read back without this code if it ever has to be:
  bytes 0-3   "FPB1"
  bytes 4-19  salt (16 random bytes); key = scrypt(passphrase, salt, n=2^15, r=8, p=1), 32 bytes
  bytes 20-27 nonce start (8 random bytes)
  then pieces until the end: 4-byte big-endian length, then that many bytes of AES-256-GCM output.
  Piece number i (from 0) uses nonce = nonce start + i as 4 big-endian bytes, and the extra data
  "more", or "last" for the final piece, so a file cut short is noticed. The pieces joined together
  are the same .tar.gz a plain pack-up is.

Keep in step: config.py (BACKUP_* settings, ENV_NAMES), .env.example, docker-compose.yml (the /backup
volume), docs/BACKUP.md (the owner's steps, including moving day).
"""

from __future__ import annotations

import asyncio
import getpass
import hashlib
import io
import json
import logging
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional
from zoneinfo import ZoneInfo

log = logging.getLogger("flavrpromo.backup")

DB_NAME = "flavr_promo.db"              # the same name as flavrpromo/__main__.py DB_NAME
PREFIX = "flavr-promo-"                 # every pack-up file starts with this (prune only touches these)
LOCKED, PLAIN = ".fpb", ".tar.gz"
MAGIC = b"FPB1"
PIECE = 1024 * 1024                     # bytes of archive per locked piece
# folders in DATA_DIR that are NOT packed: the downloaded-picture cache, and the backups folder
# (pack-ups made there by hand and the "before-master-list" safety copy; packing them would nest)
SKIP_DIRS = ("cache", "backups", "site_auto")      # site_auto: sitelink.AutoPictures, made again by itself
# files next to the database that belong to the LIVE database, or are half-finished work
SKIP_SUFFIXES = ("-wal", "-shm", "-journal", ".importing", ".tmp")
# Restore from the Backups page (flavrpromo/backup_page.py). The running bot can't swap its own open
# database, so the page only leaves a note (RESTORE_MARK) in DATA_DIR and stops the bot; Docker starts
# it again and ``restore_pending`` (called by flavrpromo/__main__.py BEFORE the database is opened)
# unpacks the chosen file and leaves what happened in RESTORE_RESULT for the page to show.
RESTORE_MARK = "restore-pending.json"   # {"file": "<pack-up name in BACKUP_DIR>", "asked_at": unix seconds}
RESTORE_RUNNING = "restore-running.json"  # the note under this name while the unpack is going on
RESTORE_RESULT = "restore-result.json"  # {"ok", "file", "at", "counts" | "error", "settings_file", "aside"}
# files in DATA_DIR that are notes about a restore, never packed (the two above + restored-settings.env)
SKIP_PREFIXES = ("restore-", "restored-settings")
UPLOAD_MAX = 4 * 1024 ** 3              # bytes: the biggest file the Backups page takes as an upload
OVERDUE_HOURS = 26                      # no good backup for this long at start-up = make one soon
START_DELAY = 300                       # seconds after start-up before an overdue backup runs (let the bot settle)


class BackupError(Exception):
    """Something the owner can act on (wrong passphrase, damaged file, folder not writable). The text
    is shown as it is: on the Backups page, in the DM and by the command line."""


# ── locked files ─────────────────────────────────────────────────────────

def _key(passphrase: str, salt: bytes) -> bytes:
    # about 32 MB of memory and a fraction of a second: slow enough that guessing passphrases is costly
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, dklen=32, maxmem=2 ** 27)


def _aes(key: bytes) -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as e:        # requirements.txt has it; a hand-made install might not
        raise BackupError("Locking a backup needs the 'cryptography' package (pip install cryptography).") from e
    return AESGCM(key)


def lock(src: Path, dst: Path, passphrase: str) -> None:
    """Write ``src`` (the .tar.gz) to ``dst`` locked with ``passphrase`` (the format is in the file header)."""
    salt, start = os.urandom(16), os.urandom(8)
    aes = _aes(_key(passphrase, salt))
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(MAGIC + salt + start)
        i, piece = 0, fin.read(PIECE)
        while True:
            nxt = fin.read(PIECE)
            out = aes.encrypt(start + i.to_bytes(4, "big"), piece, b"more" if nxt else b"last")
            fout.write(len(out).to_bytes(4, "big") + out)
            if not nxt:
                break
            i, piece = i + 1, nxt


def unlock(src: Path, dst: Path, passphrase: str) -> None:
    """The reverse of ``lock``. BackupError when the passphrase is wrong or the file is damaged / cut short."""
    from cryptography.exceptions import InvalidTag
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        head = fin.read(28)
        if len(head) < 28 or head[:4] != MAGIC:
            raise BackupError(f"{Path(src).name} isn't a locked FlaVR Promo backup.")
        aes = _aes(_key(passphrase, head[4:20]))
        start, i, done = head[20:28], 0, False
        while not done:
            size = fin.read(4)
            if len(size) < 4:
                raise BackupError(f"{Path(src).name} is cut short (the copy didn't finish?).")
            blob = fin.read(int.from_bytes(size, "big"))
            nonce = start + i.to_bytes(4, "big")
            try:
                fout.write(aes.decrypt(nonce, blob, b"more"))
            except InvalidTag:
                try:
                    fout.write(aes.decrypt(nonce, blob, b"last"))
                    done = True
                except InvalidTag:
                    raise BackupError("Wrong passphrase, or the backup file is damaged." if i == 0
                                      else f"{Path(src).name} is damaged.") from None
            i += 1


# ── packing ──────────────────────────────────────────────────────────────

def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _counts(db: Path) -> Dict[str, int]:
    """How much is in a database copy: the numbers the manifest keeps and ``verify`` compares."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        bad = con.execute("PRAGMA integrity_check").fetchone()[0]
        if bad != "ok":
            raise BackupError(f"The database copy is damaged ({bad}).")
        out = {}
        for name, table in (("people", "people"), ("channels", "accounts"), ("streams", "sessions")):
            try:
                out[name] = int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            except sqlite3.Error:
                out[name] = 0           # a database from before that table existed
        return out
    finally:
        con.close()


def _other_files(data_dir: Path) -> List[Path]:
    """Every file in DATA_DIR that gets packed besides the database (see SKIP_DIRS / SKIP_SUFFIXES)."""
    out = []
    for p in sorted(data_dir.rglob("*")):
        rel = p.relative_to(data_dir)
        # replaced-<date>/: what a restore moved aside (``unpack``); old data, not part of the bot's state
        if not p.is_file() or p.is_symlink() or rel.parts[0] in SKIP_DIRS or rel.parts[0].startswith("replaced-"):
            continue
        if rel.name == DB_NAME and len(rel.parts) == 1 or p.name.endswith(SKIP_SUFFIXES) or p.name.startswith(SKIP_PREFIXES):
            continue
        out.append(p)
    return out


def settings_text(env: Mapping[str, str]) -> str:
    """The stack's settings as KEY=value lines (config.ENV_NAMES, set ones only), for settings.env."""
    from .config import ENV_NAMES
    lines = ["# FlaVR Promo settings, from the backup. Paste into Portainer: Stacks > flavr-promo >",
             "# Environment variables > Advanced mode. Holds tokens and keys: delete this file afterwards."]
    lines += [f"{k}={env[k]}" for k in ENV_NAMES if str(env.get(k, "")).strip()]
    return "\n".join(lines) + "\n"


def pack(data_dir: Path | str, out_dir: Path | str, passphrase: str = "",
         env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> Path:
    """Make one pack-up of ``data_dir`` in ``out_dir`` and return its path. Safe while the bot runs.
    ``passphrase``: "" = a plain .tar.gz WITHOUT the settings; set = a locked .fpb with them
    (``env``, default the real environment). Blocking (seconds to a minute): async callers use
    ``asyncio.to_thread``. Raises BackupError when the folder can't be written."""
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    now = time.time() if now is None else now
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".packing-", dir=out_dir))
    except OSError as e:
        raise BackupError(f"Can't write to the backup folder {out_dir} ({e.strerror or e}).") from e
    try:
        manifest: Dict[str, Any] = {"app": "flavr-promo", "format": 1, "made_at": now,
                                    "locked": bool(passphrase), "files": {}}
        tar_path = work / "pack.tar.gz"
        with tarfile.open(tar_path, "w:gz", compresslevel=6) as tar:
            db = data_dir / DB_NAME
            if db.is_file():
                snap = work / DB_NAME
                src = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                dst = sqlite3.connect(str(snap))
                try:
                    src.backup(dst)         # a consistent copy even while the bot is writing
                finally:
                    dst.close()
                    src.close()
                manifest["counts"] = _counts(snap)
                manifest["files"][f"data/{DB_NAME}"] = _sha(snap)
                tar.add(snap, arcname=f"data/{DB_NAME}")
            for p in _other_files(data_dir):
                name = "data/" + p.relative_to(data_dir).as_posix()
                manifest["files"][name] = _sha(p)
                tar.add(p, arcname=name)
            if passphrase:
                text = settings_text(os.environ if env is None else env).encode("utf-8")
                manifest["files"]["settings.env"] = hashlib.sha256(text).hexdigest()
                _add_bytes(tar, "settings.env", text, now)
            _add_bytes(tar, "manifest.json", json.dumps(manifest, indent=1).encode("utf-8"), now)
        stamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d-%H%M%S")
        final = out_dir / f"{PREFIX}{stamp}{LOCKED if passphrase else PLAIN}"
        tmp = work / "final"
        if passphrase:
            lock(tar_path, tmp, passphrase)
        else:
            tar_path.rename(tmp)
        os.replace(tmp, final)              # only a finished file gets the real name
        return final
    except OSError as e:
        raise BackupError(f"Packing up failed: {e.strerror or e}.") from e
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes, now: float) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(data), int(now), 0o600
    tar.addfile(info, io.BytesIO(data))


# ── opening ──────────────────────────────────────────────────────────────

def _open_into(pack_path: Path, folder: Path, passphrase: str) -> Dict[str, Any]:
    """Unlock (when locked) and extract a pack-up into ``folder``, check every file against the
    manifest and the database against its counts. Returns the manifest. BackupError on any mismatch."""
    pack_path = Path(pack_path)
    if not pack_path.is_file():
        raise BackupError(f"There is no file {pack_path}.")
    tar_path = pack_path
    if pack_path.name.endswith(LOCKED):
        if not passphrase:
            raise BackupError("This backup is locked: its passphrase is needed (BACKUP_PASSPHRASE).")
        tar_path = folder / "pack.tar.gz"
        unlock(pack_path, tar_path, passphrase)
    out = folder / "out"
    out.mkdir()
    try:
        with tarfile.open(tar_path, "r:gz") as tar:
            tar.extractall(out, filter="data")      # "data": no absolute paths, links or devices get out
    except (tarfile.TarError, OSError, EOFError) as e:
        raise BackupError(f"{pack_path.name} can't be opened ({e}).") from e
    try:
        manifest = json.loads((out / "manifest.json").read_text("utf-8"))
        files = dict(manifest["files"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BackupError(f"{pack_path.name} has no readable manifest.") from e
    for name, want in files.items():
        p = out / name
        if not p.is_file() or _sha(p) != want:
            raise BackupError(f"{pack_path.name}: the file {name} is missing or changed.")
    db = out / "data" / DB_NAME
    if db.is_file() and manifest.get("counts") and _counts(db) != manifest["counts"]:
        raise BackupError(f"{pack_path.name}: the database doesn't hold what the backup says it should.")
    return manifest


def verify(pack_path: Path | str, passphrase: str = "") -> Dict[str, Any]:
    """Open a pack-up in a scratch folder and check it is whole (every file's SHA-256, the database's
    own integrity check, the counts). Returns its manifest; BackupError says what is wrong."""
    with tempfile.TemporaryDirectory(prefix="flavr-verify-") as tmp:
        return _open_into(Path(pack_path), Path(tmp), passphrase)


def unpack(pack_path: Path | str, data_dir: Path | str, passphrase: str = "", force: bool = False) -> Dict[str, Any]:
    """Put a pack-up back into ``data_dir`` (a fresh machine's empty DATA_DIR). The bot must NOT be
    running on that folder. A folder that already has a database is refused unless ``force``; then what
    is there is moved aside to DATA_DIR/replaced-<date>/ first, never deleted. The settings of a locked
    pack-up are written to DATA_DIR/restored-settings.env (owner-only file) for pasting into Portainer.
    Returns the manifest with "settings_file" (a path, or "") and, when something was moved aside,
    "aside" (that folder)."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".unpacking-", dir=data_dir) as tmp:
        manifest = _open_into(Path(pack_path), Path(tmp), passphrase)
        src = Path(tmp) / "out" / "data"
        if (data_dir / DB_NAME).exists():
            if not force:
                raise BackupError(f"{data_dir} already has a database. Unpack into an empty folder, or use "
                                  "--force to move what is there aside first.")
            aside = data_dir / f"replaced-{time.strftime('%Y-%m-%d-%H%M%S')}"
            aside.mkdir()
            for p in list(data_dir.iterdir()):
                if (p.name not in SKIP_DIRS and p != aside and p != Path(tmp)
                        and not p.name.startswith("replaced-") and not p.name.startswith(SKIP_PREFIXES)):
                    p.rename(aside / p.name)
            manifest["aside"] = str(aside)
        if src.is_dir():
            for p in sorted(src.rglob("*")):
                if p.is_file():
                    dest = data_dir / p.relative_to(src)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(p, dest)
        manifest["settings_file"] = ""
        env_file = Path(tmp) / "out" / "settings.env"
        if env_file.is_file():
            dest = data_dir / "restored-settings.env"
            os.replace(env_file, dest)
            os.chmod(dest, 0o600)
            manifest["settings_file"] = str(dest)
    return manifest


def safe_name(name: Any) -> str:
    """``name`` if it is a plain pack-up file name ("flavr-promo-....fpb" / ".tar.gz", no folders in it),
    else "". Everything the Backups page takes from a browser (download, restore, upload names) goes
    through this, so a request can never reach a file outside BACKUP_DIR."""
    name = str(name or "")
    ok = (name.startswith(PREFIX) and name.endswith((LOCKED, PLAIN)) and name == os.path.basename(name)
          and "\\" not in name and "\x00" not in name and len(name) <= 120)
    return name if ok else ""


def upload_name(first_bytes: bytes, given: Any = "", now: Optional[float] = None) -> str:
    """The name an uploaded pack-up is kept under: its own name when that is a proper one (so the date
    in it still sorts the list), else "flavr-promo-uploaded-<date>" with the ending its first bytes
    call for (MAGIC = locked, gzip's 1f 8b = plain). "" = not a pack-up at all."""
    ext = LOCKED if first_bytes.startswith(MAGIC) else PLAIN if first_bytes.startswith(b"\x1f\x8b") else ""
    if not ext:
        return ""
    name = safe_name(given)
    if name and name.endswith(ext):
        return name
    return f"{PREFIX}uploaded-{time.strftime('%Y-%m-%d-%H%M%S', time.localtime(now))}{ext}"


def ask_restore(data_dir: Path | str, name: str, now: Optional[float] = None) -> None:
    """Leave the note that makes the NEXT start-up unpack ``name`` (a file in BACKUP_DIR). Called by the
    Backups page's Restore button, which then stops the bot so Docker starts it again."""
    mark = Path(data_dir) / RESTORE_MARK
    mark.write_text(json.dumps({"file": name, "asked_at": time.time() if now is None else now}), "utf-8")


def restore_result(data_dir: Path | str) -> Dict[str, Any]:
    """What the last restore from the page did (RESTORE_RESULT), or {} when there was none."""
    try:
        return dict(json.loads((Path(data_dir) / RESTORE_RESULT).read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def restore_waiting(data_dir: Path | str) -> bool:
    """True while a restore is asked for or going on (either note is there). With two containers the
    Data one uses this to stay off the database until the Discord one has unpacked."""
    return (Path(data_dir) / RESTORE_MARK).is_file() or (Path(data_dir) / RESTORE_RUNNING).is_file()


def restore_pending(data_dir: Path | str, out_dir: Path | str, passphrase: str = "") -> Optional[Dict[str, Any]]:
    """Run a restore the Backups page asked for. flavrpromo/__main__.py calls this at start-up BEFORE it
    opens the database. No note = None, nothing happens. Otherwise the note is renamed to
    RESTORE_RUNNING for the length of the unpack (so a restore that fails is not tried on every start,
    while one cut off by a power loss IS picked up again), the file is checked and unpacked like
    ``unpack --force`` (what was there moves to DATA_DIR/replaced-<date>/), and the outcome is written to
    RESTORE_RESULT and returned. A file that fails its check changes nothing: the bot starts on the data
    it had."""
    data_dir = Path(data_dir)
    mark, running = data_dir / RESTORE_MARK, data_dir / RESTORE_RUNNING
    if mark.is_file():
        os.replace(mark, running)
    if not running.is_file():
        return None
    try:
        name = safe_name(json.loads(running.read_text("utf-8")).get("file"))
    except (OSError, ValueError, AttributeError):
        name = ""
    result: Dict[str, Any] = {"ok": False, "file": name, "at": time.time()}
    try:
        if not name:
            raise BackupError("The restore note didn't name a backup file.")
        m = unpack(Path(out_dir) / name, data_dir, passphrase, force=True)
        result.update(ok=True, counts=m.get("counts") or {}, settings_file=m.get("settings_file") or "",
                      aside=m.get("aside") or "")
    except BackupError as e:
        result["error"] = str(e)
    except Exception as e:                      # a full disk and the like: say it, start on what is there
        log.exception("Restore failed")
        result["error"] = f"{type(e).__name__}: {e}"
    try:
        (data_dir / RESTORE_RESULT).write_text(json.dumps(result), "utf-8")
    except OSError:
        log.warning("Couldn't write %s", RESTORE_RESULT)
    running.unlink(missing_ok=True)             # last: until now the other container keeps waiting
    return result


def listing(out_dir: Path | str) -> List[Dict[str, Any]]:
    """The pack-ups in a folder, newest first: [{name, path, size (bytes), made_at (file time), locked}]."""
    out = []
    try:
        files = list(Path(out_dir).iterdir())
    except OSError:
        return []
    for p in files:
        if p.is_file() and p.name.startswith(PREFIX) and p.name.endswith((LOCKED, PLAIN)):
            st = p.stat()
            out.append({"name": p.name, "path": p, "size": st.st_size, "made_at": st.st_mtime,
                        "locked": p.name.endswith(LOCKED)})
    return sorted(out, key=lambda r: r["name"], reverse=True)      # the date in the name sorts them


def prune(out_dir: Path | str, keep: int) -> List[str]:
    """Remove all but the newest ``keep`` pack-ups (BACKUP_KEEP; never fewer than 1). Returns the removed names."""
    gone = []
    for row in listing(out_dir)[max(1, int(keep)):]:
        try:
            row["path"].unlink()
            gone.append(row["name"])
        except OSError:
            log.warning("Couldn't remove the old backup %s", row["name"])
    return gone


# ── the nightly run ──────────────────────────────────────────────────────

class Backups:
    """One per bot (flavrpromo/__main__.py). ``notify``: an async call that DMs the owner one text
    (PromoBot.dm_owner); it is used for failures only, so it does not go through the pings switches or
    quiet hours. ``hour``: BACKUP_HOUR in ``tz`` (0-23)."""

    def __init__(self, store: Any, data_dir: Path | str, out_dir: Path | str, passphrase: str = "",
                 keep: int = 14, hour: int = 4, tz: str = "America/New_York",
                 notify: Optional[Callable[[str], Awaitable[None]]] = None,
                 clock: Callable[[], float] = time.time):
        self.store, self.data_dir, self.out_dir = store, Path(data_dir), Path(out_dir)
        self.passphrase, self.keep, self.hour = passphrase, max(1, int(keep)), int(hour) % 24
        self.tz, self.notify, self.clock = ZoneInfo(tz), notify, clock
        self._busy = asyncio.Lock()         # one pack-up at a time (the nightly run and the page's button)
        # Stops the bot so Docker starts it again (the stack's "restart: unless-stopped"); set by
        # flavrpromo/__main__.py. None (tests, a run outside Docker) = the Restore button only leaves its
        # note and the page says to restart the bot by hand.
        self.restart: Optional[Callable[[], Awaitable[None]]] = None
        # The TEST stack only (docs/TEST_STACK.md; set by flavrpromo/__main__.py when TEST_MODE is on):
        # where the live stack's pages are (LIVE_URL) and the key both stacks share (LINK_KEY). With
        # both set, the Backups page offers "Copy from the live bot".
        self.live_url = ""
        self.link_key = ""

    def ask_restore(self, name: str) -> str:
        """The Backups page's Restore button: check ``name`` (a file in BACKUP_DIR) opens with the
        stack's passphrase, then leave the note the next start-up acts on (``restore_pending``).
        Returns the checked file's name; BackupError (nothing noted) when it is missing or fails."""
        name = safe_name(name)
        if not name:
            raise BackupError("That isn't a backup file from the list.")
        verify(self.out_dir / name, self.passphrase)
        ask_restore(self.data_dir, name, self.clock())
        return name

    def last(self) -> Dict[str, Any]:
        """The last run: {at, ok, file, size, error, counts} (kv "backup_last"); {} before the first."""
        return dict(self.store.get("backup_last") or {})

    def last_good(self) -> float:
        """When the last backup that passed its check was made (unix s, kv "backup_good"); 0 = never."""
        return float(self.store.get("backup_good") or 0)

    async def run_once(self) -> Dict[str, Any]:
        """Pack up, check the new file, drop old ones, remember the result. Never raises: a failure is
        in the result ({"ok": False, "error": ...}) and DMs the owner."""
        async with self._busy:
            now = self.clock()
            result: Dict[str, Any] = {"at": now, "ok": False, "file": "", "size": 0, "error": "", "counts": {}}
            try:
                path = await asyncio.to_thread(pack, self.data_dir, self.out_dir, self.passphrase, None, now)
                manifest = await asyncio.to_thread(verify, path, self.passphrase)
                result.update(ok=True, file=path.name, size=path.stat().st_size, counts=manifest.get("counts") or {})
                await asyncio.to_thread(prune, self.out_dir, self.keep)
            except BackupError as e:
                result["error"] = str(e)
            except Exception as e:          # anything else must not stop the bot; the owner still hears of it
                log.exception("Backup failed")
                result["error"] = f"{type(e).__name__}: {e}"
            self.store.put("backup_last", result)
            if result["ok"]:
                self.store.put("backup_good", now)
                log.info("Backup made and checked: %s (%.1f MB)", result["file"], result["size"] / 1e6)
            else:
                log.error("Backup failed: %s", result["error"])
                await self._tell(f"⚠️ The backup failed: {result['error']}\nNothing is lost, but there is no fresh "
                                 "copy. The Backups page (Bot > Backups) has a button to try again.")
            return result

    async def _tell(self, text: str) -> None:
        if self.notify:
            try:
                await self.notify(text)
            except Exception:
                log.exception("Couldn't DM the owner about the backup")

    def next_run(self, now: Optional[float] = None) -> float:
        """The next BACKUP_HOUR o'clock in the bot's time zone after ``now`` (unix s)."""
        d = datetime.fromtimestamp(self.clock() if now is None else now, self.tz)
        at = d.replace(hour=self.hour, minute=0, second=0, microsecond=0)
        if at <= d:
            at += timedelta(days=1)
        return at.timestamp()

    async def run(self) -> None:
        """The nightly loop (a task of flavrpromo/__main__.py). On start-up, a backup that is overdue
        (none that passed in OVERDUE_HOURS: the PC was off at night, or last night failed) runs after
        START_DELAY; then one every night at BACKUP_HOUR."""
        if self.clock() - self.last_good() > OVERDUE_HOURS * 3600:
            await asyncio.sleep(START_DELAY)
            await self.run_once()
        while True:
            await asyncio.sleep(max(1.0, self.next_run() - self.clock()))
            await self.run_once()


# ── command line ─────────────────────────────────────────────────────────

def _passphrase(ask: bool) -> str:
    saved = os.environ.get("BACKUP_PASSPHRASE", "")
    if saved or not ask or not sys.stdin.isatty():
        return saved
    return getpass.getpass("Backup passphrase (empty = none): ")


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m flavrpromo.backup pack | verify | unpack | list`` (see the top of this file).
    DATA_DIR and BACKUP_DIR are read like the bot reads them (flavrpromo/config.py)."""
    import argparse
    from . import config
    s = config.load()
    ap = argparse.ArgumentParser(prog="python -m flavrpromo.backup", description="FlaVR Promo pack-up / unpack")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack", help="make one backup file now")
    p.add_argument("--out", default=s.backup_dir, help="folder for the file (default BACKUP_DIR)")
    p = sub.add_parser("verify", help="check a backup file is whole")
    p.add_argument("file")
    p = sub.add_parser("unpack", help="put a backup back into DATA_DIR (the bot must be stopped)")
    p.add_argument("file")
    p.add_argument("--force", action="store_true", help="DATA_DIR isn't empty: move what is there aside first")
    p = sub.add_parser("list", help="the backups in a folder")
    p.add_argument("--out", default=s.backup_dir)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "pack":
            word = _passphrase(ask=True)
            path = pack(s.data_dir, a.out, word)
            m = verify(path, word)
            print(f"Made and checked {path} ({path.stat().st_size / 1e6:.1f} MB): {_counts_text(m)}")
            if not path.name.endswith(LOCKED):
                print("No passphrase: the settings (tokens, keys) are NOT in it. Set BACKUP_PASSPHRASE to include them.")
        elif a.cmd == "verify":
            locked = str(a.file).endswith(LOCKED)
            m = verify(a.file, _passphrase(ask=locked))
            print(f"OK. Made {_when(m.get('made_at'))}: {_counts_text(m)}, {len(m.get('files') or {})} files")
        elif a.cmd == "unpack":
            locked = str(a.file).endswith(LOCKED)
            m = unpack(a.file, s.data_dir, _passphrase(ask=locked), force=a.force)
            print(f"Unpacked into {s.data_dir}: {_counts_text(m)}")
            if m.get("settings_file"):
                print(f"The stack's settings are in {m['settings_file']}: paste them into Portainer, then delete that file.")
        else:
            rows = listing(a.out)
            for r in rows:
                print(f"{r['name']}  {r['size'] / 1e6:8.1f} MB  {'locked' if r['locked'] else 'plain'}")
            if not rows:
                print(f"No backups in {a.out}")
    except BackupError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


def _counts_text(m: Dict[str, Any]) -> str:
    c = m.get("counts") or {}
    return f"{c.get('people', 0)} people, {c.get('channels', 0)} channels, {c.get('streams', 0)} streams"


def _when(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return "at an unknown time"


if __name__ == "__main__":
    sys.exit(main())
