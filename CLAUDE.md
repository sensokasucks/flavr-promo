# FlaVR Promo — notes for Claude

Discord bot that promotes a group of streamers: go-live cards, the weekly calendar boards, the
Friday / Monday reviews, day focus posts, talent channels, the community calendar and copy-ready
share text. Python 3.12, discord.py, aiohttp, SQLite, Playwright Chromium for the pictures. Runs in
Docker on the owner's Linux box via Portainer. Split from FlaVR Bot (sensokasucks/flavr-bot) on
2026-11-20; Stream Core, Wake-on-LAN, server care and the after-stream recap stay there. Other
streamer groups should be able to run their own copy, so keep owner-specific names in settings.

Rules

- Every code change carries human-readable comments: what a file is for, who calls a function,
  which setting drives it, units, and what must stay in sync. Fix comments a change makes wrong.
- Settings are environment variables: `flavrpromo/config.py` and `.env.example` stay in step.
- `/live.json` (flavrpromo/server.py) is read by FlaVR Bot (its `PROMO_URL`); keep its shape or
  change both repos together.
- Platforms: official, documented APIs only, batched and slow (no page scraping). The owner
  doesn't want to risk a ban. One exception, Sen 2026-12-15: Kick's VOD list (KICK_VODS, off by default,
  `platforms/kick.py` top), the JSON Kick's own videos page reads (no sign-in, one channel every few seconds);
  any failure falls back to the videos-page link.
- Every Discord message uses `allowed_mentions` none.
- Weekly calendar decisions (owner): week runs Sunday to Saturday; preview Sunday 10 AM; reviews
  Friday 10 AM (Mon-Thu) and Monday 10 AM (Fri-Sun), no Saturday recap (2026-11-20); YouTube's costly
  past-stream look-ups only for people the free checks saw active; FlaVR board uses the logo and
  its colours, Friends board plain teal; main platform default YouTube. Plan docs (Claude Docs):
  "Weekly FlaVR calendar plan", "FlaVR Bot presenter plan" (sign-off lines, game history, hosts).
- Master list (2026-12-03, plan doc "FlaVR Promo on 5 Discord servers"): people / accounts / sessions /
  scheduled / uploads hold each streamer ONCE; `follows` says which Discord server follows whom, in
  which group, hidden or not. Read `grp` / `hidden` only from the rows `Store` returns (never from the
  old people columns, which are kept filled for the home server so a roll-back still works). New
  reading code takes a `server` argument (None = the home server, GUILD_ID).
