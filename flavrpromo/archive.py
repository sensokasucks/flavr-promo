"""
The website's change archive at home (plan doc "FlaVR Promo on 5 Discord servers", "Archive of site
changes", asked by the owner 2026-12-02; docs/SITE_LINK.md "Archive").

Every save on the website (a dashboard change, an uploaded picture, a wiki page version) is marked
"to archive" there. Four times a day (ARCHIVE_HOURS in the bot's TZ: midnight, 6 AM, noon, 6 PM) the
website link (flavrpromo/sitelink.py ``SiteLink._archive_round``) asks the website for everything
marked, and this file writes it into ONE zip in DATA_DIR/site_archive, named by date and time
(site-2026-12-03_1800.zip). Nothing changed = no zip. The zip is read back and checked before the
website is told it may clear the marks (POST /api/sync/archive/ack), so nothing is lost if this PC
crashes half way: the website just offers the same rows again next time.

What is in a zip (opens with any zip program, without the bot or the website):
  index.json                      when, which website, and one line per item: who changed what, when
  wiki/<talent|group>/<key>/<version>.txt    a wiki page version as plain text (sections, info box rows,
                                             gallery captions), easy to read or copy from
  wiki/<talent|group>/<key>/<version>.json   the same version exactly as the website keeps it (for
                                             sending it back)
  edits/<id>.json                 a dashboard change (op + data), like the bot already receives
  pictures/<name>.webp            an uploaded picture (the website's re-saved copy)
  articles/<article>/<save>.txt   one save of a front page article (feature "articles", 2026-12-03) as
                                  plain text: title, section, byline, status, what the save did, the text
  articles/<article>/<save>.json  the same save exactly as the website gave it
  writers/<id>.json               Sen adding, changing or removing a writer, or a writer changing their
                                  byline and bio (``data`` = the writer after; {} = removed)

Sending back (``SiteArchive.wiki_versions``): when the website has fewer archived wiki versions than the
zips hold (a new Nanode, a lost volume), the link sends them all back (POST /api/sync/archive/return,
the website keeps only the ones it lacks) with their gallery pictures.

Kept for good for now (the plan's proposal: text forever, pictures 1 year; the owner hasn't decided).

Removing one person (``SiteArchive.forget``, 2026-12-03): when someone presses "Delete my sign-in data"
on the website, the website lists their Discord id in its next GET /api/sync/edits answer ("forget"),
SiteLink.tick calls ``forget``, and every old zip is rewritten with that id and their Discord name taken
out (who-made-it fields become ``REMOVED``; the changes themselves, a talent's wiki text and pictures,
stay, the same as on the website, whose page histories keep the changes but not the person). The id goes
on kv "site_forgotten" too, so zips written later are cleaned the same way (``write`` takes
``forgotten``). The owner can do the same by hand for a removal request: /server forget-archive. DATA_DIR/site_archive is packed by the
nightly backup like the rest of DATA_DIR (flavrpromo/backup.py SKIP_DIRS doesn't list it).

Who calls it: flavrpromo/sitelink.py (``SiteLink``, Discord half), made by flavrpromo/__main__.py.
The website side: vtuberhq-site vtuberhq/sync.py archive_* (its docs/SYNC.md "Archive"); keep both in step.
"""

from __future__ import annotations

import datetime as _dt
import io
import json
import logging
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional
from zoneinfo import ZoneInfo

log = logging.getLogger("flavrpromo.archive")

# the hours (bot's TZ) an archive round is due (plan: "midnight, 6 AM, noon, 6 PM Eastern")
ARCHIVE_HOURS = (0, 6, 12, 18)
PICTURE_RE = re.compile(r"^[0-9a-f]{32}\.webp$")
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ZIP_RE = re.compile(r"^site-\d{4}-\d{2}-\d{2}_\d{4}(-\d+)?\.zip$")
SNOWFLAKE_RE = re.compile(r"^[0-9]{15,21}$")      # a Discord id
# what a removed person's name becomes in the zips (``scrub``)
REMOVED = "(removed)"
# who-made-it fields in the website's rows (edits, pictures, wiki versions; vtuberhq-site docs/SYNC.md
# "The archive"): id field -> its name field ("" = none). Keep in step with what the website sends.
# "writer": the writer a writers/ row is about (their name isn't in it). An article's "byline" is the
# pen name readers saw on the public page, so it stays, like the website keeps it.
WHO_FIELDS = {"by": "by_name", "hidden_by": "hidden_name", "by_id": "by_name", "discord_id": "", "used_by": "",
              "writer": ""}
