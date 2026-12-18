"""
The website link (owner 2026-12-03, plan doc "FlaVR Promo on 5 Discord servers"; docs/SITE_LINK.md).

The website (sensokasucks/vtuberhq-site, vtuberhq.com and test.vtuberhq.com) shows each server's
groups, talents and their promos on a signed-in dashboard where talents, server managers and the owner
can change them. This file is the bot's half of that link. **The connection always starts here**: the
website never calls this PC. Every SITE_EVERY_SEC seconds it

  1. asks the website for changes made there         GET  /api/sync/edits
  2. checks each one AGAIN and saves it or refuses it (``EditApplier``; the website checked too, but a
     broken-into website must not be able to write whatever it likes into this database)
  3. says which ones it saved or refused              POST /api/sync/edits/ack
     (and which people from the answer's "forget" list it took out of the archive zips: ``_forget``)
  4. sends the newest data when anything changed      POST /api/sync/snapshot (``build_snapshot``)

Every request is signed with SITE_SYNC_KEY exactly as the website checks it (vtuberhq/sync.py, its
docs/SYNC.md): header X-VHQ-Time (unix seconds) and X-VHQ-Signature = hex HMAC-SHA256 of
"<time>\\n<METHOD>\\n<path with query>\\n" + body. The TEST website also sits behind Cloudflare Access,
so the test stack sends an Access service token too (SITE_ACCESS_ID / SITE_ACCESS_SECRET).

What the website gets (the push format in vtuberhq-site docs/SYNC.md; keep both in step):
  servers  every server this bot serves (store.servers); the TEST stack marks its own server "test"
  groups   each server's groups (flavrpromo/groups.py, per server), with what the website set on them:
           blurb and the group page extras (2026-12-03): discord (the "Join our Discord" invite, "" =
           no button), mascot_name, mascot_lines, mascot_picture, and scheme (the group's colour scheme
           on the website, "" = the website's own; added 2026-12-03 too). Group keys are one list for the whole
           website (they become subdomains): the home server's keep their key ("flavr"), every other
           server's get "-" + the last 4 digits of its id ("main-4821"). ``site_key`` / ``GroupMap``.
  talents  the master list (store.everyone), id = people.id, with the groups of every server that
           follows them and doesn't hide them, discord_id = people.discord_user (so they get "My page"),
           tagline / bio (people columns), promos = their merch rows (flavrpromo/merch.py), every field,
           id = merch.id as text ("12"); promos made on the website have ids starting "s-" until the
           next push. The promo object (agreed with the "My promos page" work on the website,
           2026-12-03): id, kind, title (= name), url (= link, "" allowed), line, code, picture, starts,
           ends, days (list of dates), label, hosts_ok, hidden.
  talent page facts (2026-12-03, the website's public talent and group pages; ``_facts``):
           x_handle, x_feed (people.x_feed), main_platform, links (people.links: the talent's own links,
           any https site), channels (their Twitch / YouTube / Kick accounts as links; since 2026-12-12 each
           also "id" = accounts.id and "typed" = the handle as typed, for the website's Stream channels
           editor, edit talent_channels), signoffs (signoffs
           table: [{line, emoji}]), games (most-streamed in the last GAMES_DAYS days), live (the open
           stream or null), streams (planned: platform schedules + /friend schedule weekly times for
           the next AHEAD_DAYS days, collab = a confirmed collab), past (finished in the last
           BEHIND_DAYS days, url = the VOD when there is one). Times are unix seconds.
  counts (Sen 2026-12-16, the website's goals + Channel numbers; flavrpromo/counts.py ``for_site``): checked,
           twitch_followers, youtube_subs (None = unknown / hidden), minutes + streams {week, month, year, all};
           null for someone with nothing to show.
  videos (Sen 2026-12-10, the website's feature "videos"; ``_videos``) uploads (their recent videos,
           Shorts, played premieres, Twitch highlights) and series (automatic game playthroughs from their
           VODs + the playlists / hand-linked videos they set up on the website's My series page;
           flavrpromo/series.py); live / streams / past carry "premiere" (a YouTube premiere, store.premiere_ids)
  pictures (2026-12-03) picture, banner, schedule_picture: names of pictures uploaded on the website
           ("<32 hex>.webp"; people.picture / banner / schedule_pic), schedule_until (people.schedule_until)
  community (2026-12-03, ``_community``) the community calendar's streams (flavrpromo/promo.py) of the
           people who said yes to the website (/community website, or community_public below), for the
           page of the home server's "community" group: [{group, talent (people.id of the poster when
           they are a linked talent, else ""), platform, name (the platform channel's name, never the
           poster's Discord name), title, game, url, at, end, state live / planned / past}], from
           BEHIND_DAYS back to AHEAD_DAYS ahead, at most COMMUNITY_MAX. Talents also get
           community_public (their own yes), for the tick box on their website page.
  tz       the bot's TZ (the website's default time zone for its group pages)
  edits_through  the newest website change already handled (kv "site_edits_through"), so the website
           stops laying it over the pushed data.

Who may make which change (``EditApplier.check``), the same rules as the website:
  group_update                 the owner (OWNER_ID), or Manage Server in the group's server
                               (title, blurb, colour, discord, mascot_name, mascot_lines, mascot_picture, scheme)
  talent_update (name, tagline, bio, x_handle, x_feed, links, signoffs, facts = the Fact file, FACT_LIMITS,
  with "pronoun" = how the hosts refer to the talent, PRONOUNS (one pick or a mix like "she/they");
                end_wait = minutes offline before their stream ends, 0 = the bot's END_GRACE_MIN),
  promo_add / promo_update / promo_remove   the owner, the talent themselves
                               (people.discord_user), or Manage Server in a server that follows them
  promo_hide                   the owner or Manage Server in a server that follows them
  talent_picture               like talent_update (the talent, a manager, the owner)
  talent_link                  the owner or Manage Server in a server that follows them (the same as
                               /talent link), never to an account already linked to someone else.
  talent_add                   (group "independent" = the home server's Friends, INDEPENDENT_KEY)
                               the owner, or Manage Server in the group's server (the website admin's
                               Talents page, 2026-12-10): follow a new talent there, like /friend add
                               (``_talent_add``)
  talent_email_link            like talent_link (owner or a manager): the website's email sign-in ("m" + 16
                               hex) for that talent, kept in kv EMAIL_LINKS_KEY, never as discord_user.
  by = an email person         only talent_update / promo_add / promo_update / promo_remove / talent_picture
                               (EMAIL_OPS) of the ONE talent linked to them; nothing else.
  series_add / series_update / series_remove / series_hide   like talent_update (the talent, a manager,
                               the owner, or the talent's email sign-in): the website's My series page
                               (flavrpromo/series.py; series_hide only for automatic playthroughs)
  series_episodes              (Sen 2026-12-11) the same people: one series' episode order + the talent's
                               own numbers / titles / left-out episodes (kv series.FIXES_KEY), sent back with
                               the series; the website applies them
  stream_games                 (Sen 2026-12-11) the same people: the games of one stream (kv
                               series.STREAM_GAMES_KEY), pushed as "games" (``_games_for``)
  stream_collab                (Sen 2026-12-11) the same people: one stream marked a collab (or not) with
                               who, followed people and anyone else; kept as a confirmed hand-made collab
                               (flavrpromo/collabs.py, like /collab add), pushed as "collab_with"
  games_recheck                ONLY the owner: look up every game without a cover again (kv RECHECK_KEY)
  SHARED_TALENT_OPS            (helper scan 2026-12-17) talent_update, talent_picture, talent_link,
                               talent_email_link, talent_channels and promo_add / update / remove of a talent
                               MORE than one server follows: only the talent or the owner, never a manager
                               (``_may_change_shared``, like bot.SHARED_FACTS). A hide / show again still may.
  talent_status                (Sen 2026-12-16, website feature "status", ``_talent_status``) do="state": the
                               talent (or their email sign-in), a manager of one of their servers, the owner;
                               only a manager or the owner takes someone OUT of "graduated" (kv
                               talent_status.STATUS_KEY; the watcher skips hiatus / graduated people).
                               do="independent": the talent, the owner or the left group's manager; they move
                               to that server's Friends list. do="move": both groups' managers approved on the
                               website (approved_by from / to, each checked again), ``by`` is one of them.
  community_public             ONLY the talent themselves (people.discord_user = by), not the owner and
                               not a manager: it is that person's own yes (flavrpromo/promo.py PUBLIC_KEY)
                               ``by`` is the manager even when the person accepted an invite link.
A manager hiding a talent's change on the website arrives as an ordinary talent_update / talent_picture
that puts the old values back, with "hides": <website change id> ("shows" for Show again); only logged.
Manage Server is asked of Discord itself at that moment (``may_manage`` in flavrpromo/bot.py's half:
the member's permissions in that server), so a manager who lost the role can't change anything even
if the website still thinks they can.

Runs in the DISCORD half (PROMO_ROLE discord or all; flavrpromo/__main__.py starts ``SiteLink.run``
after the bot is ready), because checking a manager needs Discord. Off while SITE_URL or SITE_SYNC_KEY
is empty. The data half never touches it.

Automatic pictures (Sen 2026-12-10, ``AutoPictures``): the push also names pictures this bot makes or copies
(a talent's "auto_picture" = channel avatar, each stream's "thumb", a finished stream's "recap" = the
host's wrap picture, a group's "board" = the week board with clickable "spots"); they are sent like a
returned picture once the website lists them as missing (``_send_auto``). vtuberhq-site docs/SYNC.md
"Automatic pictures" has the fields: keep the two in step.

Pictures: the website keeps the files. This bot keeps a copy of every picture its data uses in
DATA_DIR/site_pictures (``PictureCopies``; packed by the nightly backup like the rest of DATA_DIR):
after each push it downloads the ones it lacks (GET /api/sync/picture/<name>), and sends back any the
website says it lost ("missing_pictures" in the push answer; POST /api/sync/picture/<name>?kind=), so a
new Nanode fills itself again. A copy no talent uses any more is deleted after COPY_KEEP_DAYS.

Archive (plan doc "Archive of site changes", flavrpromo/archive.py): at midnight, 6 AM, noon and 6 PM
(the bot's TZ) a round also collects every save the website marked "to archive" (GET /api/sync/archive),
writes them into one zip in DATA_DIR/site_archive, reads it back, and only then tells the website
(POST /api/sync/archive/ack). If the website holds fewer archived wiki versions than the zips, it sends
them back (POST /api/sync/archive/return) with their gallery pictures.

kv keys (all "site_", in store.SHARED_KEYS: one value for the whole bot):
  site_edits_through  int, newest website edit id handled
  site_edits_answered {edit id: "" saved / why refused}, the newest ANSWERED_KEEP, so a change that comes again
                      (its ack failed) is answered again instead of saved twice (helper scan 2026-12-17)
  site_promo_ids      {"s-…": merch id}: promos made on the website, so an update, Remove or Hide of one
                      that arrives before the next push still finds its row
  site_status         {"pushed": unix s, "pulled": unix s, "error": "", "talents": n}: for /status
  site_forgotten      [Discord ids] taken out of the archive zips (``forget_person``); later zips leave
                      them out too
  site_archive        {"next": unix s of the next round, "last": unix s, "file": newest zip name,
                       "items": n in it, "returned": n sent back last time, "error": ""}
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from . import groups
from .platforms import handle_ok        # what a typed channel name may look like
from .store import PLATFORMS, Store
from .watcher import END_WAIT_KEY, END_WAIT_MAX, END_WAIT_MIN    # each talent's own stream-end wait (talent_update "end_wait")
from .watcher import _vod_links, is_vod_of      # a stream's VOD on every platform (past item "vods", _vods_of)

log = logging.getLogger("flavrpromo.sitelink")

PUSH_AT_LEAST = 300          # seconds: send the data again after this long even when nothing changed
                             # (the website calls data older than 10 minutes stale: vtuberhq dash_pages.sync_chip)
TIMEOUT = 30                 # seconds for one request to the website
MAX_KEY = 31                 # the website's group key limit (vtuberhq/groups.py KEY_RE: 1 + 30)
SNOWFLAKE_RE = re.compile(r"^[0-9]{15,21}$")
# A website email sign-in's id ("m" + 16 hex; vtuberhq-site feature "emailtalents", docs/SYNC.md
# talent_email_link). Such a person has no Discord account: they may only change the ONE talent the
# website linked them to (kv EMAIL_LINKS_KEY), never act as a manager or the owner.
EMAIL_PERSON_RE = re.compile(r"^m[0-9a-f]{16}$")
EMAIL_LINKS_KEY = "site_email_people"     # kv {talent id (str): email person id}; shared (store.SHARED_KEYS "site_")
# what an email-linked talent may do on their own page (the talent's own edits; community_public stays
# Discord-only because the community calendar is made of Discord posts, keyed by the Discord id)
EMAIL_OPS = ("talent_update", "promo_add", "promo_update", "promo_remove", "talent_picture",
             "series_add", "series_update", "series_remove", "series_hide", "series_episodes", "stream_games",
             "stream_collab", "talent_channels",
             # --- talent status (thread 2): only do="state" / "independent" from an email sign-in (_talent_status)
             "talent_status")
# Edits about a streamer's ONE shared record (details, pictures, channels, promos, and which Discord or email
# account IS the talent): while more than one server follows them, a manager may not make these, only the
# talent or the owner (EditApplier._may_change_shared, helper scan 2026-12-17). The same list as
# bot.SHARED_FACTS on Discord (/friend edit, drop, main, x, schedule, promo add / remove) plus the account
# links, which Discord's /talent link keeps for the owner too. Left with managers: the hides (promo_hide,
# series_hide, and a talent_update that only puts old values back, "hides" / "shows"), which keep something off the
# website, and series / stream games / collabs, which have no shared Discord command. Keep in step with
# EditApplier.apply and bot.SHARED_FACTS.
SHARED_TALENT_OPS = ("talent_update", "talent_picture", "talent_link", "talent_email_link", "talent_channels",
                     "promo_add", "promo_update", "promo_remove")
PROMO_ID_RE = re.compile(r"^([0-9]{1,12}|s-[0-9a-f]{10})$")      # the bot's merch.id, or one the website made
# the website's limits (vtuberhq/sitedata.py); this side uses the bot's own where they are tighter
NAME_MAX, TAGLINE_MAX, BIO_MAX = 60, 80, 300
TALENT_HANDLE_MAX = 100      # a talent_add's channel as typed (the website's dashboard.HANDLE_MAX)
TITLE_MAX = 40               # a group's name (flavrpromo/groups.py keeps 40)
PROMO_URL_MAX = 300          # the website's limit for a promo link / picture link
# talent page facts (``_facts``); the website keeps at most MAX_STREAMS 30 / MAX_PAST 14 / MAX_GAMES 10
# per talent (vtuberhq/sitedata.py), so this side never sends more
AHEAD_DAYS = 8               # planned streams this far ahead
BEHIND_DAYS = 8              # finished streams this far back
GAMES_DAYS = 90              # games counted over this many days
MAX_STREAMS, MAX_PAST, MAX_GAMES = 30, 14, 8
# the website's talent page (Sen 2026-12-10): games in one wrap card's "Played", VODs under one game,
# genres per game. Limits = vtuberhq-site sitedata MAX_PLAYED / MAX_GAME_VODS / MAX_GENRES.
MAX_PLAYED, MAX_GAME_VODS, MAX_GENRES = 6, 3, 3
PARTNER_DAYS, MAX_PARTNERS = 90, 6   # "Streams with": collabs this far back, at most this many people
MAX_PARTNERS_ALL = 40               # the collab web's "partners_all" (every collab ever): the website's limit
GAME_LOOKUPS_PER_ROUND = 3   # IGDB look-ups for the website's games per round (gameinfo keeps each 30 days)
GAME_RECHECK_PER_ROUND = 8   # ... while the site admin's "Look for game covers again" runs (kv RECHECK_KEY)
RECHECK_KEY = "site_games_recheck"   # kv {"at": when asked, "asked": [game names done]}; shared ("site_")
UPLOADS_DAYS, MAX_UPLOADS = 60, 12   # the website's Uploads row: this far back, at most this many (sitedata.MAX_UPLOADS)
MAX_SERIES = 16              # series per talent in one push (playthroughs + their own; sitedata.SERIES_MAX)
# episodes per series sent with a picture (the newest ones). Every episode sent since Sen 2026-12-11 (the 13th of
# a playlist showed only its number); AUTO_PER_ROUND still keeps the fetching to a few pictures a round
EP_THUMBS = 60               # = series.MAX_EPISODES
GAMES_PER_STREAM = 4         # games one stream may name on the website (vtuberhq-site sitedata.GAMES_PER_STREAM)
MAX_CHANNELS = 9             # channels one talent may have (website sitedata.MAX_CHANNELS, edit talent_channels)
CHANNEL_HANDLE_MAX = 100     # one channel as typed (website dashboard.HANDLE_MAX, the same as TALENT_HANDLE_MAX)
MAX_COLLAB_WITH = 8          # people one stream's collab names (website sitedata.MAX_COLLAB_WITH, edit stream_collab)
COMMUNITY_MAX = 100          # community streams in one push (the website keeps sitedata.COMMUNITY_MAX 100)
TITLE_LEN, GAME_LEN = 140, 80   # the website's stream title / game name limits
LINK_LABEL_MAX, MAX_LINKS = 30, 12   # the talent's own links (website sitedata.LINK_LABEL_MAX / MAX_LINKS)
X_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
# the website's Fact file (feature "facts", Sen 2026-12-12; ``EditApplier._facts``): its keys and their limits in
# letters. Must stay the same as vtuberhq-site sitedata.FACT_LIMITS / FACT_KEYS (docs/SYNC.md "facts").
FACT_LIMITS = {"debut": 10, "birthday": 5, "fan_name": 40, "hashtag": 40, "mark": 16,
               "art_by": 60, "art_url": PROMO_URL_MAX, "rig_by": 60, "rig_url": PROMO_URL_MAX, "pronoun": 12}
# "pronoun" (Sen 2026-12-15: "it's just hard for the ai host to guess that going by internet screen names"): how the
# hosts should refer to the talent, one of PRONOUNS ("" = not said: the hosts then use the name or "they"). The
# talent picks it on the website's My page; flavrpromo/kobold.py ``pronoun_note`` tells KoboldCpp. Never shown
# publicly. A website from before this key sends the Fact file without it (FACT_OPTIONAL): taken as "".
# Sen 2026-12-16: the website's pick became tick boxes "so they can mix/match", so the value is the ticked
# PRONOUN_PICKS in this fixed order joined by "/" ("she/they", "she/he/they"); one pick reads as before.
PRONOUN_PICKS = ("she", "he", "they")      # the same boxes as vtuberhq-site sitedata.PRONOUN_PICKS
# every value the key may hold ("" + each mix, 8 in all); the same list as vtuberhq-site sitedata.PRONOUNS
PRONOUNS = tuple("/".join(v for n, v in enumerate(PRONOUN_PICKS) if bits >> n & 1)
                 for bits in range(1 << len(PRONOUN_PICKS)))
FACT_OPTIONAL = ("pronoun",)
DEBUT_RE = re.compile(r"^(19[89]\d|20\d\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
BIRTHDAY_RE = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
HASHTAG_RE = re.compile(r"^[^\W]{1,40}$")         # letters, digits and _ in any script (the website's rule)
MATCH_WINDOW = 2 * 3600      # a planned time this close to a real start (or a collab row) is the same stream
# a picture the website made: 32 hex digits + ".webp" (vtuberhq-site sitedata.PICTURE_NAME_RE)
PICTURE_NAME_RE = re.compile(r"^[0-9a-f]{32}\.webp$")
# a group's website colour scheme key in a group_update (groups.EXTRAS "scheme"): only its shape is
# checked here; the website knows the list (vtuberhq-site vtuberhq/themes.py KEY_RE: keep the same)
SCHEME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
# talent_picture's "kind" -> people column (website sitedata.PICTURE_FIELDS / pictures.KINDS: keep in step)
PICTURE_FIELDS = {"picture": "picture", "banner": "banner", "schedule": "schedule_pic"}
COPIES_PER_ROUND = 10        # pictures downloaded / sent back per round at most (the rest next round)
COPY_KEEP_DAYS = 365         # an unused picture copy is kept this long (plan doc archive: "pictures 1 yr")
MAX_PICTURE = 8 * 1024 * 1024    # bytes: the website's upload limit (pictures.MAX_UPLOAD)
# automatic pictures (Sen 2026-12-10, ``AutoPictures``): copies of platform pictures and pictures this bot draws
AUTO_PER_ROUND = 12          # platform pictures fetched into DATA_DIR/site_auto per round at most
AUTO_KEEP_DAYS = 14          # an automatic picture nothing asked for this long is deleted
LIVE_THUMB_EVERY = 1800      # seconds: a live stream's thumbnail is taken again this often (a new name)
# the website kinds of the automatic pictures (vtuberhq-site pictures.AUTO_KINDS + "picture" for the avatar)
AUTO_KINDS = {"auto_picture": "picture", "thumb": "thumb", "recap": "recap", "board": "board"}
ARCHIVE_BATCHES = 20         # archive answers per round at most (the website sends 200 of each kind per answer)
# website changes already handled, by id ("" saved / the refusal), so a change that comes again because its
# ack never arrived isn't saved twice (SiteLink.tick / _answered). Per bot, like site_edits_through.
ANSWERED_KEY = "site_edits_answered"
ANSWERED_KEEP = 2000
RETURN_BATCH = 100           # wiki versions per send-back request (the website's sync.RETURN_BATCH)


# --- fan Discord card (website feature "fancard", vtuberhq-site thread 3, Sen 2026-12-16; docs/SITE_LINK.md
# "Discord invites"). The website lists the invite codes it shows in its edits answer ("invites"); the Discord
# half looks each up with Discord's public invite look-up (with counts, discord.py fetch_invite) at most once per
# INVITE_EVERY and sends name, counts, "ok" and the server picture (an automatic picture, kind "guild") in the
# push ("invites"). The website itself never contacts Discord. Keep the fields in step with vtuberhq-site
# fancard.clean_invites and docs/SYNC.md "invites". ---
INVITES_KEY = "site_invites"            # kv {code: {"name", "members", "online", "ok", "checked", "icon_url"}}; shared ("site_")
INVITE_CODES_KEY = "site_invite_codes"  # kv [codes] the website's newest edits answer listed (what the push covers)
INVITE_EVERY = 6 * 3600                 # seconds between two look-ups of the same invite
INVITE_RETRY = 3600                     # seconds before a look-up that failed (network, rate limit) is tried again
INVITE_LOOKUPS_PER_ROUND = 5            # look-ups per round at most (Discord rate-limits invite look-ups)
INVITE_CODE_RE = re.compile(r"^[A-Za-z0-9-]{2,32}$")      # = vtuberhq-site fancard.CODE_RE
MAX_INVITES = 200                       # = vtuberhq-site fancard.MAX_INVITES
# --- end fan Discord card ---


def signature(key: str, stamp: str, method: str, path_qs: str, body: bytes) -> str:
    """The X-VHQ-Signature value; the same function as vtuberhq/sync.py ``signature`` on the website."""
    msg = f"{stamp}\n{method.upper()}\n{path_qs}\n".encode() + body
    return hmac.new(key.encode(), msg, hashlib.sha256).hexdigest()


def site_key(key: str, server_id: int, home: int) -> str:
    """A group's key on the website: as it is for the home server, "<key>-<last 4 digits>" for others
    (cut so the whole stays within the website's 31 characters)."""
    if int(server_id) == int(home):
        return key[:MAX_KEY]
    tail = "-" + str(server_id)[-4:]
    return key[:MAX_KEY - len(tail)].rstrip("-") + tail


class GroupMap:
    """Website group key <-> (server id, group key) for every server, built from the current groups.
    Used by ``build_snapshot`` (to name groups) and ``EditApplier`` (to find the group an edit means)."""

    def __init__(self, store: Store):
        self.by_site: Dict[str, Tuple[int, str]] = {}
        self.info: Dict[str, Dict[str, Any]] = {}
        self.server_names: Dict[int, str] = {}
        home = store.server
        rows = store.servers()
        if home and not any(int(r["id"]) == home for r in rows):
            rows.insert(0, {"id": home, "name": ""})        # home before the bot first saw it in Discord
        for s in rows:
            sid = int(s["id"])
            self.server_names[sid] = s.get("name") or str(sid)
            with store.as_server(sid):
                for key, g in groups.all_groups().items():
                    sk = site_key(key, sid, home)
                    if sk in self.by_site:          # two keys that cut down the same: first one wins
                        continue
                    self.by_site[sk] = (sid, key)
                    self.info[sk] = g

    def of(self, server_id: int, key: str) -> Optional[str]:
        return next((sk for sk, v in self.by_site.items() if v == (int(server_id), key)), None)


def _promo(row: Dict[str, Any]) -> Dict[str, Any]:
    """One merch row as a website promo (the promo object at the top of this file)."""
    from .merch import days_of, label_of     # merch.py imports discord: only load it when needed
    return {"id": str(row["id"]), "kind": row["kind"], "title": str(row["name"]),
            "url": str(row.get("link") or "")[:PROMO_URL_MAX], "line": row.get("line") or "",
            "code": row.get("code") or "", "picture": str(row.get("picture") or "")[:PROMO_URL_MAX],
            "starts": row.get("starts") or "", "ends": row.get("ends") or "", "days": days_of(row),
            "label": label_of(row), "hosts_ok": bool(row.get("hosts_ok")), "hidden": bool(row.get("hidden"))}


def channel_url(acc: Dict[str, Any]) -> str:
    """A platform account (accounts row) as a link to the channel, or "" for an odd one."""
    handle = str(acc.get("handle") or "").strip()
    pid = str(acc.get("platform_id") or "")
    if not handle and not pid:
        return ""
    if acc["platform"] == "twitch":
        return f"https://twitch.tv/{handle.lstrip('@')}"
    if acc["platform"] == "kick":
        return f"https://kick.com/{handle.lstrip('@')}"
    if acc["platform"] == "youtube":
        if handle.startswith("@"):
            return f"https://www.youtube.com/{handle}"
        if pid.startswith("UC"):
            return f"https://www.youtube.com/channel/{pid}"
        return f"https://www.youtube.com/@{handle}"
    return ""


def _json_dict(text: Any) -> Dict[str, Any]:
    """A JSON object column (people.facts), or {} when empty or not readable."""
    try:
        value = json.loads(text or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _json_list(text: Any) -> List[Any]:
    try:
        value = json.loads(text or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _vods_of(row: Dict[str, Any]) -> List[Dict[str, str]]:
    """A finished stream's VOD on every platform it has one on, as [{"platform", "url"}] in store.PLATFORMS order
    (YouTube, Twitch, Kick; the website puts them in its own order), for the push's past item "vods" (vtuberhq-site docs/SYNC.md; the website's VOD card
    shows one link per platform, Sen 2026-12-16). From sessions.vod_links (Watcher.find_vods and friends) plus the
    main vod_url, so streams saved before vod_links existed still give their one VOD. Only real VOD links
    (``watcher.is_vod_of``), at most one per platform. Called by ``_facts`` for each past row."""
    links = _vod_links(row)
    main = str(row.get("vod_url") or "")
    for p in PLATFORMS:
        if p not in links and is_vod_of(p, main):
            links[p] = main
    return [{"platform": p, "url": links[p]} for p in PLATFORMS if p in links and is_vod_of(p, links[p])]


def _facts(store: Store, now: float, tz_name: str, auto: Optional["AutoPictures"] = None) -> Dict[int, Dict[str, Any]]:
    """The talent page facts of every person (top of this file), by person id. One set of queries for
    the whole master list (Store.site_facts), so a push stays cheap with many talents. ``auto``: the
    automatic pictures (each stream's "thumb", a finished one's "recap"); None = none sent."""
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")
    raw = store.site_facts(now, AHEAD_DAYS * 86400, BEHIND_DAYS * 86400, now - GAMES_DAYS * 86400)
    out: Dict[int, Dict[str, Any]] = {}
    # premieres (Sen 2026-12-10: "premieres on the calendar as their own kind"): YouTube videos the watcher
    # saw as premieres; a stream / waiting room with one of these ids is marked "premiere" for the website
    from .series import youtube_id
    prem = store.premiere_ids()

    def is_premiere(url: str, key: str = "") -> bool:
        return bool(prem) and ((key in prem) or (youtube_id(url or "") in prem))

    def one(pid: int) -> Dict[str, Any]:
        return out.setdefault(int(pid), {"live": None, "streams": [], "past": [], "games": [], "signoffs": []})

    # the games talents named themselves on the website's My streams (Sen 2026-12-11, kv series.STREAM_GAMES_KEY)
    from . import series as _series
    named = _series.stream_games(store)

    # confirmed collabs (flavrpromo/collabs.py: the owner's, and since Sen 2026-12-11 the talents' own from the
    # website's My streams, edit stream_collab): every live / planned / finished stream gets "collab" (gold) and
    # "collab_with" (who, ``_collab_with``)
    try:
        confirmed = store.collabs_between(now - BEHIND_DAYS * 86400 - MATCH_WINDOW, now + AHEAD_DAYS * 86400, "confirmed")
    except Exception:            # an older database without collabs: no gold marks, nothing else lost
        confirmed = []

    # a tagged name that IS someone on the master list (a talent named on My streams who had no stream at that
    # time becomes a tag in collabs.add) still links to their page: normalised name -> person id
    from .collabs import norm as _norm
    by_name = {_norm(p["name"]): int(p["id"]) for p in store.everyone()}

    def games_of(item: Dict[str, Any], pid: int, at: float) -> Dict[str, Any]:
        item = _games_for(item, named.get(str(pid), []), at)
        withs = _collab_with(confirmed, int(pid), at, by_name)
        item.update(collab=withs is not None, collab_with=withs or [])
        return item

    started: Dict[int, List[float]] = {}
    for r in raw["open"]:
        f = one(r["person_id"])
        started.setdefault(int(r["person_id"]), []).append(float(r["started_at"]))
        if f["live"] is None:
            f["live"] = games_of({"title": (r.get("title") or "")[:TITLE_LEN], "url": r.get("url") or "",
                                  "game": (r.get("game") or "")[:GAME_LEN], "since": int(r["started_at"]),
                                  "platforms": _json_list(r.get("platforms")),
                                  "thumb": _thumb(auto, r.get("thumb") or "", live=True),
                                  "premiere": is_premiere(r.get("url") or "")}, r["person_id"], float(r["started_at"]))
    # each finished stream's games in the order played, minutes each, a game played twice in a row
    # counted once ("Just Chatting 17 min → Overwatch 5 h 42 min" on the website's wrap cards)
    played: Dict[int, List[Dict[str, Any]]] = {}
    for g in raw.get("played", []):
        rows = played.setdefault(int(g["session_id"]), [])
        mins = max(0, int((float(g["ended_at"] or g["started_at"]) - float(g["started_at"])) // 60))
        name = str(g["game"])[:GAME_LEN]
        if rows and rows[-1]["game"].lower() == name.lower():
            rows[-1]["min"] += mins
        else:
            rows.append({"game": name, "min": mins})
    for r in raw["past"]:
        started.setdefault(int(r["person_id"]), []).append(float(r["started_at"]))
        f = one(r["person_id"])
        if len(f["past"]) < MAX_PAST:
            f["past"].append(games_of({"at": int(r["started_at"]), "end": int(r["ended_at"] or 0),
                              "title": (r.get("title") or "")[:TITLE_LEN], "game": (r.get("game") or "")[:GAME_LEN],
                              "url": r.get("vod_url") or r.get("url") or "",
                              "thumb": _thumb(auto, r.get("vod_thumb") or r.get("thumb") or ""),
                              "recap": auto.use(recap_key(r["id"])) if auto is not None and r.get("id") else "",
                              "played": played.get(int(r["id"]), [])[:MAX_PLAYED] if r.get("id") else [],
                              "peak": int(r.get("viewers") or 0),
                              "vods": _vods_of(r),
                              "premiere": is_premiere(r.get("vod_url") or r.get("url") or "")},
                                      r["person_id"], float(r["started_at"])))
    # planned: the platforms' schedules, then the hand-set weekly times on the days ahead
    planned = [dict(r) for r in raw["planned"]]
    today = datetime.fromtimestamp(now, tz).date()
    for m in raw["manual"]:
        for n in range(-1, AHEAD_DAYS):
            d = today + timedelta(days=n)
            if (d.weekday() + 1) % 7 != int(m["weekday"]):          # manual_schedule: 0 = Sunday
                continue
            at = datetime(d.year, d.month, d.day, int(m["minute"]) // 60, int(m["minute"]) % 60, tzinfo=tz).timestamp()
            planned.append({"person_id": m["person_id"], "at": at, "title": m.get("title") or "", "game": "",
                            "url": "", "platform": m.get("platform") or ""})
    for r in sorted(planned, key=lambda r: float(r["at"])):
        pid, at = int(r["person_id"]), float(r["at"])
        if at < now - 6 * 3600 or at >= now + AHEAD_DAYS * 86400:
            continue
        if any(abs(at - st) < MATCH_WINDOW for st in started.get(pid, [])):
            continue                     # it happened (or is on now): the real stream shows instead
        f = one(pid)
        if any(abs(at - s["at"]) < 1800 for s in f["streams"]):
            continue                     # the same stream on a second platform, or a weekly time twice
        if len(f["streams"]) < MAX_STREAMS:
            f["streams"].append(games_of({"at": int(at), "title": (r.get("title") or "")[:TITLE_LEN],
                                 "game": (r.get("game") or "")[:GAME_LEN], "url": r.get("url") or "",
                                 "platform": r.get("platform") or "",
                                 "thumb": _thumb(auto, r.get("thumb") or ""),
                                 "premiere": r.get("platform") == "youtube" and is_premiere(r.get("url") or "",
                                                                                             str(r.get("item_key") or ""))},
                                         pid, at))
    # the newest VODs of each game, per person (the website's "Games": VODs of each game)
    vods: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
    for v in raw.get("game_vods", []):
        rows = vods.setdefault((int(v["person_id"]), str(v["game"]).lower()), [])
        if len(rows) < MAX_GAME_VODS and not any(x["at"] == int(v["started_at"]) for x in rows):
            rows.append({"at": int(v["started_at"]), "url": v["vod_url"], "title": (v.get("title") or "")[:TITLE_LEN]})
    from . import gameinfo
    for r in raw["games"]:
        f = one(r["person_id"])
        if len(f["games"]) < MAX_GAMES:
            name = str(r["game"])[:GAME_LEN]
            # what IGDB said about it (gameinfo, kept 30 days; SiteLink._game_lookups asks for missing ones):
            # its page, genres, year and cover (an automatic picture, kind "cover")
            info = gameinfo.cached(store, name)
            cover = info.get("cover") or ""
            f["games"].append({"name": name, "streams": int(r["streams"]), "link": info.get("link") or "",
                               "genres": list(info.get("genres") or [])[:MAX_GENRES], "year": info.get("year") or "",
                               "cover": auto.use("cover:" + cover, cover) if auto is not None and cover else "",
                               "vods": vods.get((int(r["person_id"]), name.lower()), [])})
    for r in raw["signoffs"]:
        one(r["person_id"])["signoffs"].append({"line": r["line"], "emoji": r.get("emoji") or ""})
    # the website's stats strip (Sen 2026-12-10): the last 30 days' streams, hours, longest stream (minutes)
    # and the game played longest; only for someone who streamed in those days
    for r in raw.get("month", []):
        st = one(r["person_id"]).setdefault("stats", {"streams": 0, "minutes": 0, "longest": 0, "top_game": ""})
        mins = max(0, int((float(r["ended_at"]) - float(r["started_at"])) // 60))
        st["streams"] += 1
        st["minutes"] += mins
        st["longest"] = max(st["longest"], mins)
    from .games import NON_GAMES
    top: Dict[int, Tuple[float, str]] = {}
    for g in raw.get("month_games", []):
        pid = int(g["person_id"])
        if str(g["game"]).lower() not in NON_GAMES and float(g["secs"] or 0) > top.get(pid, (0.0, ""))[0]:
            top[pid] = (float(g["secs"]), str(g["game"])[:GAME_LEN])
    for pid, (_, game) in top.items():
        if "stats" in out.get(pid, {}):
            out[pid]["stats"]["top_game"] = game
    # "Streams with" (Sen 2026-12-10): the people each one had confirmed collabs with in the last 90 days,
    # most often first (collabs rows: the stream's owner + its partners of kind "person")
    try:
        recent = store.collabs_between(now - PARTNER_DAYS * 86400, now + AHEAD_DAYS * 86400, "confirmed")
    except Exception:            # an older database without collabs
        recent = []
    together: Dict[int, Dict[int, int]] = {}
    for c in recent:
        people_in = {int(c["person_id"])} | {int(p["key"]) for p in c.get("partners") or []
                                              if p.get("kind") == "person" and str(p.get("key", "")).isdigit()}
        for a in people_in:
            for b in people_in - {a}:
                together.setdefault(a, {})[b] = together.setdefault(a, {}).get(b, 0) + 1
    for pid, counts in together.items():
        best = sorted(counts.items(), key=lambda kv: -kv[1])[:MAX_PARTNERS]
        one(pid)["partners"] = [{"id": str(b), "times": n} for b, n in best]
    # --- collab web (thread 2): "partners_all" = every confirmed collab ever, up to MAX_PARTNERS_ALL people
    # (vtuberhq-site collabweb.py draws the group's collab web from it; docs/SYNC.md)
    try:
        ever = store.collabs_between(0, now + AHEAD_DAYS * 86400, "confirmed")
    except Exception:            # an older database without collabs
        ever = []
    always: Dict[int, Dict[int, int]] = {}
    for c in ever:
        people_in = {int(c["person_id"])} | {int(p["key"]) for p in c.get("partners") or []
                                              if p.get("kind") == "person" and str(p.get("key", "")).isdigit()}
        for a in people_in:
            for b in people_in - {a}:
                always.setdefault(a, {})[b] = always.setdefault(a, {}).get(b, 0) + 1
    for pid, counts in always.items():
        best = sorted(counts.items(), key=lambda kv: -kv[1])[:MAX_PARTNERS_ALL]
        one(pid)["partners_all"] = [{"id": str(b), "times": n} for b, n in best]
    for pid, extra in _videos(store, now, auto).items():
        one(pid).update(extra)
    return out


def _collab_with(confirmed: List[Dict[str, Any]], pid: int, at: float,
                 by_name: Optional[Dict[str, int]] = None) -> Optional[List[Dict[str, str]]]:
    """Who a stream of ``pid`` starting at ``at`` is a collab with, for the push (Sen 2026-12-11, the website's
    "collab_with", vtuberhq-site docs/SYNC.md): None = not a confirmed collab; else up to MAX_COLLAB_WITH
    [{"talent" (a person id = the website's talent id, "" for anyone else), "name", "url" (a tagged person's
    channel link, "" = none)}]. ``confirmed`` = Store.collabs_between rows. The person's own row within
    MATCH_WINDOW gives its partners (people, groups, tagged names: also people the bot doesn't follow); a
    row of someone else that names ``pid`` (not hand-linked, see collabs.mark) gives that someone. ``by_name``
    (collabs.norm(name) -> person id): a tag with a followed person's name counts as that person."""
    from .collabs import norm
    for c in confirmed:
        if abs(float(c["at"]) - at) >= MATCH_WINDOW:
            continue
        if int(c["person_id"]) == pid:
            out = []
            for p in c.get("partners") or []:
                person = p.get("kind") == "person" and str(p.get("key", "")).isdigit()
                known = (by_name or {}).get(norm(str(p.get("name") or ""))) if not person else None
                if known == pid:
                    continue
                if p.get("name"):
                    tid = str(p["key"]) if person else (str(known) if known else "")
                    out.append({"talent": tid, "name": str(p["name"])[:NAME_MAX],
                                "url": "" if person else str(p.get("url") or "")[:PROMO_URL_MAX]})
            return out[:MAX_COLLAB_WITH]
        if not c.get("link") and any(p.get("kind") == "person" and str(p.get("key")) == str(pid)
                                     for p in c.get("partners") or []):
            return [{"talent": str(c["person_id"]), "name": str(c.get("name") or "")[:NAME_MAX], "url": ""}]
    return None


def _games_for(item: Dict[str, Any], entries: List[Dict[str, Any]], at: float) -> Dict[str, Any]:
    """A live / planned / finished stream for the push with the games the talent named for it (Sen 2026-12-11,
    the website's My streams; ``entries`` = their kv series.STREAM_GAMES_KEY rows): the one nearest to ``at``
    within MATCH_WINDOW (vtuberhq-site sitedata.nearest_stream is the same rule) gives "games", "games_set"
    true, "auto_games" (what the platform said) and "game" = the first. Without one, "games" = [game]. A
    finished stream's "played" stays what the bot saw (the website lays the talent's games over it)."""
    from .series import games_at
    auto = [item["game"]] if item.get("game") else []
    mine = games_at(entries, at, MATCH_WINDOW)
    if mine:
        item.update(games=mine, games_set=True, auto_games=auto, game=mine[0][:GAME_LEN])
    else:
        item.update(games=auto, games_set=False)
    return item


def _episode(e: Dict[str, Any], n: int, auto: Optional["AutoPictures"], with_thumb: bool) -> Dict[str, Any]:
    """One episode for the push: {"n" (its number in the series, from 1), "at", "title", "url", "thumb"}."""
    return {"n": n, "at": int(e.get("at") or 0), "title": str(e.get("title") or "")[:TITLE_LEN],
            "url": str(e.get("url") or ""), "thumb": _thumb(auto, e.get("thumb") or "") if with_thumb else ""}


def _videos(store: Store, now: float, auto: Optional["AutoPictures"]) -> Dict[int, Dict[str, Any]]:
    """The website's "Uploads" row and "Series" (Sen 2026-12-10, vtuberhq-site feature "videos"; its
    docs/SYNC.md "Uploads and series"), by person id: {"uploads": [...], "series": [...]}.
      uploads  their videos, Shorts, premieres (already played) and Twitch highlights of the last
               UPLOADS_DAYS days, newest first, at most MAX_UPLOADS (store table "uploads", which the
               watcher fills from the checks it already makes: no extra quota)
      series   the automatic playthroughs (series.playthroughs) and the ones they made on the website's
               My series (store table "series"): {id, kind, title, blurb, game, link, state, note, hidden,
               count, episodes [{n, at, title, url, thumb}]}. At most series.MAX_EPISODES episodes each
               (a playthrough's newest, a playlist's first, as the playlist runs); the newest EP_THUMBS
               episodes get a picture. Each series also carries "order" + "fixes" (kv series.FIXES_KEY,
               the talent's own episode order, Sen 2026-12-11), which the website applies."""
    from . import series
    out: Dict[int, Dict[str, Any]] = {}
    # the talent's own episode order / numbers / titles (website series_episodes), sent back as they are
    own_fixes = series.fixes(store)

    def one(pid: int) -> Dict[str, Any]:
        return out.setdefault(int(pid), {"uploads": [], "series": []})

    ups = store.uploads_since(now - UPLOADS_DAYS * 86400, now)
    for u in ups:
        f = one(u["person_id"])
        if len(f["uploads"]) < MAX_UPLOADS and u.get("url"):
            f["uploads"].append({"at": int(u["at"]), "kind": u["kind"], "title": (u.get("title") or "")[:TITLE_LEN],
                                 "url": u["url"], "thumb": _thumb(auto, u.get("thumb") or ""),
                                 "length": int(float(u.get("length") or 0))})

    def pack(pid: int, sid: str, kind: str, title: str, eps: List[Dict[str, Any]], newest_last: bool, **more: Any) -> Dict[str, Any]:
        numbered = list(enumerate(eps, start=1))
        if len(numbered) > series.MAX_EPISODES:
            numbered = numbered[-series.MAX_EPISODES:] if newest_last else numbered[:series.MAX_EPISODES]
        by_time = sorted(numbered, key=lambda x: -int(x[1].get("at") or 0))
        pictured = {n for n, _ in by_time[:EP_THUMBS]}
        fx = own_fixes.get(f"{int(pid)}:{sid}") or {}
        return {"id": sid, "kind": kind, "title": title, "blurb": "", "game": "", "link": "", "state": "ok",
                "note": "", "hidden": False, "count": len(eps), **more,
                "order": fx.get("order", ""), "fixes": fx.get("fixes", []),
                "episodes": [_episode(e, n, auto, n in pictured) for n, e in numbered]}

    for pid, autos in series.playthroughs(store, now).items():
        for a in autos:
            one(pid)["series"].append(pack(pid, a["id"], "playthrough", a["title"], a["episodes"], True,
                                           game=a["game"], hidden=a["hidden"]))
    rows = store.series_all()
    if rows:
        # what the bot already knows about a linked video (its own VODs and uploads), for a manual
        # series' links the talent gave no title and YouTube wasn't asked about (Twitch VODs and the like)
        known: Dict[str, Dict[str, Any]] = {}
        for v in store.playthrough_vods(0):
            known.setdefault(v["vod_url"], {"title": v.get("title") or "", "at": v["started_at"],
                                            "thumb": v.get("vod_thumb") or v.get("thumb") or ""})
        for u in store.uploads_since(0, now + 86400 * 365):
            known.setdefault(u["url"], {"title": u.get("title") or "", "at": u["at"], "thumb": u.get("thumb") or ""})
        for r in rows:
            eps = []
            for e in r["episodes"]:
                k = known.get(e.get("url", ""), {})
                eps.append({"url": e.get("url", ""), "title": e.get("title") or k.get("title") or "",
                            "at": e.get("at") or k.get("at") or 0, "thumb": e.get("thumb") or k.get("thumb") or ""})
            link = f"https://www.youtube.com/playlist?list={r['playlist']}" if r["kind"] == "playlist" else ""
            if len(one(r["person_id"])["series"]) < MAX_SERIES:
                one(r["person_id"])["series"].append(pack(
                    r["person_id"], r["key"], r["kind"], r["title"], eps, False, blurb=r["blurb"], link=link,
                    playlist=r["playlist"], state=r["state"], note=r["note"]))
    return out


def _public_name(r: Dict[str, Any]) -> str:
    """The name a community stream shows under on the website: the platform channel's own name. promo.py
    falls back to the poster's Discord name when a platform gave none; for Twitch and Kick the channel
    login is always there, so anything that isn't that login (other than in letter case) is replaced by
    it. YouTube rows carry the channel's title from videos.list (YouTube gives it for every public
    video; promo.py's fallback would only be used if it ever came back blank)."""
    name, channel = str(r.get("name") or ""), str(r.get("channel") or "")
    if r.get("platform") in ("twitch", "kick") and channel and name.lower() != channel.lower():
        return channel
    return name


def _community(store: Store, gm: "GroupMap", now: float) -> List[Dict[str, Any]]:
    """The "community" list of the push (top of this file): the community calendar's rows of people who
    said yes (promo.public_ids), shown on the home server's Community group page. Waiting rows (no time
    yet) and planned times long gone are left out, like the calendar's own board (promo.tiles)."""
    from .calendar import STALE_AFTER
    from .promo import GROUP, public_ids
    yes = public_ids(store)
    key = gm.of(store.server, GROUP)
    if not yes or not key:
        return []
    talent_of = {str(p["discord_user"]): str(p["id"]) for p in store.everyone() if p.get("discord_user")}
    out: List[Dict[str, Any]] = []
    for r in store.promo_between(now - BEHIND_DAYS * 86400, now + AHEAD_DAYS * 86400):
        state = {"live": "live", "past": "past", "scheduled": "planned"}.get(r["state"])
        if state is None or str(r.get("author_id") or "") not in yes:
            continue
        if state == "planned" and float(r["at"]) < now - STALE_AFTER:
            continue
        out.append({"group": key, "talent": talent_of.get(str(r["author_id"]), ""), "platform": r["platform"],
                    "name": _public_name(r)[:60], "title": (r.get("title") or "")[:TITLE_LEN],
                    "game": (r.get("game") or "")[:GAME_LEN], "url": r.get("url") or "", "at": int(r["at"]),
                    "end": int(r["end_at"] or 0) if state == "past" else 0, "state": state})
        if len(out) >= COMMUNITY_MAX:
            break
    return out


def _board(store: Store, auto: Optional[AutoPictures], site_key_: str) -> Optional[Dict[str, Any]]:
    """A group's "board" for the push: the week board SiteLink._boards last drew for it (kv
    site_board.<website key>: {"picture", "week", "spots"}), or None (none yet, its file gone)."""
    if auto is None:
        return None
    b = store.get(f"site_board.{site_key_}")
    if not isinstance(b, dict) or not b.get("key") or not auto.use(b["key"]):
        return None
    return {"picture": auto.name(b["key"]), "week": b.get("week") or "", "spots": list(b.get("spots") or [])}


# The website's Independent section (vtuberhq-site sitedata.INDEPENDENT_KEY, Sen 2026-12-10): solo VTubers,
# i.e. people this bot follows only in the built-in lists Friends / Community, get a group page of their own
# there. The push says which groups are lists with each group's "kind" (``group_kind``); the website works
# out who is Independent itself. Its "Add a talent" may name INDEPENDENT_KEY as the group: they are then
# followed in the home server's Friends (``EditApplier._talent_add``). Keep both names in step with the website.
INDEPENDENT_KEY = "independent"
INDEPENDENT_GROUP = "friends"       # where an Independent talent added on the website is followed (home server)


def group_kind(key: str) -> str:
    """A group's "kind" for the push: "friends" / "community" for the built-in lists (groups.DEFAULTS and
    OTHER_DEFAULTS; "main", "flavr" and every /group add group are VTuber groups: "group")."""
    return key if key in ("friends", "community") else "group"


def build_snapshot(store: Store, test_server: int = 0, tz: str = "", now: Optional[float] = None,
                   auto: Optional[AutoPictures] = None, end_default: int = 5) -> Dict[str, Any]:
    """Everything the website shows, in its push format (top of this file). ``test_server``: the
    TEST stack's own server (GUILD_ID with TEST_MODE), shown with a TEST tag; 0 = none. ``tz``: the
    bot's TZ setting (sent as "tz", and the zone the weekly /friend schedule times are in).
    ``auto``: the automatic pictures (avatar, thumbnails, wrap pictures, week boards; None = none).
    ``end_default``: END_GRACE_MIN, sent as "end_wait_default" so My page can say what "the bot's
    default" is; each talent's own pick goes as "end_wait" (0 = that default; kv END_WAIT_KEY)."""
    now = time.time() if now is None else now
    waits = store.get(END_WAIT_KEY) or {}
    facts = _facts(store, now, tz, auto)
    gm = GroupMap(store)
    servers = [{"id": str(sid), "name": name, "test": bool(test_server) and sid == test_server}
               for sid, name in gm.server_names.items() if sid]
    group_list = [{"key": sk, "title": g.get("name") or sk, "home_server": str(gm.by_site[sk][0]),
                   "blurb": g.get("blurb") or "", "colour": g.get("colour") or "",
                   "discord": g.get("discord") or "", "mascot_name": g.get("mascot_name") or "",
                   "mascot_lines": list(g.get("mascot_lines") or []), "mascot_picture": g.get("mascot_picture") or "",
                   "scheme": g.get("scheme") or "",
                   # hidden from the website (groups.EXTRAS, /group website): still sent, so the
                   # website's dashboard can show it again; its public pages leave it out
                   "site_hidden": bool(g.get("site_hidden")),
                   # a VTuber group or one of the built-in lists of people (``group_kind``): the website
                   # puts people who are only in lists in its "Independent" section
                   "kind": group_kind(gm.by_site[sk][1]),
                   "board": _board(store, auto, sk)}
                  for sk, g in gm.info.items() if gm.by_site[sk][0]]
    merch_by: Dict[int, List[Dict[str, Any]]] = {}
    for r in store.merch():
        merch_by.setdefault(int(r["person_id"]), []).append(r)
    from .promo import public_ids
    said_yes = public_ids(store)
    # the website's "Top clips this week" (Sen 2026-12-16, flavrpromo/clips.py; vtuberhq-site docs/SYNC.md "clips")
    from .clips import for_site as clips_for_site
    top_clips = clips_for_site(store, now)
    # the website's goals + Channel numbers (Sen 2026-12-16, flavrpromo/counts.py; vtuberhq-site docs/SYNC.md "counts")
    from .counts import for_site as counts_for_site
    numbers = counts_for_site(store, now, tz)
    talents = []
    for p in store.everyone():
        keys = []
        for f in store.followers(p["id"]):
            sk = gm.of(f["server_id"], f["grp"])
            if sk and not f["hidden"] and sk not in keys:
                keys.append(sk)
        promos = [_promo(r) for r in merch_by.get(int(p["id"]), [])]
        f = {"stats": None, "partners": [], **(facts.get(int(p["id"])) or {"live": None, "streams": [], "past": [],
                                                                         "games": [], "signoffs": []})}
        # "handle" is what pages show (the channel's own name once the watcher found it); "id" and "typed"
        # (the handle as typed, which the watcher looks up) are for the website's Stream channels editor
        # (edit talent_channels, ``EditApplier._talent_channels``)
        channels = [{"platform": a["platform"], "handle": a.get("display") or a["handle"], "url": channel_url(a),
                     "id": str(a["id"]), "typed": a["handle"]}
                    for a in p.get("accounts") or [] if channel_url(a)]
        talents.append({"id": str(p["id"]), "name": p["name"], "discord_id": p.get("discord_user") or "",
                        "groups": keys, "tagline": p.get("tagline") or "", "bio": p.get("bio") or "",
                        "x_handle": p.get("x_handle") or "", "x_feed": bool(p.get("x_feed", 1)),
                        "main_platform": p.get("main_platform") or "", "links": _json_list(p.get("links")),
                        # the website's Fact file as it sent it ({} before the first save; FACT_LIMITS)
                        "facts": _json_dict(p.get("facts")),
                        # minutes offline before their stream ends, their own pick (0 = end_wait_default)
                        "end_wait": int(waits.get(str(p["id"])) or 0) if isinstance(waits, dict) else 0,
                        "channels": channels, **f, "promos": promos,
                        "picture": p.get("picture") or "", "banner": p.get("banner") or "",
                        "schedule_picture": p.get("schedule_pic") or "",
                        "schedule_until": int(p.get("schedule_until") or 0),
                        # the channel avatar, shown when they uploaded no picture (vtuberhq public_pages.face_name)
                        "auto_picture": auto.use("avatar:" + avatar_url(p), avatar_url(p)) if auto is not None and avatar_url(p) else "",
                        # their own yes to community streams on the website (``_community``)
                        "community_public": bool(p.get("discord_user")) and str(p["discord_user"]) in said_yes,
                        # their most-watched Twitch clips of the week; "thumb" = our automatic copy (``_thumb``)
                        "clips": [dict(c, thumb=_thumb(auto, c.get("thumb") or "")) for c in top_clips.get(int(p["id"]), [])],
                        # followers / subscribers / minutes and streams per period (flavrpromo/counts.py); None = none yet
                        "counts": numbers.get(int(p["id"]))})
    return {"servers": servers, "groups": group_list, "talents": talents, "community": _community(store, gm, now), "tz": tz,
            "end_wait_default": int(end_default),
            # fan Discord card (website feature "fancard"): what the invite look-ups found (``_invites``)
            "invites": _invites(store, auto),
            "edits_through": int(store.get("site_edits_through") or 0)}


def _invites(store: Store, auto: Optional[AutoPictures]) -> Dict[str, Dict[str, Any]]:
    """The push's "invites": for each code the website listed last (kv INVITE_CODES_KEY) that was looked up
    (kv INVITES_KEY), {"name", "members", "online", "ok", "checked", "icon"}; "icon" = the server picture's
    automatic picture name once its file is here ("" before: ``AutoPictures.use`` puts it on ``wanted``)."""
    rows = store.get(INVITES_KEY) or {}
    out: Dict[str, Dict[str, Any]] = {}
    for code in (store.get(INVITE_CODES_KEY) or [])[:MAX_INVITES]:
        r = rows.get(code) if isinstance(rows, dict) else None
        if not isinstance(r, dict) or not r.get("checked"):
            continue
        icon_url = r.get("icon_url") or ""
        out[code] = {"name": str(r.get("name") or "")[:100], "members": int(r.get("members") or 0),
                     "online": int(r.get("online") or 0), "ok": bool(r.get("ok")), "checked": int(r["checked"]),
                     "icon": auto.use("guild:" + icon_url, icon_url) if auto is not None and icon_url and r.get("ok") else ""}
    return out


# ── checking and saving the website's changes ─────────────────────────
def _text(value: Any, limit: int, multiline: bool = False) -> Optional[str]:
    """A string with control characters dropped (newlines kept when ``multiline``), trimmed and cut;
    None when it isn't a string at all."""
    if not isinstance(value, str):
        return None
    if not multiline:
        value = value.replace("\r", " ").replace("\n", " ").replace("\t", " ")    # one line: breaks become spaces
    keep = "".join(c for c in value if c.isprintable() or (multiline and c == "\n"))
    if multiline:
        keep = re.sub(r"\n{3,}", "\n\n", keep)
    return keep.strip()[:limit]


def _date(value: Any) -> Optional[str]:
    """'YYYY-MM-DD' of a real date, "" for none, None when it is something else."""
    if value in ("", None):
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        date.fromisoformat(value)
    except ValueError:
        return None
    return value


class Refused(Exception):
    """An edit that won't be saved; the text goes back to the website (shown under "Latest changes")."""


class EditApplier:
    """Checks and saves one website change at a time. ``may_manage(server_id, user_id)`` answers
    "has this Discord user Manage Server there right now" (flavrpromo/__main__.py gives it the bot's
    ``may_manage``); ``owner_id`` is OWNER_ID."""

    def __init__(self, store: Store, owner_id: int, may_manage: Callable[[int, int], Awaitable[bool]]):
        self.store, self.owner_id, self.may_manage = store, int(owner_id or 0), may_manage

    async def apply(self, edit: Dict[str, Any]) -> None:
        """Save ``edit`` (one entry of GET /api/sync/edits) or raise Refused."""
        op, data, by = edit.get("op"), edit.get("data"), edit.get("by")
        if isinstance(data, dict) and isinstance(by, str) and EMAIL_PERSON_RE.match(by):
            # a talent signed in by email (no Discord account): only their own talent's own edits
            if op not in EMAIL_OPS:
                raise Refused("only the talent's own page changes can come from an email sign-in")
            person = self._person(data.get("talent"))
            if self.email_person(person["id"]) != by:
                raise Refused("not allowed (that email sign-in isn't linked to this talent)")
            await getattr(self, "_" + op)(person, data, 0)
            return
        if not isinstance(data, dict) or not isinstance(by, str) or not SNOWFLAKE_RE.match(by):
            raise Refused("not understood")
        uid = int(by)
        if op == "games_recheck":
            await self._games_recheck(uid)
            return
        if op == "group_update":
            await self._group(data, uid)
        elif op == "talent_add":
            await self._talent_add(data, uid)
        elif op == "community_public":
            await self._community_public(self._person(data.get("talent")), data, uid)
        # --- talent status (thread 2): its own checks (a move is approved by two groups' managers)
        elif op == "talent_status":
            await self._talent_status(self._person(data.get("talent")), data, uid)
        elif op in ("talent_update", "promo_add", "promo_update", "promo_remove", "promo_hide",
                    "talent_picture", "talent_link", "talent_email_link",
                    "series_add", "series_update", "series_remove", "series_hide", "series_episodes",
                    "stream_games", "stream_collab", "talent_channels"):
            person = self._person(data.get("talent"))
            await self._may_change_talent(person, uid,
                                          manager_only=op in ("promo_hide", "talent_link", "talent_email_link"))
            # a hide / show again of a website change (vtuberhq-site dashboard.change_hide) only puts saved values back
            undo = op in ("talent_update", "talent_picture") and ("hides" in data or "shows" in data)
            if op in SHARED_TALENT_OPS and not undo:
                self._may_change_shared(person, uid, op)
            await getattr(self, "_" + op)(person, data, uid)
        else:
            raise Refused("not understood")

    # who may
    async def _manages_any(self, uid: int, servers: List[int]) -> bool:
        for sid in servers:
            if sid and await self.may_manage(sid, uid):
                return True
        return False

    async def _may_change_talent(self, person: Dict[str, Any], uid: int, manager_only: bool) -> None:
        if uid == self.owner_id:
            return
        if not manager_only and person.get("discord_user") and person["discord_user"] == str(uid):
            return
        servers = [int(f["server_id"]) for f in self.store.followers(person["id"])]
        if not await self._manages_any(uid, servers):
            raise Refused("not allowed (Manage Server is needed in one of their servers)")

    def _may_change_shared(self, person: Dict[str, Any], uid: int, op: str) -> None:
        """Every op in SHARED_TALENT_OPS, after ``_may_change_talent``: the talent themselves and the owner always;
        a manager only while just one server follows them. The same rule as Discord's /friend edit, /friend drop,
        /friend promo ... (bot.SHARED_FACTS in ``PromoBot.gate``): a streamer several servers follow has ONE
        name, set of channels, pictures and promos, so one server's manager mustn't change them for
        everyone. Before the helper scan of 2026-12-17 only talent_channels had this check, and a manager of
        another server could follow a home talent, link the talent to their OWN Discord account
        (talent_link), and from then on pass as "the talent" everywhere. The website keeps the same rule on
        its side (vtuberhq-site auth.Viewer); this is the check home makes again. (Email sign-ins never reach
        here: their own talent's edits are checked in ``apply``.)"""
        if uid == self.owner_id or (person.get("discord_user") and person["discord_user"] == str(uid)):
            return
        if len(self.store.followers(person["id"])) > 1:
            what = "their channels" if op == "talent_channels" else "their shared details"
            raise Refused(f"they're followed by another server too, so only they or the bot's owner can change {what}")

    def _person(self, tid: Any) -> Dict[str, Any]:
        if not isinstance(tid, str) or not tid.isdigit():
            raise Refused("unknown talent")
        person = next((p for p in self.store.everyone() if p["id"] == int(tid)), None)
        if person is None:
            raise Refused("that talent is no longer followed")
        return person

    # the changes
    async def _community_public(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The talent's own tick "show my community streams on the website" (flavrpromo/promo.py
        PUBLIC_KEY). Only the person themselves: a yes nobody else can give (or take back) for them."""
        if not person.get("discord_user") or person["discord_user"] != str(uid):
            raise Refused("only the talent themselves can choose this")
        if not isinstance(data.get("on"), bool):
            raise Refused("not understood")
        from .promo import set_public
        set_public(self.store, uid, data["on"])

    async def _group(self, data: Dict[str, Any], uid: int) -> None:
        found = GroupMap(self.store).by_site.get(data.get("group")) if isinstance(data.get("group"), str) else None
        if found is None:
            raise Refused("that group no longer exists")
        sid, key = found
        if uid != self.owner_id and not await self.may_manage(sid, uid):
            raise Refused("not allowed (Manage Server is needed in that server)")
        title = _text(data["title"], TITLE_MAX) if "title" in data else None
        blurb = _text(data["blurb"], groups.BLURB_MAX, multiline=True) if "blurb" in data else None
        colour = groups.parse_colour(data["colour"]) if isinstance(data.get("colour"), str) else None
        if "title" in data and not title:
            raise Refused("a group needs a name")
        if "colour" in data and colour is None:
            raise Refused("not a colour")
        extras = self._group_extras(data)
        with self.store.as_server(sid):
            groups.update(key, display=title, col=colour, blurb=blurb, **extras)

    async def _talent_add(self, data: Dict[str, Any], uid: int) -> None:
        """The website admin's "Add a talent" (vtuberhq-site dashboard.talents_add, docs/SYNC.md talent_add):
        follow ``name`` with one channel (``platform``, ``handle``) in a website group, the same rules as
        /friend add in that group's server (flavrpromo/bot.py friend_add): a channel already on the master
        list means that person is followed there under their own name; a name another server follows
        without that channel is refused unless the owner asked (a different streamer with the same name,
        or a new channel only the owner should add). The watcher checks the new channel on its next round;
        the talent reaches the website with the next push.
        Group INDEPENDENT_KEY ("Independent (no group)") = the home server's Friends; someone the home server
        already follows (by that channel or that name) is MOVED there, out of FlaVR or any other group of
        the home server, never refused (Sen 2026-12-12)."""
        gm = GroupMap(self.store)
        found = gm.by_site.get(data.get("group")) if isinstance(data.get("group"), str) else None
        solo = found is None and data.get("group") == INDEPENDENT_KEY
        if solo and self.store.server:
            # "Independent (no group)" on the website (no group of ours has that website key): followed
            # in the home server's Friends list, which the website shows under Independent
            found = (int(self.store.server), INDEPENDENT_GROUP)
        if found is None:
            raise Refused("that group no longer exists")
        sid, key = found
        if uid != self.owner_id and not await self.may_manage(sid, uid):
            raise Refused("not allowed (Manage Server is needed in that server)")
        name = _text(data.get("name"), NAME_MAX)
        handle = _text(data.get("handle"), TALENT_HANDLE_MAX)
        platform = data.get("platform")
        if not name or not handle or platform not in PLATFORMS:
            raise Refused("not understood")
        if not handle_ok(platform, handle):         # flavrpromo/platforms handle_ok, like /friend add
            raise Refused("that isn't a channel name (letters, numbers and _ only; YouTube: @name or UC...)")
        has = self.store.account_owner(platform, handle)
        known = self.store.person_anywhere(name)
        with self.store.as_server(sid):
            if has is not None and (known is None or known["id"] != has):
                other = next((p for p in self.store.everyone() if p["id"] == has), None)
                if solo and other is not None:
                    # "Independent (no group)" for a channel already on the list (Sen 2026-12-12: Himawari,
                    # followed in FlaVR, stayed FlaVR on the website): the person who has it is moved into
                    # the home server's Friends under their own name (follow() changes the group when this
                    # server already follows them), so the website shows them under Independent. Their
                    # follows in other servers stay; a real group there still keeps them out of Independent.
                    self.store.follow(has, key, added_by=f"website:{uid}")
                    return
                if other is None or self.store.person_by_id(has) is not None:
                    raise Refused(f"{platform} {handle} is already on the list" + (f" as {other['name']}" if other else ""))
                self.store.follow(has, key, added_by=f"website:{uid}")
                return
            if known is not None and self.store.person_by_id(known["id"]) is None and has is None \
                    and uid != self.owner_id:
                raise Refused(f"another server already follows someone called {known['name']} without that channel")
            pid = self.store.add_person(name, key, False, f"website:{uid}")
            if has != pid and not self.store.add_account(pid, platform, handle):
                raise Refused(f"{platform} {handle} is already on the list")

    # --- talent status (thread 2) ---
    async def _talent_status(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The website's Status page (vtuberhq-site group_tools.status_save / move_answer, docs/SYNC.md
        talent_status). ``uid`` 0 = the talent's own email sign-in (``apply`` already checked it is linked to
        this talent): it may set a state or go independent, never undo a graduation or move.
          do "state"        keep the state for the watcher (talent_status.set_state)
          do "independent"  ``leave`` (a website group key): in that group's server they are followed in its
                            Friends list instead (every server has one: groups.DEFAULTS / OTHER_DEFAULTS)
          do "move"         ``from`` -> ``to`` with ``approved_by`` {"from", "to"}: each approver must be the
                            owner or manage that group's server NOW, and ``by`` must be one of them. Same server:
                            the group changes; another server: followed there first, then unfollowed in the
                            old one (so they never drop off the master list in between)."""
        from . import talent_status as ts
        do = data.get("do")
        is_talent = uid == 0 or (bool(person.get("discord_user")) and person["discord_user"] == str(uid))
        servers = [int(f["server_id"]) for f in self.store.followers(person["id"])]
        manager = uid == self.owner_id or (uid != 0 and await self._manages_any(uid, servers))
        gm = GroupMap(self.store)
        if do == "state":
            state = data.get("state")
            if state not in ts.TALENT_STATES:
                raise Refused("not understood")
            if not (is_talent or manager):
                raise Refused("not allowed (the talent, a manager of their server or the owner)")
            if ts.state_of(self.store, person["id"]) == "graduated" and state != "graduated" and not manager:
                raise Refused("only a manager or the owner can undo a graduation")
            ts.set_state(self.store, person["id"], state)
        elif do == "independent":
            found = gm.by_site.get(data.get("leave")) if isinstance(data.get("leave"), str) else None
            if found is None:
                raise Refused("that group no longer exists")
            sid, key = found
            mine = next((f for f in self.store.followers(person["id"]) if int(f["server_id"]) == sid), None)
            if mine is None or mine["grp"] != key:
                raise Refused("they aren't in that group")
            if not (is_talent or uid == self.owner_id or (uid != 0 and await self.may_manage(sid, uid))):
                raise Refused("not allowed (the talent, that group's manager or the owner)")
            self.store.follow(person["id"], INDEPENDENT_GROUP, server=sid, added_by=f"website:{uid or 'talent'}")
        elif do == "move":
            if uid == 0:
                raise Refused("a move is approved by the groups' managers")
            old = gm.by_site.get(data.get("from")) if isinstance(data.get("from"), str) else None
            new = gm.by_site.get(data.get("to")) if isinstance(data.get("to"), str) else None
            ok = data.get("approved_by")
            if old is None or new is None:
                raise Refused("that group no longer exists")
            if not isinstance(ok, dict) or not all(isinstance(ok.get(k), str) and SNOWFLAKE_RE.match(ok[k])
                                                   for k in ("from", "to")):
                raise Refused("not understood")
            if str(uid) not in (ok["from"], ok["to"]):
                raise Refused("not allowed (only an approver sends the move)")
            for (sid, _key), who in ((old, int(ok["from"])), (new, int(ok["to"]))):
                if who != self.owner_id and not await self.may_manage(sid, who):
                    raise Refused("not allowed (both groups' managers must approve)")
            mine = next((f for f in self.store.followers(person["id"]) if int(f["server_id"]) == old[0]), None)
            if mine is None or mine["grp"] != old[1]:
                raise Refused("they aren't in that group any more")
            self.store.follow(person["id"], new[1], server=new[0], added_by=f"website:{uid}")
            if new[0] != old[0]:
                self.store.unfollow(person["id"], server=old[0])
        else:
            raise Refused("not understood")

    @staticmethod
    def _group_extras(data: Dict[str, Any]) -> Dict[str, Any]:
        """The group page extras in a group_update, checked (groups.EXTRAS, the website's limits):
        only the ones present; Refused when one is the wrong shape, so nothing of the edit is saved."""
        out: Dict[str, Any] = {}
        if "discord" in data:
            link = data["discord"]
            if not isinstance(link, str) or (link and not groups.INVITE_RE.match(link)):
                raise Refused("that isn't a Discord invite link")
            out["discord"] = link
        if "mascot_name" in data:
            name = _text(data["mascot_name"], groups.MASCOT_NAME_MAX)
            if name is None:
                raise Refused("not understood")
            out["mascot_name"] = name
        if "mascot_lines" in data:
            raw = data["mascot_lines"]
            if not isinstance(raw, list) or len(raw) > groups.MAX_MASCOT_LINES or not all(isinstance(x, str) for x in raw):
                raise Refused("not understood")
            lines = []
            for x in raw:
                line = _text(x, groups.MASCOT_LINE_MAX) or ""
                if line and line not in lines:
                    lines.append(line)
            out["mascot_lines"] = lines
        if "mascot_picture" in data:
            pic = data["mascot_picture"]
            if not isinstance(pic, str) or (pic and not PICTURE_NAME_RE.match(pic)):
                raise Refused("not understood")
            out["mascot_picture"] = pic
        if "site_hidden" in data:                # "Show this group on the website" (groups.EXTRAS)
            if not isinstance(data["site_hidden"], bool):
                raise Refused("not understood")
            out["site_hidden"] = data["site_hidden"]
        if "scheme" in data:
            scheme = data["scheme"]
            if not isinstance(scheme, str) or (scheme and not SCHEME_RE.match(scheme)):
                raise Refused("not understood")
            out["scheme"] = scheme
        return out

    async def _talent_update(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        name = _text(data["name"], NAME_MAX) if "name" in data else None
        if "name" in data:
            if not name:
                raise Refused("a name can't be empty")
            if name != person["name"] and not self.store.rename_person(person["id"], name):
                raise Refused("that name is already taken")
        tagline = _text(data["tagline"], TAGLINE_MAX) if "tagline" in data else None
        bio = _text(data["bio"], BIO_MAX, multiline=True) if "bio" in data else None
        # the talent page fields: every one checked before anything is saved, so a bad one changes nothing
        handle = links = lines = None
        if "x_handle" in data:
            handle = data["x_handle"]
            if not isinstance(handle, str) or (handle and not X_HANDLE_RE.match(handle)):
                raise Refused("that isn't an X handle")
        if "x_feed" in data and not isinstance(data["x_feed"], bool):
            raise Refused("not understood")
        if "links" in data:
            links = self._links(data["links"])
        if "signoffs" in data:
            lines = self._signoffs(data["signoffs"])
        facts = self._facts(data["facts"]) if "facts" in data else None     # the Fact file (FACT_LIMITS)
        # their own stream-end wait (Sen 2026-12-15): 0 = the bot's default, else END_WAIT_MIN..END_WAIT_MAX
        # minutes; kept in kv END_WAIT_KEY for the watcher (flavrpromo/watcher.py ``grace_for``)
        wait = data.get("end_wait") if "end_wait" in data else None
        if "end_wait" in data and (isinstance(wait, bool) or not isinstance(wait, int)
                                   or not (wait == 0 or END_WAIT_MIN <= wait <= END_WAIT_MAX)):
            raise Refused("not understood")
        self.store.set_profile(person["id"], tagline=tagline, bio=bio)
        if facts is not None:
            self.store.set_facts(person["id"], facts)
        if handle is not None:
            self.store.set_x(person["id"], handle)
        if "x_feed" in data:
            self.store.set_x_feed(person["id"], data["x_feed"])
        if links is not None:
            self.store.set_links(person["id"], links)
        if lines is not None:
            self.store.signoffs_replace(person["id"], lines)
        if wait is not None:
            waits = dict(self.store.get(END_WAIT_KEY) or {})
            if wait:
                waits[str(person["id"])] = wait
            else:
                waits.pop(str(person["id"]), None)
            self.store.put(END_WAIT_KEY, waits)

    async def _talent_picture(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """A picture uploaded (or removed) on the website: only the name is saved here; the file is
        copied by SiteLink after the next push (PictureCopies)."""
        column = PICTURE_FIELDS.get(data.get("kind")) if isinstance(data.get("kind"), str) else None
        name = data.get("name")
        if column is None or not isinstance(name, str) or (name and not PICTURE_NAME_RE.match(name)):
            raise Refused("not understood")
        fields: Dict[str, Any] = {column: name}
        if column == "schedule_pic":
            until = data.get("until", 0)
            if name and (isinstance(until, bool) or not isinstance(until, int) or not 1577836800 <= until <= 4102444800):
                raise Refused("not understood")
            fields["schedule_until"] = until if name else 0
        self.store.set_pictures(person["id"], **fields)

    # ── series (the website's My series page, Sen 2026-12-10; flavrpromo/series.py) ──
    @staticmethod
    def _series_fields(raw: Any, kind: str) -> Dict[str, Any]:
        """A series_add / series_update's series, checked field by field (series.py limits); raises
        Refused when anything is off, so nothing is half-saved."""
        from . import series
        if not isinstance(raw, dict):
            raise Refused("not understood")
        title = _text(raw.get("title"), series.TITLE_MAX)
        if not title:
            raise Refused("a series needs a name")
        blurb = _text(raw.get("blurb", ""), series.BLURB_MAX, multiline=True)
        if blurb is None:
            raise Refused("not understood")
        if kind == "playlist":
            pl = raw.get("playlist")
            if not isinstance(pl, str) or not series.PLAYLIST_RE.match(pl):
                raise Refused("that isn't a YouTube playlist")
            return {"title": title, "blurb": blurb, "playlist": pl, "episodes": []}
        eps = series.clean_episodes(raw.get("episodes"))
        if eps is None:
            raise Refused("an episode link isn't an https:// link")
        if not eps:
            raise Refused("a series needs at least one video")
        return {"title": title, "blurb": blurb, "playlist": "", "episodes": eps}

    def _own_series(self, person: Dict[str, Any], sid: Any) -> Dict[str, Any]:
        """The series ``sid`` of this talent (a website-made one), or Refused."""
        row = self.store.series_get(sid) if isinstance(sid, str) else None
        if row is None or int(row["person_id"]) != int(person["id"]):
            raise Refused("that series is gone")
        return row

    async def _series_add(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """A new playlist or manual series (the website's id "s-" + 10 hex). Read by the watcher's next
        YouTube check (series.refresh), which also checks a playlist is the talent's own."""
        from . import series
        raw = data.get("series")
        sid, kind = (raw.get("id"), raw.get("kind")) if isinstance(raw, dict) else (None, None)
        if not isinstance(sid, str) or not series.KEY_RE.match(sid) or kind not in series.KINDS:
            raise Refused("not understood")
        if self.store.series_count(person["id"]) >= series.MAX_OWN:
            raise Refused(f"at most {series.MAX_OWN} series; remove one first")
        f = self._series_fields(raw, kind)
        if not self.store.series_add(person["id"], sid, kind, f["title"], f["blurb"], f["playlist"], f["episodes"],
                                     by=str(uid) if uid else "email"):
            raise Refused("that series is already there")

    async def _series_update(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """A changed series: name, words, and its playlist or its videos (the kind never changes). Its
        videos are looked at again (state "waiting")."""
        raw = data.get("series")
        row = self._own_series(person, raw.get("id") if isinstance(raw, dict) else None)
        f = self._series_fields(raw, row["kind"])
        again = f["playlist"] != row["playlist"] or [e["url"] for e in f["episodes"]] != [e.get("url") for e in row["episodes"]] \
            or [e["title"] for e in f["episodes"]] != [e.get("title") for e in row["episodes"]]
        changes: Dict[str, Any] = {"title": f["title"], "blurb": f["blurb"]}
        if again:
            changes.update(playlist=f["playlist"], episodes=f["episodes"] if row["kind"] == "manual" else row["episodes"],
                           state="waiting", note="", fetched_at=0)
        self.store.series_update(row["key"], **changes)

    async def _series_remove(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        from . import series
        row = self._own_series(person, data.get("series"))
        self.store.series_remove(row["key"])
        series.forget_fixes(self.store, person["id"], row["key"])

    async def _series_episodes(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The website's Episodes editor (Sen 2026-12-11): the order and the talent's own episode numbers /
        titles / left-out episodes of one of their series: an automatic playthrough ("g-" id) or one of
        their own (must be theirs). Checked field by field (series.clean_fix_list), kept in kv
        series.FIXES_KEY and sent back with the series by ``_videos``."""
        from . import series
        sid, order = data.get("series"), data.get("order", "")
        if not isinstance(sid, str) or not (series.AUTO_RE.match(sid) or series.KEY_RE.match(sid)) \
                or order not in ("",) + series.ORDERS:
            raise Refused("not understood")
        if series.KEY_RE.match(sid):
            self._own_series(person, sid)
        items = series.clean_fix_list(data.get("fixes", []))
        if items is None:
            raise Refused("not understood")
        series.set_fixes(self.store, person["id"], sid, order, items)

    async def _stream_games(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The website's My streams (Sen 2026-12-11): the games of the stream that starts at "at" (unix s),
        up to GAMES_PER_STREAM names of up to GAME_LEN; [] = back to what the platforms said. Kept in kv
        series.STREAM_GAMES_KEY; ``_facts`` / series.playthroughs use them from the next push on."""
        from . import series
        at, raw = data.get("at"), data.get("games")
        if isinstance(at, bool) or not isinstance(at, int) or not 1577836800 <= at <= 4102444800 \
                or not isinstance(raw, list) or len(raw) > GAMES_PER_STREAM:
            raise Refused("not understood")
        games: List[str] = []
        for g in raw:
            name = _text(g, GAME_LEN)
            if not name:
                raise Refused("not understood")
            if name.lower() not in {x.lower() for x in games}:
                games.append(name)
        series.set_stream_games(self.store, person["id"], at, games)

    async def _talent_channels(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The website's Stream channels editor on My page (Sen 2026-12-12: "there's no way for talents to edit
        their stream channels"): "channels" = the WHOLE list they want, each {"id": an accounts.id of theirs
        as pushed, or "" for a new one, "platform", "handle" as typed}, up to MAX_CHANNELS, at least one; and
        optionally "main" ("" = automatic, or a platform they keep a channel on). Works like /friend edit
        (a changed handle is looked up again by the watcher) and /friend drop (a channel left out is no longer
        followed; past streams stay). A row without an id that matches one of their channels keeps it (a second
        save before the next push). Every row is checked before anything is saved (Store.set_accounts is one
        transaction); a channel someone else on the list has refuses the whole edit."""
        raw, main = data.get("channels"), data.get("main")
        if not isinstance(raw, list) or len(raw) > MAX_CHANNELS or (main is not None and main not in ("",) + PLATFORMS):
            raise Refused("not understood")
        rows: List[Dict[str, Any]] = []
        for r in raw:
            if not isinstance(r, dict) or r.get("platform") not in PLATFORMS or not isinstance(r.get("id", ""), str):
                raise Refused("not understood")
            handle = _text(r.get("handle"), CHANNEL_HANDLE_MAX)
            if not handle:
                raise Refused("a channel can't be empty")
            if not handle_ok(r["platform"], handle):
                raise Refused(f"{handle} isn't a channel name (letters, numbers and _ only; YouTube: @name or UC...)")
            if any(x["platform"] == r["platform"] and x["handle"].lower() == handle.lower() for x in rows):
                continue                    # the same channel typed twice: once is enough
            rows.append({"id": r.get("id", ""), "platform": r["platform"], "handle": handle})
        if not rows:
            raise Refused("keep at least one channel (to stop following someone, a manager uses /friend remove)")
        accounts = {str(a["id"]): a for a in person.get("accounts") or []}
        claimed: set = set()
        changed: List[tuple] = []
        added: List[tuple] = []
        for r in rows:
            a = accounts.get(r["id"]) if r["id"] else None
            if a is None or a["platform"] != r["platform"] or str(a["id"]) in claimed:
                # new, from another platform, or no id: one of their channels with this handle keeps it
                a = next((x for x in accounts.values() if str(x["id"]) not in claimed and x["platform"] == r["platform"]
                          and x["handle"].lower() == r["handle"].lower()), None)
                if a is None:
                    added.append((r["platform"], r["handle"]))
                    continue
            claimed.add(str(a["id"]))
            if a["handle"] != r["handle"]:
                changed.append((int(a["id"]), r["handle"]))
        removed = [int(a["id"]) for k, a in accounts.items() if k not in claimed]
        for platform, handle in added + [(accounts[str(i)]["platform"], h) for i, h in changed]:
            owner = self.store.account_owner(platform, handle)
            if owner is not None and owner != person["id"]:
                raise Refused(f"{platform} {handle} already belongs to someone else on the list")
        if main and not any(r["platform"] == main for r in rows):
            raise Refused("the main platform needs one of their channels on it")
        if not self.store.set_accounts(person["id"], changed, added, removed, main):
            raise Refused("one of those channels already belongs to someone else on the list")

    async def _stream_collab(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """The website's My streams (Sen 2026-12-11: "let them mark collab streams ... and the collab members",
        "include collab members not on the site"): "at" (the stream's start, unix s), "on" (true = a collab),
        "with" (up to MAX_COLLAB_WITH: {"talent": a talent id = a person the bot follows} or {"name", "url"} for
        anyone else). Done like /collab add (collabs.add): the stream's old collab row is taken out first
        (collabs.unlink), then with "on" it becomes a confirmed hand-made collab whose followed members' streams
        that overlap it are linked too, everyone else a tag with their link. Discord's boards show it too."""
        from . import collabs
        at, on, raw = data.get("at"), data.get("on"), data.get("with", [])
        if isinstance(at, bool) or not isinstance(at, int) or not 1577836800 <= at <= 4102444800 \
                or not isinstance(on, bool) or not isinstance(raw, list) or len(raw) > MAX_COLLAB_WITH:
            raise Refused("not understood")
        known = {p["id"]: p for p in self.store.everyone()}
        partners: List[Dict[str, Any]] = []
        for w in raw:
            if not isinstance(w, dict):
                raise Refused("not understood")
            tid = w.get("talent")
            if tid is not None:
                if not isinstance(tid, str) or not tid.isdigit() or int(tid) not in known:
                    raise Refused("that talent is no longer followed")
                if int(tid) != person["id"]:
                    partners.append({"kind": "person", "key": int(tid), "name": known[int(tid)]["name"]})
                continue
            name, url = _text(w.get("name"), NAME_MAX), w.get("url", "")
            if not name or not isinstance(url, str) or (url and (not url.startswith("https://") or len(url) > PROMO_URL_MAX
                                                                 or any(c.isspace() for c in url))):
                raise Refused("not understood")
            partners.append({"kind": "handle", "key": name.lower(), "name": name, "url": url})
        if on and not partners:
            raise Refused("name at least one person the stream is with")
        old = self.store.collab_near(person["id"], at, MATCH_WINDOW)
        if old is not None:
            collabs.unlink(self.store, int(old["id"]))
        if on:
            collabs.add(self.store, person["id"], float(old["at"]) if old else float(at), partners,
                        title=(old or {}).get("title") or "")

    async def _series_hide(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """Hide or show one automatic playthrough ("g-" id) on the website (kv series.HIDDEN_KEY)."""
        from . import series
        sid = data.get("series")
        if not isinstance(sid, str) or not series.AUTO_RE.match(sid) or not isinstance(data.get("hidden"), bool):
            raise Refused("not understood")
        series.set_hidden(self.store, person["id"], sid, data["hidden"])

    async def _games_recheck(self, uid: int) -> None:
        """The site admin's "Look for game covers again" (vtuberhq-site dashboard.games_recheck, Sen
        2026-12-10): owner only; starts (or starts over) SiteLink._game_lookups' recheck (kv RECHECK_KEY)."""
        if uid != self.owner_id:
            raise Refused("only the owner can ask for this")
        self.store.put(RECHECK_KEY, {"at": time.time(), "asked": []})

    def email_person(self, talent_id: int) -> str:
        """The website email sign-in linked to this talent ("" = none; kv EMAIL_LINKS_KEY, set only by
        _talent_email_link). Read by apply for edits whose ``by`` is an email person."""
        return str((self.store.get(EMAIL_LINKS_KEY) or {}).get(str(talent_id)) or "")

    async def _talent_email_link(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """A manager linked (the person accepted an invite and has the authenticator on) or unlinked an
        email sign-in for this talent on the website (vtuberhq-site feature "emailtalents"). Kept apart
        from people.discord_user: it is never a Discord id. One email person per talent, one talent per
        email person. No email address ever comes here, only the "m..." id."""
        pid = data.get("person")
        if not isinstance(pid, str) or (pid and not EMAIL_PERSON_RE.match(pid)):
            raise Refused("not understood")
        links = dict(self.store.get(EMAIL_LINKS_KEY) or {})
        if pid:
            other = next((t for t, p in links.items() if p == pid and t != str(person["id"])), None)
            if other:
                name = next((p["name"] for p in self.store.everyone() if str(p["id"]) == other), "another talent")
                raise Refused(f"that email sign-in is linked to {name}")
            links[str(person["id"])] = pid
        else:
            links.pop(str(person["id"]), None)
        self.store.put(EMAIL_LINKS_KEY, links)

    async def _talent_link(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """A manager (or the owner) linked or unlinked this talent's Discord account on the website,
        by id or with an invite link the person accepted: the same as /talent link (flavrpromo/talent.py)."""
        did = data.get("discord_id")
        if not isinstance(did, str) or (did and not SNOWFLAKE_RE.match(did)):
            raise Refused("not understood")
        if did:
            other = next((p for p in self.store.everyone() if p.get("discord_user") == did and p["id"] != person["id"]), None)
            if other:
                raise Refused(f"that account is linked to {other['name']}")
        self.store.set_talent(person["id"], discord_user=did)

    @staticmethod
    def _links(raw: Any) -> List[Dict[str, str]]:
        """The talent's own links from the website: [{"label", "url"}], https only, or Refused."""
        if not isinstance(raw, list) or len(raw) > MAX_LINKS:
            raise Refused(f"at most {MAX_LINKS} links")
        out = []
        for item in raw:
            if not isinstance(item, dict):
                raise Refused("not understood")
            url = item.get("url")
            if (not isinstance(url, str) or not url.lower().startswith("https://") or len(url) > PROMO_URL_MAX
                    or any(c in url for c in " \"'<>\\`")):
                raise Refused("a link has to start with https://")
            out.append({"label": _text(item.get("label") or "", LINK_LABEL_MAX) or "", "url": url})
        return out

    @staticmethod
    def _facts(raw: Any) -> Dict[str, str]:
        """The website's Fact file: a dict with exactly the FACT_LIMITS keys, each a string within its limit; days
        real days, the hashtag one word, the credit links https. Anything else is Refused, so nothing half-saves."""
        if not isinstance(raw, dict) or not (set(FACT_LIMITS) - set(FACT_OPTIONAL) <= set(raw) <= set(FACT_LIMITS)):
            raise Refused("not understood")
        out = {}
        for key, limit in FACT_LIMITS.items():
            value = raw.get(key, "")            # only a FACT_OPTIONAL key can be missing (an older website)
            if not isinstance(value, str) or len(value) > limit or any(c in value for c in "\r\n\t"):
                raise Refused("not understood")
            out[key] = value.strip()
        for key, pattern in (("debut", DEBUT_RE), ("birthday", BIRTHDAY_RE)):
            day = out[key]
            if day:
                full = day if len(day) == 10 else "2000-" + day          # 2000 had a Feb 29
                try:
                    date.fromisoformat(full)
                except ValueError:
                    raise Refused("that day isn't on the calendar") from None
                if not pattern.match(day):
                    raise Refused("not understood")
        if out["hashtag"] and not HASHTAG_RE.match(out["hashtag"]):
            raise Refused("a hashtag is one word")
        if out["pronoun"] not in PRONOUNS:
            raise Refused("not understood")
        for key in ("art_url", "rig_url"):
            url = out[key]
            if url and (not url.lower().startswith("https://") or any(c in url for c in " \"'<>\\`")):
                raise Refused("a link has to start with https://")
        return out

    @staticmethod
    def _signoffs(raw: Any) -> List[Dict[str, str]]:
        """Sign-off lines from the website: [{"line", "emoji"}], the same limits as /me signoff add."""
        from .signoff import MAX_EMOJI, MAX_LINES, clean     # signoff.py imports discord: only when needed
        if not isinstance(raw, list) or len(raw) > MAX_LINES:
            raise Refused(f"at most {MAX_LINES} sign-off lines")
        out, seen = [], set()
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("line"), str):
                raise Refused("not understood")
            line = clean(_text(item["line"], 400) or "")
            emoji = _text(item.get("emoji") or "", MAX_EMOJI) if isinstance(item.get("emoji") or "", str) else None
            if not line or emoji is None:
                raise Refused("a sign-off line can't be empty")
            if line.lower() not in seen:
                seen.add(line.lower())
                out.append({"line": line, "emoji": emoji})
        return out

    @staticmethod
    def _promo_fields(p: Any) -> Dict[str, Any]:
        """A website promo object checked field by field into merch columns (the same limits as /me promo
        add, flavrpromo/merch.py ``add``), or Refused. Fields left out count as empty."""
        from .merch import AD_LABELS, KINDS, MAX_CODE, MAX_DAYS, MAX_LINE, MAX_NAME, one_line
        if not isinstance(p, dict):
            raise Refused("not understood")
        kind = p.get("kind")
        name = one_line(_text(p.get("title"), MAX_NAME * 2) or "", MAX_NAME)
        if kind not in KINDS or not name:
            raise Refused("a promo needs a kind and a name")

        def link(field: str) -> str:
            url = p.get(field) or ""
            if not isinstance(url, str) or len(url) > PROMO_URL_MAX or any(c in url for c in " \"'<>\\`"):
                raise Refused(f"the {field} isn't a usable link")
            if url and not url.lower().startswith(("https://", "http://")):
                raise Refused(f"the {field} has to start with https://")
            return url
        starts, ends = _date(p.get("starts")), _date(p.get("ends"))
        raw_days = p.get("days") or []
        days = [_date(d) for d in raw_days] if isinstance(raw_days, list) else [None]
        if starts is None or ends is None or None in days or len(days) > MAX_DAYS:
            raise Refused("a date couldn't be read")
        if starts and ends and ends < starts:
            raise Refused("the end date is before the start date")
        sponsor = kind == "sponsor"
        label = p.get("label") if p.get("label") in AD_LABELS else AD_LABELS[0]
        return {"kind": kind, "name": name, "link": link("url"), "picture": link("picture"),
                "line": one_line(_text(p.get("line"), MAX_LINE * 2) or "", MAX_LINE),
                "code": one_line(_text(p.get("code"), MAX_CODE * 2) or "", MAX_CODE),
                "starts": starts, "ends": ends, "days": ",".join(sorted(set(d for d in days if d))) if sponsor else "",
                "label": label if sponsor else "", "hosts_ok": 1 if sponsor and p.get("hosts_ok") is True else 0}

    async def _promo_add(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        from .merch import MAX_ITEMS
        p = data.get("promo")
        fields = self._promo_fields(p)
        if len(self.store.merch(person["id"])) >= MAX_ITEMS:
            raise Refused(f"{person['name']} already has {MAX_ITEMS} promos")
        row_id = self.store.merch_add(person_id=person["id"], hidden=1 if p.get("hidden") is True else 0,
                                      added_by=f"website:{uid or 'email'}", **fields)
        pid = p.get("id")
        if isinstance(pid, str) and pid.startswith("s-") and PROMO_ID_RE.match(pid):
            ids = dict(self.store.get("site_promo_ids") or {})
            ids[pid] = row_id
            self.store.put("site_promo_ids", dict(list(ids.items())[-500:]))     # keep the newest 500

    async def _promo_update(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        """Every field of one promo except hidden (that is promo_hide, managers only)."""
        p = data.get("promo")
        row = self._row(person, p.get("id") if isinstance(p, dict) else None)
        self.store.merch_update(row["id"], **self._promo_fields(p))

    def _row(self, person: Dict[str, Any], pid: Any) -> Dict[str, Any]:
        """The merch row a website promo id means, checked to be this talent's."""
        row_id = None
        if isinstance(pid, str) and PROMO_ID_RE.match(pid):
            row_id = (self.store.get("site_promo_ids") or {}).get(pid) if pid.startswith("s-") else int(pid)
        row = self.store.merch_row(row_id) if row_id else None
        if row is None or int(row["person_id"]) != int(person["id"]):
            raise Refused("that promo is already gone")
        return row

    async def _promo_remove(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        self.store.merch_delete(self._row(person, data.get("promo"))["id"])

    async def _promo_hide(self, person: Dict[str, Any], data: Dict[str, Any], uid: int) -> None:
        if not isinstance(data.get("hidden"), bool):
            raise Refused("not understood")
        self.store.merch_set_hidden(self._row(person, data.get("promo"))["id"], data["hidden"])


# ── the copies of the website's pictures ──────────────────────────────
class PictureCopies:
    """DATA_DIR/site_pictures: one file per picture the website made, same name. Used by SiteLink."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def path(self, name: str) -> Optional[Path]:
        return self.folder / name if PICTURE_NAME_RE.match(name or "") else None

    def has(self, name: str) -> bool:
        p = self.path(name)
        return bool(p and p.is_file())

    def save(self, name: str, data: bytes) -> None:
        p = self.path(name)
        if p is None:
            return
        part = p.with_suffix(".part")
        part.write_bytes(data)
        part.replace(p)

    def tidy(self, in_use: set, now: Optional[float] = None) -> int:
        """Delete copies no talent uses that are older than COPY_KEEP_DAYS; returns how many went."""
        now = time.time() if now is None else now
        gone = 0
        for p in self.folder.glob("*.webp"):
            if p.name not in in_use and p.stat().st_mtime < now - COPY_KEEP_DAYS * 86400:
                p.unlink()
                gone += 1
        return gone


# ── automatic pictures (Sen 2026-12-10) ─────────────────────────────────
class AutoPictures:
    """DATA_DIR/site_auto: pictures the website shows without anyone uploading them (vtuberhq-site
    docs/SYNC.md "Automatic pictures"): copies of each talent's channel avatar and of stream thumbnails
    (fetched from the platforms' picture addresses the checks already found, the same ones the boards
    use), the host's wrap / Stream Report picture of a finished stream (saved by bot.py ``_end_here``)
    and the week board with where each stream sits on it (``SiteLink._boards``). Each has a website
    picture name ("<32 hex>.webp") made from what it is (``name``), so the same thumbnail keeps one
    name; the bytes stay as made (PNG / JPEG), the website re-saves them (pictures.process).

    ``build_snapshot`` only names a picture once its file is here (``use``), and notes the platform
    addresses it still lacks (``wanted``) for ``SiteLink._fetch_auto``. Nothing here is the only copy of
    anything people made, so ``tidy`` drops files nobody asked for in AUTO_KEEP_DAYS."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.wanted: Dict[str, str] = {}     # name -> platform address, filled by ``use`` each snapshot

    @staticmethod
    def name(what: str) -> str:
        """The website name for ``what`` ("thumb:<url>", "recap:<session id>", "board:<key>:<sig>")."""
        return hashlib.md5(what.encode()).hexdigest() + ".webp"

    def path(self, name: str) -> Optional[Path]:
        return self.folder / name if PICTURE_NAME_RE.match(name or "") else None

    def has(self, name: str) -> bool:
        p = self.path(name)
        return bool(p and p.is_file())

    def save(self, name: str, data: bytes) -> None:
        p = self.path(name)
        if p is None or not data:
            return
        part = p.with_suffix(".part")
        part.write_bytes(data)
        part.replace(p)

    def use(self, what: str, url: str = "") -> str:
        """The name of ``what`` when its file is here ("" when not), and keeps it from ``tidy``. With
        ``url`` (a platform picture), a missing file goes on ``wanted`` for the next fetch."""
        name = self.name(what)
        p = self.folder / name
        if p.is_file():
            try:
                if time.time() - p.stat().st_mtime > 86400:
                    p.touch()                   # still in use: tidy keeps it
            except OSError:
                pass
            return name
        if url:
            self.wanted[name] = url
        return ""

    def tidy(self, now: Optional[float] = None) -> int:
        """Delete pictures nothing asked for in AUTO_KEEP_DAYS (``use`` refreshes the date daily)."""
        now = time.time() if now is None else now
        gone = 0
        for p in self.folder.glob("*.webp"):
            try:
                if p.stat().st_mtime < now - AUTO_KEEP_DAYS * 86400:
                    p.unlink()
                    gone += 1
            except OSError:
                pass
        return gone


def recap_key(session_id: Any) -> str:
    """AutoPictures key of a finished stream's wrap picture (bot.py ``_end_here`` saves it, ``_facts``
    names it on the stream)."""
    return f"recap:{int(session_id)}"


def avatar_url(person: Dict[str, Any]) -> str:
    """The person's channel avatar address (main platform first; accounts.avatar from the checks),
    asked at a size the website's 400 x 400 picture can use: YouTube's "=s88" becomes "=s400"
    (Twitch's profile pictures are 300 x 300 already). "" when none."""
    accs = sorted((a for a in person.get("accounts") or [] if a.get("avatar")),
                  key=lambda a: a.get("platform") != (person.get("main_platform") or "youtube"))
    if not accs:
        return ""
    url = str(accs[0]["avatar"])
    return re.sub(r"=s(\d{2,3})(-|$)", r"=s400\2", url) if "ggpht.com" in url or "googleusercontent.com" in url else url


def thumb_key(url: str, live: bool = False, now: Optional[float] = None) -> str:
    """AutoPictures key of a stream thumbnail: its address without the query (YouTube's live
    "?t=" changes every 5 minutes); a live one also gets the half hour, so it is taken again every
    LIVE_THUMB_EVERY seconds while the stream goes on."""
    base = url.split("?", 1)[0]
    if live:
        base += "#" + str(int((time.time() if now is None else now) // LIVE_THUMB_EVERY))
    return "thumb:" + base


def _thumb(auto: Optional["AutoPictures"], url: str, live: bool = False) -> str:
    """A stream's "thumb" for the push: the automatic picture's name, or "" (no auto pictures, no
    address, a Twitch game box art (portrait, not a stream picture), or not fetched yet)."""
    if auto is None or not url or not url.startswith("https://") or "boxart" in url or "box_art" in url:
        return ""
    return auto.use(thumb_key(url, live), url)


# ── /me schedule-picture: the weekly schedule picture from Discord (2026-12-03) ──
# The same picture the website's "This week's schedule" upload sets (vtuberhq-site dashboard
# picture_upload, kind "schedule"). The bot can't re-save pictures itself (no Pillow here), so it keeps
# the file as sent under a new website-style name, sets people.schedule_pic / schedule_until, and the
# next push lists the name; the website answers "missing_pictures" and SiteLink sends the file over
# (POST /api/sync/picture/<name>?kind=schedule), where vtuberhq pictures.process re-saves it as WebP
# like any upload. So the copy here may hold the PNG / JPEG as sent, under a ".webp" name.

# the first bytes of the picture formats the website takes (vtuberhq pictures.process: PNG, JPEG, WebP, GIF)
PICTURE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")


def looks_like_picture(data: bytes) -> bool:
    """PNG, JPEG, GIF or WebP by their first bytes (the website checks properly; this only keeps junk
    out of DATA_DIR/site_pictures)."""
    return data.startswith(PICTURE_MAGIC) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")


def schedule_weeks(now: float, tz: Any) -> List[Dict[str, Any]]:
    """The two weeks a schedule picture can be for, the same as the website offers them (vtuberhq-site
    pictures.week_choices; keep the two in step): [{"start": date (a Sunday), "until": unix s,
    "default": bool}] for this week and next week. Weeks run Sunday to Saturday; a week's picture
    shows until midnight at the end of the Sunday after it. Friday and Saturday default to next week."""
    today = datetime.fromtimestamp(now, tz).date()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)       # Sunday on or before today
    out = []
    for n in (0, 1):
        start = sunday + timedelta(days=7 * n)
        night = start + timedelta(days=8)
        until = int(datetime(night.year, night.month, night.day, tzinfo=tz).timestamp())
        out.append({"start": start, "until": until, "default": (n == 1) == (today.weekday() in (4, 5))})
    return out


def set_schedule_picture(store: Store, copies: PictureCopies, person_id: int, data: bytes, week: Optional[int],
                         tz: Any, now: Optional[float] = None) -> Tuple[str, Dict[str, Any]]:
    """/me schedule-picture (flavrpromo/talent.py): keep ``data`` as a new picture copy and make it the
    person's schedule picture for ``week`` (0 this week, 1 next week, None = the website's default).
    Returns (the new name, the week). Raises Refused when ``data`` isn't a picture or is too big."""
    if len(data) > MAX_PICTURE:
        raise Refused(f"That picture is over {MAX_PICTURE // (1024 * 1024)} MB.")
    if not looks_like_picture(data):
        raise Refused("That isn't a PNG, JPEG, WebP or GIF picture.")
    now = time.time() if now is None else now
    weeks = schedule_weeks(now, tz)
    pick = weeks[week] if week in (0, 1) else next(w for w in weeks if w["default"])
    name = secrets.token_hex(16) + ".webp"
    copies.save(name, data)
    store.set_pictures(person_id, schedule_pic=name, schedule_until=pick["until"])
    return name, pick


def forget_person(store: Store, archive: Any, discord_id: str) -> Dict[str, int]:
    """Take one person out of the website archive: remember their id in kv site_forgotten (zips written
    later leave them out too: archive.SiteArchive.write ``forgotten``) and clean the old zips
    (``archive.forget``; None = no archive here, only remembered). Called by SiteLink._forget (the
    website's "Delete my sign-in data") and /server forget-archive (flavrpromo/bot.py, the owner, for a
    removal request). Also takes back their yes to community streams on the website
    (flavrpromo/promo.py PUBLIC_KEY), so a person who asked to be forgotten leaves the group page too.
    Returns {"zips", "files"} changed."""
    if not SNOWFLAKE_RE.match(discord_id or ""):
        raise ValueError("not a Discord id")
    from .promo import set_public
    set_public(store, discord_id, False)
    known = list(store.get("site_forgotten") or [])
    if discord_id not in known:
        store.put("site_forgotten", known + [discord_id])
    return archive.forget(discord_id) if archive is not None else {"zips": 0, "files": 0}


def pictures_in_use(snap: Dict[str, Any]) -> Dict[str, str]:
    """{picture name: kind} for every picture the snapshot's talents and groups use (kind = the
    website's word, vtuberhq pictures.KINDS: a group's mascot picture is "mascot")."""
    out: Dict[str, str] = {}
    for t in snap.get("talents", []):
        for kind, field in (("picture", "picture"), ("banner", "banner"), ("schedule", "schedule_picture")):
            if PICTURE_NAME_RE.match(t.get(field) or ""):
                out[t[field]] = kind
    for g in snap.get("groups", []):
        if PICTURE_NAME_RE.match(g.get("mascot_picture") or ""):
            out[g["mascot_picture"]] = "mascot"
    return out


def auto_in_use(snap: Dict[str, Any]) -> Dict[str, str]:
    """{picture name: website kind} for the automatic pictures the snapshot names (AUTO_KINDS): they
    come from DATA_DIR/site_auto (``AutoPictures``), never from the website's copies."""
    out: Dict[str, str] = {}
    for t in snap.get("talents", []):
        if PICTURE_NAME_RE.match(t.get("auto_picture") or ""):
            out[t["auto_picture"]] = "picture"
        for st in [t.get("live") or {}, *(t.get("streams") or []), *(t.get("past") or [])]:
            for field in ("thumb", "recap"):
                if PICTURE_NAME_RE.match(st.get(field) or ""):
                    out[st[field]] = field
        for clip in t.get("clips") or []:               # the week's top clips (flavrpromo/clips.py)
            if PICTURE_NAME_RE.match(clip.get("thumb") or ""):
                out[clip["thumb"]] = "thumb"
        for game in t.get("games") or []:               # IGDB covers (talent page "Games")
            if PICTURE_NAME_RE.match(game.get("cover") or ""):
                out[game["cover"]] = "cover"
        # the website's Uploads row and series episodes (``_videos``): thumbnails like a stream's
        for video in [*(t.get("uploads") or []), *(e for x in (t.get("series") or []) for e in x.get("episodes") or [])]:
            if PICTURE_NAME_RE.match(video.get("thumb") or ""):
                out[video["thumb"]] = "thumb"
    for g in snap.get("groups", []):
        if g.get("board") and PICTURE_NAME_RE.match(g["board"].get("picture") or ""):
            out[g["board"]["picture"]] = "board"
    for v in (snap.get("invites") or {}).values():      # fan Discord card: the server pictures (website kind "guild")
        if PICTURE_NAME_RE.match(v.get("icon") or ""):
            out[v["icon"]] = "guild"
    return out


# ── talking to the website ─────────────────────────────────────────────
class SiteLink:
    """One per bot (flavrpromo/__main__.py, Discord half), only when ``on(settings)``. ``run`` loops
    forever; ``tick`` is one round (tests call it with a fake ``http``)."""

    def __init__(self, settings: Any, store: Store, applier: EditApplier, http: Any = None,
                 copies: Optional[PictureCopies] = None, archive: Any = None,
                 auto: Optional[AutoPictures] = None, images: Any = None, boards: Any = None,
                 game_info: Any = None, invite_lookup: Any = None):
        self.settings, self.store, self.applier = settings, store, applier
        # fan Discord card (website feature "fancard"): async code -> {"name", "members", "online", "icon_url"}, or
        # None when Discord says the invite doesn't exist (any exception = try again later). __main__ passes one
        # made from the bot's own discord.py client (fetch_invite); None = no look-ups (tests, no Discord)
        self.invite_lookup = invite_lookup
        # gameinfo.GameInfo (IGDB): ``_game_lookups`` asks it about the website's games it knows nothing
        # of yet (link, genres, cover); None = only what it already kept is sent
        self.game_info = game_info
        # automatic pictures (Sen 2026-12-10): DATA_DIR/site_auto (``AutoPictures``); ``images`` = the
        # calendar's render.ImageCache (fetches platform pictures, once each); ``boards`` = the home
        # server's calendar_post.CalendarPoster (``site_board`` draws a week board with its spots).
        # Any of them None = that part is left out (tests, no Chromium).
        self.auto, self.images, self.boards = auto, images, boards
        self.http = http                    # aiohttp.ClientSession, made in ``run`` when None
        # the picture copies (DATA_DIR/site_pictures, made by flavrpromo/__main__.py); None = no copies
        self.copies = copies
        # the change archive (flavrpromo/archive.SiteArchive, DATA_DIR/site_archive); None = no archive
        self.archive = archive
        self._last_sent = ""                # the last snapshot sent (JSON text), to skip unchanged pushes
        self._last_push = 0.0

    @staticmethod
    def on(settings: Any) -> bool:
        return bool(settings.site_url and settings.site_sync_key)

    async def _call(self, method: str, path: str, payload: Any = None, raw: Optional[bytes] = None,
                    want_bytes: bool = False) -> Any:
        """One signed request. ``payload``: JSON to send; ``raw``: bytes to send instead (a picture);
        ``want_bytes``: hand back the answer's bytes (a picture) instead of its JSON."""
        body = raw if raw is not None else b"" if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        stamp = str(int(time.time()))
        headers = {"X-VHQ-Time": stamp,
                   "X-VHQ-Signature": signature(self.settings.site_sync_key, stamp, method, path, body),
                   "User-Agent": "FlaVR-Promo-site-link"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        elif raw is not None:
            headers["Content-Type"] = "image/webp"
        if self.settings.site_access_id and self.settings.site_access_secret:
            headers["CF-Access-Client-Id"] = self.settings.site_access_id
            headers["CF-Access-Client-Secret"] = self.settings.site_access_secret
        async with self.http.request(method, self.settings.site_url + path, data=body or None,
                                     headers=headers) as resp:
            if want_bytes and resp.status == 200:
                return await resp.read()
            text = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f"{method} {path}: HTTP {resp.status} {text[:200]}")
            try:
                return json.loads(text)
            except ValueError:
                raise RuntimeError(f"{method} {path}: the answer wasn't JSON (a sign-in page? "
                                   "check SITE_ACCESS_ID / SITE_ACCESS_SECRET)")

    async def tick(self) -> Dict[str, int]:
        """One round: pull, check + save, ack, push. Returns counts (for tests and the log)."""
        got = await self._call("GET", "/api/sync/edits")
        edits = [e for e in (got.get("edits") if isinstance(got, dict) else None) or []
                 if isinstance(e, dict) and isinstance(e.get("id"), int)]
        done, refused = [], []
        # Edits handled before but not yet acknowledged (the ack call failed, or the bot stopped between saving
        # and acking) come again: answer them as before, never save them twice (helper scan 2026-12-17: a
        # promo was added twice, and a series saved once was then refused as "already there"). kv ANSWERED_KEY.
        answered = {str(k): v for k, v in (self.store.get(ANSWERED_KEY) or {}).items()}
        for e in sorted(edits, key=lambda e: e["id"]):
            if str(e["id"]) in answered:
                before = answered[str(e["id"])]
                if before:
                    refused.append({"id": e["id"], "reason": str(before)[:200]})
                else:
                    done.append(e["id"])
                log.info("Website change %s was handled before; answering again without saving it twice", e["id"])
                continue
            try:
                await self.applier.apply(e)
                self._answered(answered, e["id"], "")
                done.append(e["id"])
                data = e.get("data") if isinstance(e.get("data"), dict) else {}
                why = (f" (hides website change {data['hides']})" if "hides" in data else
                       f" (shows website change {data['shows']} again)" if "shows" in data else "")
                log.info("Website change %s saved: %s by %s%s", e["id"], e.get("op"), e.get("by_name") or e.get("by"), why)
            except Refused as why:
                self._answered(answered, e["id"], str(why)[:200] or "refused")
                refused.append({"id": e["id"], "reason": str(why)[:200]})
                log.info("Website change %s refused (%s): %s", e["id"], e.get("op"), why)
            except Exception as err:            # a bug here must not block every later change
                # not remembered: a bug fixed by an update may save it next time
                refused.append({"id": e["id"], "reason": "the bot couldn't save it"})
                log.exception("Website change %s failed: %s", e["id"], err)
        forgotten = self._forget(got.get("forget") if isinstance(got, dict) else None)
        if edits or forgotten:
            if edits:
                through = max(int(self.store.get("site_edits_through") or 0), *(e["id"] for e in edits))
                self.store.put("site_edits_through", through)
            await self._call("POST", "/api/sync/edits/ack", {"done": done, "refused": refused,
                                                            "forgotten": forgotten})
        self._note_invites(got.get("invites") if isinstance(got, dict) else None)
        await self._invite_lookups()             # fan Discord card: before the push, so it carries the results
        if self.auto is not None:
            self.auto.wanted = {}
            if self.boards is not None:
                await self._boards()
        snap = build_snapshot(self.store, self.settings.guild_id if self.settings.test_mode else 0,
                              tz=getattr(self.settings, "timezone", ""), auto=self.auto,
                              end_default=int(getattr(self.settings, "end_grace_min", 5)))
        text = json.dumps(snap, sort_keys=True)
        pushed = 0
        missing: List[str] = []
        if text != self._last_sent or time.time() - self._last_push > PUSH_AT_LEAST:
            answer = await self._call("POST", "/api/sync/snapshot", snap)
            self._last_sent, self._last_push, pushed = text, time.time(), 1
            if isinstance(answer, dict) and isinstance(answer.get("missing_pictures"), list):
                missing = [n for n in answer["missing_pictures"] if isinstance(n, str) and PICTURE_NAME_RE.match(n)]
        if self.copies is not None:
            await self._copy_pictures(snap, missing)
        if self.auto is not None:
            await self._send_auto(snap, missing)
            await self._fetch_auto()
        await self._game_lookups(snap)           # games the next push can name a page / cover for
        if self.archive is not None:
            await self._archive_if_due()
        status = dict(self.store.get("site_status") or {})
        status.update({"pulled": time.time(), "error": "", "talents": len(snap["talents"])})
        if pushed:
            status["pushed"] = self._last_push
        self.store.put("site_status", status)
        return {"done": len(done), "refused": len(refused), "pushed": pushed}

    def _answered(self, answered: Dict[str, str], edit_id: int, reason: str) -> None:
        """Remember that website change ``edit_id`` was handled ("" = saved, else why it was refused), at once,
        before the ack: kv ANSWERED_KEY keeps the newest ANSWERED_KEEP. Called by ``tick`` only."""
        answered[str(edit_id)] = reason
        if len(answered) > ANSWERED_KEEP:
            for k in sorted(answered, key=int)[:len(answered) - ANSWERED_KEEP]:
                del answered[k]
        self.store.put(ANSWERED_KEY, answered)

    def _note_invites(self, codes: Any) -> None:
        """Keep the invite codes the website's edits answer listed (kv INVITE_CODES_KEY); a website without
        feature "fancard" sends none, and then nothing is looked up or pushed. Codes are checked here too."""
        clean = sorted({c for c in (codes if isinstance(codes, list) else []) if isinstance(c, str)
                        and INVITE_CODE_RE.match(c)})[:MAX_INVITES]
        if clean != (self.store.get(INVITE_CODES_KEY) or []):
            self.store.put(INVITE_CODES_KEY, clean)

    async def _invite_lookups(self, now: Optional[float] = None) -> int:
        """Look up the listed invites that are due (never looked up, or older than INVITE_EVERY; a failed try
        waits INVITE_RETRY), at most INVITE_LOOKUPS_PER_ROUND a round, oldest first. Rows of codes the website
        no longer lists are dropped. Returns how many were asked."""
        if self.invite_lookup is None:
            return 0
        now = time.time() if now is None else now
        codes = self.store.get(INVITE_CODES_KEY) or []
        rows = {c: r for c, r in (self.store.get(INVITES_KEY) or {}).items() if c in codes}
        due = [c for c in codes if now - float((rows.get(c) or {}).get("tried") or 0) >= INVITE_RETRY
               and now - float((rows.get(c) or {}).get("checked") or 0) >= INVITE_EVERY]
        due.sort(key=lambda c: float((rows.get(c) or {}).get("checked") or 0))
        asked = 0
        for code in due[:INVITE_LOOKUPS_PER_ROUND]:
            asked += 1
            row = dict(rows.get(code) or {})
            row["tried"] = now
            try:
                found = await self.invite_lookup(code)
            except Exception as err:            # network, rate limit: keep what we had, try again later
                log.info("Discord invite look-up for the website (%s) failed: %s", code, err)
                rows[code] = row
                continue
            if found is None:
                row.update({"ok": False, "checked": now})
            else:
                row.update({"ok": True, "checked": now, "name": str(found.get("name") or "")[:100],
                            "members": int(found.get("members") or 0), "online": int(found.get("online") or 0),
                            "icon_url": str(found.get("icon_url") or "")})
            rows[code] = row
        self.store.put(INVITES_KEY, rows)
        return asked

    def _forget(self, ids: Any) -> List[str]:
        """The website's "forget" list (people who pressed "Delete my sign-in data" there; vtuberhq-site
        docs/SYNC.md): each id goes on kv site_forgotten (so later zips leave them out too) and is taken
        out of the old zips (archive.SiteArchive.forget). Returns the ids done, for the ack; an id that
        failed is left out of it, so the website lists it again next round."""
        done: List[str] = []
        for did in ids if isinstance(ids, list) else []:
            if not isinstance(did, str) or not SNOWFLAKE_RE.match(did):
                continue
            try:
                forget_person(self.store, self.archive, did)
                done.append(did)
            except Exception as err:            # a damaged zip, a full disk: tried again next round
                log.warning("Couldn't take %s out of the website archive yet: %s", did, err)
        return done

    async def _copy_pictures(self, snap: Dict[str, Any], missing: List[str]) -> None:
        """Keep a copy of every picture the data uses (download what is new) and send back the ones the
        website lost (``missing``, from its push answer). At most COPIES_PER_ROUND each way per round;
        a failure is logged and tried again next round, never stops the round."""
        in_use = pictures_in_use(snap)
        auto = auto_in_use(snap)            # sent by ``_send_auto``, never downloaded from the website
        sent = 0
        for name in missing:
            if sent >= COPIES_PER_ROUND or name not in in_use or not self.copies.has(name):
                continue
            try:
                await self._call("POST", f"/api/sync/picture/{name}?kind={in_use[name]}",
                                 raw=self.copies.path(name).read_bytes())
                sent += 1
                log.info("Sent picture %s back to the website", name)
            except Exception as err:
                log.warning("Couldn't send picture %s back to the website: %s", name, err)
        got = 0
        for name in in_use:
            if got >= COPIES_PER_ROUND:
                break
            if self.copies.has(name) or name in missing or name in auto:
                continue
            try:
                data = await self._call("GET", f"/api/sync/picture/{name}", want_bytes=True)
                if isinstance(data, (bytes, bytearray)) and 0 < len(data) <= MAX_PICTURE:
                    self.copies.save(name, bytes(data))
                    got += 1
            except Exception as err:
                log.warning("Couldn't copy picture %s from the website: %s", name, err)
        self.copies.tidy(set(in_use))

    # ── automatic pictures (``AutoPictures``, Sen 2026-12-10) ──
    async def _send_auto(self, snap: Dict[str, Any], missing: List[str]) -> None:
        """Send the automatic pictures the website said it lacks (``missing``, the push answer) from
        DATA_DIR/site_auto, with their website kind; at most COPIES_PER_ROUND, the rest next round."""
        auto = auto_in_use(snap)
        sent = 0
        for name in missing:
            if sent >= COPIES_PER_ROUND:
                break
            if name not in auto or not self.auto.has(name):
                continue
            try:
                await self._call("POST", f"/api/sync/picture/{name}?kind={auto[name]}",
                                 raw=self.auto.path(name).read_bytes())
                sent += 1
            except Exception as err:            # a picture the website refuses: logged, tried next round
                log.warning("Couldn't send automatic picture %s to the website: %s", name, err)
        self.auto.tidy()

    async def _game_lookups(self, snap: Dict[str, Any]) -> None:
        """Ask IGDB (gameinfo.GameInfo.lookup: kept 30 days, a miss asked again after a week) about the
        website's games whose kept row can't give a cover yet: never looked up, or looked up before
        covers were kept (row "v" < gameinfo.DETAIL; Sen 2026-12-10 saw old games keep their letter
        because only games without a page link were asked before). At most GAME_LOOKUPS_PER_ROUND a round.

        While the site admin's "Look for game covers again" runs (kv RECHECK_KEY, set by EditApplier
        ``_games_recheck``): every game without a cover is asked again, also fresh rows and recent misses,
        GAME_RECHECK_PER_ROUND a round, each once (its "asked" list); done when none is left."""
        if self.game_info is None:
            return
        from .games import NON_GAMES
        from .gameinfo import DETAIL
        recheck = self.store.get(RECHECK_KEY) or None
        done = set((recheck or {}).get("asked") or [])
        names = []
        for t in snap.get("talents", []):
            for g in t.get("games") or []:
                if g["name"].lower() not in NON_GAMES and g["name"] not in names:
                    names.append(g["name"])
        asked = 0
        limit = GAME_RECHECK_PER_ROUND if recheck else GAME_LOOKUPS_PER_ROUND
        for name in names:
            row = self.store.get(f"game_info.{name.strip().lower()}") or {}
            if recheck and name not in done and not row.get("cover"):
                force = True                     # the admin's ask: once per game, whatever the row says
            elif not row:
                force = False                    # never asked
            elif row.get("name") and int(row.get("v") or 0) < DETAIL:
                force = False                    # kept before covers (lookup asks again by itself)
            else:
                continue                         # known (with or without a cover), or a recent miss
            if asked >= limit:
                break
            asked += 1
            if force:
                done.add(name)
            try:
                await self.game_info.lookup(name, force=force)
            except Exception as err:
                log.info("Game look-up for the website (%s) failed: %s", name, err)
        if recheck:
            left = [n for n in names if n not in done
                    and not (self.store.get(f"game_info.{n.strip().lower()}") or {}).get("cover")]
            if left:
                self.store.put(RECHECK_KEY, {"at": recheck.get("at", time.time()), "asked": sorted(done)})
            else:
                self.store.delete(RECHECK_KEY)
                log.info("Game covers looked for again: done (%s asked)", len(done))

    async def _fetch_auto(self) -> None:
        """Fetch the platform pictures the last snapshot wanted (``AutoPictures.wanted``) through the
        calendar's picture cache (render.ImageCache: each address once, a failed one again after an
        hour), at most AUTO_PER_ROUND; the next push names them."""
        if self.images is None:
            return
        for name, url in list(self.auto.wanted.items())[:AUTO_PER_ROUND]:
            try:
                path = await self.images.fetch(url)
                if path is not None and path.is_file():
                    self.auto.save(name, path.read_bytes())
            except Exception as err:
                log.info("Couldn't fetch picture %s: %s", url[:80], err)

    async def _boards(self) -> None:
        """Draw each home-server group's week board for the website when it changed (``boards.site_board``:
        None = unchanged or no picture) and keep it in DATA_DIR/site_auto, its spots in kv
        site_board.<website key> ({"key", "week", "sig", "spots"}; ``_board`` reads it)."""
        gm = GroupMap(self.store)
        home = self.store.server
        for sk, (sid, key) in gm.by_site.items():
            if sid != home:
                continue                         # other servers' boards: their own posters (not yet)
            if gm.info[sk].get("site_hidden"):
                continue                         # hidden from the website: no board to draw for it
            old = self.store.get(f"site_board.{sk}") or {}
            try:
                made = await self.boards.site_board(key, old.get("sig") or "")
            except Exception as err:
                log.warning("Week board for the website (%s) failed: %s", key, err)
                continue
            if made is None:
                continue
            week, sig, png, spots = made
            bkey = f"board:{sk}:{week}:{hashlib.md5(png).hexdigest()[:12]}"
            self.auto.save(self.auto.name(bkey), png)
            self.store.put(f"site_board.{sk}", {"key": bkey, "week": week, "sig": sig, "spots": spots})

    # ── the archive (flavrpromo/archive.py) ──
    def _tz(self):
        from zoneinfo import ZoneInfo
        try:
            return ZoneInfo(getattr(self.settings, "timezone", "") or "UTC")
        except Exception:
            return ZoneInfo("UTC")

    async def _archive_if_due(self, now: Optional[float] = None) -> None:
        """Run an archive round when kv site_archive "next" has passed (the very first time: now), then
        set the next ARCHIVE_HOURS slot. A failed round is noted and tried again at the next tick, never
        stops the website link."""
        from .archive import next_slot
        now = time.time() if now is None else now
        state = dict(self.store.get("site_archive") or {})
        if state.get("next") and now < float(state["next"]):
            return
        try:
            state.update(await self.archive_round(now))
            state.update(next=next_slot(now, self._tz()), error="")
        except Exception as err:
            state["error"] = str(err)[:300]
            log.warning("Website archive round failed (tried again next minute): %s", err)
        self.store.put("site_archive", state)

    @staticmethod
    def _archive_rows(got: Any) -> Dict[str, List[Dict[str, Any]]]:
        """The website's archive answer, keeping only rows whose ids and names are safe to use in
        file names inside the zip (anything else is left for a person to look at on the website)."""
        from .archive import KEY_RE
        got = got if isinstance(got, dict) else {}

        def rows(key: str) -> List[Dict[str, Any]]:
            v = got.get(key)
            return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []
        wiki = [w for w in rows("wiki") if isinstance(w.get("id"), int) and w.get("kind") in ("talent", "group")
                and isinstance(w.get("key"), str) and KEY_RE.match(w["key"])]
        edits = [e for e in rows("edits") if isinstance(e.get("id"), int)]
        pics = [p for p in rows("pictures") if isinstance(p.get("name"), str) and PICTURE_NAME_RE.match(p["name"])]
        # front page articles (website feature "articles"): each save, and Sen's writer changes
        arts = [a for a in rows("articles") if isinstance(a.get("id"), int) and isinstance(a.get("article"), int)]
        writers = [w for w in rows("writers") if isinstance(w.get("id"), int)]
        return {"wiki": wiki, "edits": edits, "pictures": pics, "articles": arts, "writers": writers}

    async def archive_round(self, now: Optional[float] = None) -> Dict[str, Any]:
        """One archive round: collect, zip, check, ack, as many
        batches as the website has (at most ARCHIVE_BATCHES), then send back wiki versions the website
        lost. Returns what goes into kv site_archive."""
        now = time.time() if now is None else now
        out: Dict[str, Any] = {"last": now, "items": 0, "returned": 0}
        got: Any = None
        for _ in range(ARCHIVE_BATCHES):
            got = await self._call("GET", "/api/sync/archive")
            batch = self._archive_rows(got)
            if not any(batch.values()):
                break
            files: Dict[str, bytes] = {}
            for p in batch["pictures"]:
                name = p["name"]
                try:
                    data = await self._call("GET", f"/api/sync/picture/{name}", want_bytes=True)
                    if isinstance(data, (bytes, bytearray)) and 0 < len(data) <= MAX_PICTURE:
                        files[name] = bytes(data)
                except Exception as err:
                    log.warning("Archive: couldn't fetch picture %s (tried again next round): %s", name, err)
            path = self.archive.write(batch, files, self.settings.site_url, now=now, tz=self._tz(),
                                      forgotten=self.store.get("site_forgotten") or [])
            ack = {"wiki": [w["id"] for w in batch["wiki"]], "edits": [e["id"] for e in batch["edits"]],
                   "pictures": [p["name"] for p in batch["pictures"] if p["name"] in files],
                   "articles": [a["id"] for a in batch["articles"]], "writers": [w["id"] for w in batch["writers"]]}
            await self._call("POST", "/api/sync/archive/ack", ack)
            n = sum(len(v) for v in ack.values())
            out.update(file=path.name, items=out["items"] + n)
            log.info("Website archive: %s (%d wiki versions, %d changes, %d pictures, %d article saves, "
                     "%d writer changes)", path.name, len(ack["wiki"]), len(ack["edits"]), len(ack["pictures"]),
                     len(ack["articles"]), len(ack["writers"]))
            more = got.get("more")
            got = None                  # its counts are from before the ack: ask again below
            if not more or not n:
                break
        if got is None:
            got = await self._call("GET", "/api/sync/archive")
        if isinstance(got, dict):
            out["returned"] = await self._send_back(got)
        return out

    async def _send_back(self, got: Dict[str, Any]) -> int:
        """When the website holds fewer ARCHIVED wiki versions than the zips (wiki_total minus the ones
        still waiting, against SiteArchive.wiki_count), send every archived version back in batches; the
        website keeps only the ones it lacks. Then the gallery pictures it says it is missing. Returns
        how many versions it added."""
        total, waiting = got.get("wiki_total"), (got.get("waiting") or {}).get("wiki_revs", 0)
        if not isinstance(total, int) or not isinstance(waiting, int):
            return 0
        held = self.archive.wiki_count()
        if total - waiting >= held:
            return 0
        log.warning("Website archive: the website has %d archived wiki versions, the zips hold %d. Sending them back.",
                    total - waiting, held)
        added, missing, chunk = 0, set(), []

        async def send(rows: List[Dict[str, Any]]) -> None:
            nonlocal added
            answer = await self._call("POST", "/api/sync/archive/return", {"wiki": rows})
            if isinstance(answer, dict):
                added += int(answer.get("added") or 0)
                missing.update(n for n in answer.get("missing_pictures") or [] if isinstance(n, str))
        for row in self.archive.wiki_versions():
            chunk.append(row)
            if len(chunk) >= RETURN_BATCH:
                await send(chunk)
                chunk = []
        if chunk:
            await send(chunk)
        for name in sorted(missing):
            data = self.archive.picture(name)
            if data:
                try:
                    await self._call("POST", f"/api/sync/picture/{name}?kind=gallery", raw=data)
                except Exception as err:
                    log.warning("Archive: couldn't send picture %s back: %s", name, err)
        log.info("Website archive: the website took back %d wiki version(s)", added)
        return added

    async def run(self) -> None:
        """Forever: a round every SITE_EVERY_SEC seconds. A failed round is logged (once per kind of
        error, so a website that is down doesn't fill the log) and tried again next time."""
        import aiohttp
        own = self.http is None
        if own:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT))
        log.info("Website link on: %s every %s s", self.settings.site_url, self.settings.site_every)
        last_error = ""
        try:
            while True:
                try:
                    counts = await self.tick()
                    if last_error:
                        log.info("Website link works again")
                    last_error = ""
                    if counts["done"] or counts["refused"]:
                        log.info("Website: %d change(s) saved, %d refused", counts["done"], counts["refused"])
                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    msg = str(err) or type(err).__name__
                    if msg != last_error:
                        log.warning("Website link: %s (trying again every %s s)", msg, self.settings.site_every)
                    last_error = msg
                    status = dict(self.store.get("site_status") or {})
                    status["error"] = msg[:300]
                    self.store.put("site_status", status)
                await asyncio.sleep(self.settings.site_every)
        finally:
            if own:
                await self.http.close()