- Many servers (2026-12-03, docs/SERVERS.md): a `Store` call without `server` means the CURRENT server
  (`store.as_server(id)`, home by default). kv keys are per server unless listed in `store.SHARED_KEYS`:
  a new key about a streamer or the whole bot goes there. Code that DMs the owner or uses a home-only
  thing (talent channels, hosts, collabs, community calendar) checks `store.is_home()`; a new home-only
  command goes in `bot.HOME_ONLY`, one that changes a streamer's shared facts in `bot.SHARED_FACTS`.
  Data-side code uses `store.everyone()`, never `people()`.
  Home follows GUILD_ID at start-up (`__main__.settle_home`): `/server move` + a changed GUILD_ID is a real
  move (`Store.move_home` forgets the old server's places); a new kv key holding a channel, message or
  role id of the home server goes in `Store.HOME_PLACE_KEYS` and in `Store.forget_strays` (the tidy-up
  `/server move <home's own id>` runs).
- Test stack (docs/TEST_STACK.md, `TEST_MODE`): every channel look-up goes through
  `PromoBot.get_channel`, which is what keeps a copy of live data from posting in live servers. Don't
  fetch channels any other way (`fetch_channel`, stored webhook URLs).
- Two containers (2026-12-03, `flavrpromo/link.py`, `PROMO_ROLE` data / discord / all): the watcher
  half must never touch Discord and the Discord half must never run timed platform checks. What the
  watcher tells the bot goes through the `outbox` table, what the bot asks of the watcher through
  `jobs`, and what the bot reads of the watcher's memory through kv "watcher_state"; a new call
  between the halves needs one of those three, and must still work with role "all".
  The one exception is a restore (the database itself is swapped): note files in DATA_DIR,
  `link.restore_watch` / `link.wait_for_restore`; the Discord half unpacks, the Data half waits.
- Backups (`flavrpromo/backup.py`, docs/BACKUP.md): a new file or folder in DATA_DIR is packed unless
  it is in `SKIP_DIRS`; a new setting goes in `config.ENV_NAMES` so a locked backup carries it.
  The Backups page's Restore never touches the open database: it leaves `restore-pending.json`, stops
  the bot, and `restore_pending` unpacks at the top of `__main__.main()` before `Store` is opened.
- Website link (2026-12-03, `flavrpromo/sitelink.py`, docs/SITE_LINK.md): runs in the Discord half, always
  calls out (the website never calls home), signs every request with SITE_SYNC_KEY, and checks every
  website change again (owner, the talent's own discord_user, or Manage Server asked of Discord) before
  saving. The push format must match vtuberhq-site docs/SYNC.md; change both repos together.
  Website pictures: names only in people.picture / banner / schedule_pic; the files' copies in
  DATA_DIR/site_pictures (`sitelink.PictureCopies`), never served by this bot.
  Email-linked talents (2026-12-10, website feature "emailtalents"): `talent_email_link` (manager/owner only) keeps
  the website's email sign-in id ("m" + 16 hex, `sitelink.EMAIL_PERSON_RE`) in kv `site_email_people`, never in
  discord_user; edits with that id as `by` are accepted only for `sitelink.EMAIL_OPS` of that one talent.
  Website "Add a talent" (2026-12-10): `talent_add` (owner or Manage Server in the group's server) is done by
  `sitelink.EditApplier._talent_add` with the same rules as bot.py `friend_add`; keep the two in step.
  Independent (Sen 2026-12-10): each pushed group carries "kind" (`sitelink.group_kind`: built-in Friends /
  Community are lists); the website shows people only in lists under "Independent". `talent_add` with group
  `independent` (`sitelink.INDEPENDENT_KEY`) follows them in the home server's Friends, and MOVES someone home
  already follows (by that channel or name) there from FlaVR or any home group (Sen 2026-12-12).
  Community streams on the website (2026-12-03): only people in kv "promo.public" (their own yes,
  `/community website` or the website's "community_public" edit, which only the talent themselves may
  make); the push never carries a poster's Discord name or id (`sitelink._community`).
  Automatic pictures (2026-12-10, `sitelink.AutoPictures`, DATA_DIR/site_auto, not backed up): channel avatars,
  stream thumbnails, wrap pictures (bot.py `_recap_for_site`) and the week board with clickable spots
  (`CalendarPoster.site_board`, render `_spot` / `Screenshotter.png_spots`); fields = vtuberhq-site docs/SYNC.md
  "Automatic pictures".
  Talent page extras (Sen 2026-12-10): past streams carry "played" (segments in order) and "peak"; games carry
  IGDB's link / genres / year / cover (gameinfo.cached; cover = an automatic picture, kind "cover") and their
  newest VODs; talents carry 30-day "stats" and collab "partners" (confirmed collabs, 90 days); `SiteLink._game_lookups` asks IGDB about at most GAME_LOOKUPS_PER_ROUND games a round (never asked, or a row older than gameinfo.DETAIL); the website's `games_recheck` (owner only, kv RECHECK_KEY) re-asks every game without a cover once.
  Uploads, series and premieres (Sen 2026-12-10, website feature "videos"; `flavrpromo/series.py`, `sitelink._videos`):
  talents carry "uploads" (table uploads) and "series" (automatic game playthroughs from VODs + the table "series"
  rows the website's My series makes: a playlist of their OWN YouTube channel, or links put in order by hand);
  series_* edits are checked like talent_update; the watcher (data half) reads due playlists after each YouTube
  check (`series.refresh`, quota: 1 unit per 50 videos, every 12 h). Premieres: `store.premiere_ids`, Tile.premiere.
  Episode order + games of a stream (Sen 2026-12-11, docs/SITE_LINK.md): `series_episodes` (kv `series.FIXES_KEY`,
  sent back as series "order" / "fixes"; the WEBSITE applies them) and `stream_games` (kv `series.STREAM_GAMES_KEY`,
  `sitelink._games_for` on live / planned / finished, `series.playthroughs` counts them); both like talent_update
  and in EMAIL_OPS. The match window (`sitelink.MATCH_WINDOW`) = vtuberhq-site `sitedata.STREAM_MATCH`.
  `stream_collab` (same people) = `collabs.unlink` + `collabs.add`, so website collabs are ordinary hand-made
  collabs (Discord boards too); the push's `collab_with` comes from `sitelink._collab_with`.
  Stream channels from the website (Sen 2026-12-12, docs/SITE_LINK.md): `talent_channels` (the whole list; pushed
  channels carry "id" + "typed") = `EditApplier._talent_channels` + `Store.set_accounts` (one transaction), the same
  rules as /friend edit + /friend drop; a manager only while one server follows them (`_may_change_channels`, like
  `bot.SHARED_FACTS`). In EMAIL_OPS.
  Fact file (Sen 2026-12-12, website feature "facts"): talent_update "facts" = the whole dict, checked by
  `EditApplier._facts` (`sitelink.FACT_LIMITS` = vtuberhq-site `sitedata.FACT_LIMITS`), kept in people.facts, pushed back.
  Its `pronoun` (she / he / they, a mix like "she/they", or "", `sitelink.PRONOUNS`, Sen 2026-12-15 / 16) is for the hosts only: `kobold.pronoun_note`
  adds it to every KoboldCpp request for the people named; never post or push it anywhere public.
  Top clips of the week (Sen 2026-12-16, website feature "clips", `flavrpromo/clips.py`): the data half asks Twitch's
  Get Clips once per Twitch account with the schedules (`watcher.refresh_schedules`), keeps them in kv `site_clips`;
  talents carry "clips" in the push (thumbs = automatic pictures). `clips.MAX_CLIPS` / `DAYS` = vtuberhq-site clips.py.
  Hidden groups (Sen 2026-12-10): groups.EXTRAS "site_hidden" (/group website or the website's group page) is
  sent as group "site_hidden"; the website leaves the group off its public pages and no board is drawn for it.
  Fan Discord card (Sen 2026-12-16, website feature "fancard", docs/SITE_LINK.md): the website lists invite codes in
  its edits answer (`invites`); `SiteLink._invite_lookups` asks Discord (official `fetch_invite`) a few a round
  (`INVITE_LOOKUPS_PER_ROUND`, every `INVITE_EVERY`) and pushes name / counts / ok / icon (automatic picture kind "guild").
  Website archive (`flavrpromo/archive.py`, 2026-12-03): 6-hourly zips in DATA_DIR/site_archive; ack the
  website only after `SiteArchive.check` read the zip back. Format = vtuberhq-site docs/SYNC.md "The archive"
  (wiki, edits, pictures, and since the website's writer role: articles, writers; a new kind goes in
  `archive.INDEX_LISTS`, `SiteLink._archive_rows` and the ack).
  A person taken out (`SiteArchive.forget`, kv site_forgotten) stays out of every later zip: a new
  who-made-it field in the website's rows goes in `archive.WHO_FIELDS`.
- Channel numbers (Sen 2026-12-16, website features "goals" + "numbers", `flavrpromo/counts.py`, docs/SITE_LINK.md): the
  data half asks Twitch followers (one Get Channel Followers per account) and YouTube subscribers (channels.list
  statistics, 1 unit per 50) every 6 h (`watcher.run_schedules`), kv `site_counts`; the push's talent `counts` adds
  minutes / streams per week / month / year / all (`store.stream_totals`). Field names = vtuberhq-site numbers.py.
- Talent status (Sen 2026-12-16, website feature "status", `flavrpromo/talent_status.py`, docs/SITE_LINK.md):
  edit `talent_status` = `EditApplier._talent_status` (state / independent / move; a move needs both groups'
  managers, each asked of Discord again). Hiatus / graduated people are in kv `site_talent_status`; the watcher
  skips them (`paused_ids`) everywhere it reads `store.accounts` or loops over people for look-ups.
- Port 3871's door check (helper scan 2026-12-17, `flavrpromo/guard.py`, middleware in `Server.app`): every request's
  Host must be a home-network address (or PAGE_HOSTS / WEB_ADDRESS), changes only from our own pages (Origin /
  Sec-Fetch-Site), and SETTINGS_PASSWORD (optional) guards `guard.PRIVATE` (/settings..., /hosts/...): a new owner-only
  page goes under one of those. Website edits of a talent several servers follow: only the talent or the owner
  (`sitelink.SHARED_TALENT_OPS`, keep in step with `bot.SHARED_FACTS`). Background loops catch their own round errors;
  `link.watch_tasks` DMs the owner when a Discord-side task still dies.
- Tests: `python -m pytest` (no network). CI runs them on every push.
- `.bat` files (if any) stay ASCII + CRLF (`.gitattributes`).