# the index.json lists that hold one line per item (``check`` counts them; zips made before articles
# came, 2026-12-03, have only the first three)
INDEX_LISTS = ("wiki", "edits", "pictures", "articles", "writers")


def index_items(index: Dict[str, Any]) -> int:
    """How many things an index.json lists (every INDEX_LISTS list it has)."""
    return sum(len(index.get(k) or []) for k in INDEX_LISTS)


def scrub(value: Any, ids: frozenset) -> Any:
    """``value`` (one row of the website's archive answer, or index.json) with every Discord id in
    ``ids`` taken out: an id field (WHO_FIELDS) holding one becomes "" and its name field REMOVED, and
    any other text that IS one of the ids becomes "" (a talent_link change's data, for example).
    Nested lists and objects are cleaned the same way. Used by SiteArchive.write and forget."""
    if isinstance(value, list):
        return [scrub(v, ids) for v in value]
    if isinstance(value, str):
        return "" if value in ids else value
    if not isinstance(value, dict):
        return value
    out = {k: scrub(v, ids) for k, v in value.items()}
    for id_field, name_field in WHO_FIELDS.items():
        if str(value.get(id_field, "")) in ids:
            out[id_field] = ""
            if name_field and name_field in out:
                out[name_field] = REMOVED
    return out


def next_slot(now: float, tz: ZoneInfo) -> float:
    """The next ARCHIVE_HOURS time after ``now`` (unix s), in ``tz``. Called by SiteLink after a round."""
    local = _dt.datetime.fromtimestamp(now, tz)
    for day in range(0, 2):
        d = local.date() + _dt.timedelta(days=day)
        for h in ARCHIVE_HOURS:
            at = _dt.datetime(d.year, d.month, d.day, h, 0, tzinfo=tz).timestamp()
            if at > now:
                return at
    return now + 6 * 3600          # not reached; a safe fallback


def page_text(row: Dict[str, Any]) -> str:
    """A wiki version as plain text for the zip (anyone can read it without the website)."""
    doc = row.get("doc") if isinstance(row.get("doc"), dict) else {}
    when = _dt.datetime.fromtimestamp(float(row.get("at") or 0), _dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"Wiki page: {row.get('kind')} {row.get('key')}", f"Version: {row.get('id')}",
             f"Saved: {when} by {row.get('by_name')} (Discord id {row.get('by')}; the page said: {row.get('by_label')})"]
    if row.get("note"):
        lines.append(f"Note: {row['note']}")
    if row.get("restored_from"):
        lines.append(f"Brought back version {row['restored_from']}")
    for key, text in (doc.get("sections") or {}).items():
        lines += ["", f"## {str(key).replace('_', ' ').capitalize()}", str(text)]
    facts = doc.get("facts") or {}
    if facts:
        lines += ["", "## Info box"] + [f"{str(k).replace('_', ' ').capitalize()}: {v}" for k, v in facts.items()]
    gallery = doc.get("gallery") or []
    if gallery:
        lines += ["", "## Gallery"] + [f"pictures/{g.get('name')}  {g.get('caption') or ''}".rstrip()
                                       for g in gallery if isinstance(g, dict)]
    return "\n".join(lines) + "\n"


def article_text(row: Dict[str, Any]) -> str:
    """One article save as plain text for the zip (anyone can read it without the website)."""
    when = _dt.datetime.fromtimestamp(float(row.get("at") or 0), _dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"Article {row.get('article')}: {row.get('title')}", f"Save: {row.get('id')} ({row.get('what')})",
             f"Saved: {when} by {row.get('by_name')} (Discord id {row.get('by')})",
             f"Byline: {row.get('byline')}", f"Section: {row.get('section')}",
             f"Group: {row.get('group') or '(none)'}", f"Status: {row.get('status')}", "", str(row.get("body") or "")]
    return "\n".join(lines) + "\n"


class SiteArchive:
    """DATA_DIR/site_archive: the zips. One per bot (flavrpromo/__main__.py), used by SiteLink."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def files(self) -> List[Path]:
        """The archive zips, oldest first (names sort by time)."""
        return sorted(p for p in self.folder.glob("site-*.zip") if ZIP_RE.match(p.name))

    def write(self, batch: Dict[str, List[Dict[str, Any]]], pictures: Dict[str, bytes], site: str,
              now: Optional[float] = None, tz: Optional[ZoneInfo] = None, forgotten: Iterable[str] = ()) -> Path:
        """Write one zip with ``batch`` (the website's archive answer: edits, pictures, wiki, already
        checked by SiteLink) and the picture files in ``pictures`` ({name: bytes}; a picture whose file
        couldn't be fetched is left out of the zip and out of the ack). Written to a side file, read back
        and checked (``check``), then renamed into place. Raises on any problem (nothing is acked then).
        ``forgotten``: Discord ids of people removed earlier (kv site_forgotten), taken out first (``scrub``)."""
        ids = frozenset(forgotten)
        if ids:
            batch = {k: scrub(v, ids) for k, v in batch.items()}
        now = time.time() if now is None else now
        stamp = _dt.datetime.fromtimestamp(now, tz or _dt.timezone.utc).strftime("%Y-%m-%d_%H%M")
        target = self.folder / f"site-{stamp}.zip"
        n = 2
        while target.exists():
            target = self.folder / f"site-{stamp}-{n}.zip"
            n += 1
        index = {"made": now, "website": site, "wiki": [], "edits": [], "pictures": [], "articles": [], "writers": []}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for w in batch["wiki"]:
                base = f"wiki/{w['kind']}/{w['key']}/{w['id']}"
                z.writestr(base + ".txt", page_text(w))
                z.writestr(base + ".json", json.dumps(w, ensure_ascii=False, indent=1))
                index["wiki"].append({k: w.get(k) for k in ("id", "kind", "key", "at", "by", "by_name", "by_label",
                                                            "note", "restored_from")} | {"file": base + ".txt"})
            for e in batch["edits"]:
                z.writestr(f"edits/{e['id']}.json", json.dumps(e, ensure_ascii=False, indent=1))
                index["edits"].append({k: e.get(k) for k in ("id", "at", "by", "by_name", "op", "status")}
                                      | {"file": f"edits/{e['id']}.json"})
            for p in batch["pictures"]:
                if p["name"] in pictures:
                    z.writestr(f"pictures/{p['name']}", pictures[p["name"]], compress_type=zipfile.ZIP_STORED)
                    index["pictures"].append(dict(p, file=f"pictures/{p['name']}"))
            for a in batch.get("articles", []):
                base = f"articles/{a['article']}/{a['id']}"
                z.writestr(base + ".txt", article_text(a))
                z.writestr(base + ".json", json.dumps(a, ensure_ascii=False, indent=1))
                index["articles"].append({k: a.get(k) for k in ("id", "article", "at", "by", "by_name", "byline",
                                                                "title", "status", "what")} | {"file": base + ".txt"})
            for w in batch.get("writers", []):
                z.writestr(f"writers/{w['id']}.json", json.dumps(w, ensure_ascii=False, indent=1))
                index["writers"].append({k: w.get(k) for k in ("id", "at", "by", "by_name", "writer")}
                                        | {"file": f"writers/{w['id']}.json"})
            z.writestr("index.json", json.dumps(index, ensure_ascii=False, indent=1))
        part = target.with_suffix(".part")
        part.write_bytes(buf.getvalue())
        self.check(part, index_items(index))
        part.replace(target)
        return target

    def forget(self, discord_id: str) -> Dict[str, int]:
        """Take one person out of every zip (see the top of this file): their Discord id and name in the
        index, the changes, the wiki versions and article saves (both the .json and the readable .txt,
        made again from the cleaned .json), the writer changes and the picture list. Each changed zip is written to a side file, read back and
        checked, then put in place of the old one; a zip that doesn't hold them is left as it is.
        Returns {"zips": zips changed, "files": files inside them changed}. Raises ValueError for
        something that isn't a Discord id. Called by SiteLink.tick (the website's "forget" list) and
        /server forget-archive (flavrpromo/bot.py)."""
        if not SNOWFLAKE_RE.match(discord_id or ""):
            raise ValueError("not a Discord id")
        ids = frozenset({discord_id})
        zips = files = 0
        for path in self.files():
            try:
                with zipfile.ZipFile(path) as z:
                    entries = [(info, z.read(info.filename)) for info in z.infolist()]
            except (OSError, zipfile.BadZipFile) as err:
                log.warning("Website archive %s can't be read, so it wasn't cleaned: %s", path.name, err)
                continue
            if not any(discord_id.encode() in data for _info, data in entries):
                continue                                    # they aren't in this zip at all
            # first the .json files (cleaned), then the wiki .txt next to each changed version made again
            new: Dict[str, bytes] = {}
            for info, data in entries:
                if not info.filename.endswith(".json"):
                    continue
                try:
                    before = json.loads(data)
                except ValueError:
                    continue
                clean = scrub(before, ids)
                if clean != before:
                    new[info.filename] = json.dumps(clean, ensure_ascii=False, indent=1).encode()
                    if info.filename.startswith("wiki/"):
                        new[info.filename[:-5] + ".txt"] = page_text(clean).encode()
                    elif info.filename.startswith("articles/"):
                        new[info.filename[:-5] + ".txt"] = article_text(clean).encode()
            changed = len(new)
            out = [(info, new.get(info.filename, data)) for info, data in entries]
            if not changed:
                continue
            index = json.loads(dict((i.filename, d) for i, d in out)["index.json"])
            part = path.with_suffix(".part")
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
                for info, data in out:
                    z.writestr(info, data, compress_type=info.compress_type)
            self.check(part, index_items(index))
            part.replace(path)
            zips += 1
            files += changed
        log.info("Website archive: Discord id %s taken out of %d zip(s)", discord_id, zips)
        return {"zips": zips, "files": files}

    @staticmethod
    def check(path: Path, items: int) -> None:
        """Read a zip back from disk: every file's checksum (testzip), and the index lists ``items``
        things. Raises ValueError when it doesn't hold up (plan: "written and readable")."""
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad is not None:
                raise ValueError(f"{path.name}: {bad} is damaged")
            index = json.loads(z.read("index.json"))
            got = index_items(index)
            if got != items:
                raise ValueError(f"{path.name}: index lists {got} things, expected {items}")

    def _read(self) -> Iterator[tuple]:
        """(zip file, open ZipFile) for every zip that opens; a damaged one is logged and skipped."""
        for path in self.files():
            try:
                with zipfile.ZipFile(path) as z:
                    yield path, z
            except (OSError, zipfile.BadZipFile) as err:
                log.warning("Website archive %s can't be read: %s", path.name, err)

    def wiki_count(self) -> int:
        """How many different wiki versions the zips hold (SiteLink compares it with the website's). A
        version counts once even if two zips hold it (a round whose ack never reached the website
        offers the same rows again next time); the same page, time and person = the same version, the
        rule the website uses too (vtuberhq store.return_wiki_rev)."""
        seen = set()
        for _path, z in self._read():
            try:
                for w in json.loads(z.read("index.json")).get("wiki", []):
                    seen.add((w.get("kind"), w.get("key"), w.get("at"), w.get("by")))
            except (KeyError, ValueError, AttributeError):
                continue
        return len(seen)

    def wiki_versions(self) -> Iterator[Dict[str, Any]]:
        """Every archived wiki version, oldest zip first, exactly as the website gave it (for sending back)."""
        for _path, z in self._read():
            for name in z.namelist():
                if name.startswith("wiki/") and name.endswith(".json"):
                    try:
                        yield json.loads(z.read(name))
                    except ValueError:
                        continue

    def picture(self, name: str) -> Optional[bytes]:
        """A picture's bytes from the newest zip that holds it, or None."""
        if not PICTURE_RE.match(name or ""):
            return None
        for path in reversed(self.files()):
            try:
                with zipfile.ZipFile(path) as z:
                    return z.read(f"pictures/{name}")
            except KeyError:
                continue
            except (OSError, zipfile.BadZipFile) as err:
                log.warning("Website archive %s can't be read: %s", path.name, err)
        return None
