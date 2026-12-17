# The website link (bot → vtuberhq.com)

The bot sends the website the servers, groups, talents and their promos, so the website's dashboard
shows real data instead of the made-up demo. For the public talent and group pages (2026-12-03) each
talent also carries their channels, X handle, own links, sign-off lines, most-streamed games, the stream
on now, this week's planned streams (platform schedules and /friend schedule times, collabs marked)
and last week's finished ones (with VOD links), plus the bot's TZ. Changes people make on the website
(a group's name, blurb or colour, its "Join our Discord" invite link and its mascot's name, lines and
picture, its colour scheme on the website (kept only to send back, vtuberhq-site docs/THEMES.md), whether it
shows on the website at all ("site_hidden", same as `/group website`; Sen 2026-12-10); a talent's name, tagline, bio, X handle, X posts box on/off, own
links and sign-off lines; promos added, removed or hidden; the talent's picture, banner and weekly
schedule picture; a manager hiding a talent's change, which comes back as an ordinary change putting
the old values back; a manager linking a talent to a Discord account, by id or with an invite link) come
back here, are checked again, and are saved into the bot's own database. Linking from the website is
the same as `/talent link`: only Manage Server or you, never an account already linked to someone else.

**Game covers (2026-12-10):** the bot asks IGDB about the website's games a few a round: games never
asked, and games asked before covers were kept. The website's **Look for game covers again** button
(dashboard overview, site admin only) arrives as `games_recheck` (only you): every game without a cover is
asked again once, 8 a round, until none is left (kv `site_games_recheck`). Non-games like Just Chatting
keep their letter.

**Talents without Discord (2026-12-10, website feature `emailtalents`):** a manager can also link a talent
to a website **email sign-in** (`talent_email_link`, an id like `m0123456789abcdef`, never an email
address). The bot keeps it in kv `site_email_people` (talent id -> that id), apart from the Discord link.
From then on that person's own page changes (name, tagline, bio, links, sign-off lines, pictures, their
promos) are accepted, for that one talent only; they can't hide changes, link accounts, or set community
streams (those come from Discord posts). Unlinking on the website stops their changes at once.

**Adding talents from the website (2026-12-10):** the website admin's **All talents** page has **Add a
talent** (name, group, one channel). It arrives as `talent_add` and is done like `/friend add` in that
group's server: only you or someone with Manage Server there; a channel already on the list means that
person is followed instead; a name another server follows without that channel is refused unless it was you.
The talent shows on the website after the next push, ready for an invite link.

**Independent (2026-12-10):** the website gives solo VTubers a group page of their own, **Independent**.
Each group in the push says its `kind`: `friends` / `community` for the built-in lists, `group` for
everything else (`sitelink.group_kind`). Anyone the bot follows only in lists shows under Independent on
the website (and still on the Friends page); following them in a real group moves them out. Nothing to set
here. The website's Add a talent can pick **Independent (no group)** (`talent_add` with group
`independent`): they are followed in the home server's Friends, only by you or Manage Server at home. Someone already
followed here (in FlaVR, say) is moved into Friends; the website's **Make Independent** button does that.

**Community streams (2026-12-03):** the community calendar's streams (`/community schedule`, the
message menu) go to the website's **Community** group page only for people who said yes:
`/community website show:True` in Discord, or a talent ticking "Show my community calendar streams" on
their own website page (only they can, not you and not a manager: it's their own yes).
`/community website show:False` (or unticking) takes them off with the next push. The website gets the
platform, the channel's name, title, game, time and link, never the poster's Discord name or id.

**Pictures:** the website keeps the uploaded pictures; the bot keeps a copy of every one in use in
`DATA_DIR/site_pictures` (so the nightly backup holds them), downloading new ones after each round.
If the website ever loses some (a new Nanode, a lost volume), it says so and the bot sends them back.
Copies nobody uses any more are deleted after a year. Code: `flavrpromo/sitelink.py`.

**Archive of website changes:** at midnight, 6 AM, noon and 6 PM (the bot's `TZ`; the first one right
after the bot starts) the bot also collects every save made on the website since the last time
(dashboard changes, wiki page versions, uploaded pictures, with who and when) into one zip in
`DATA_DIR/site_archive`, named by date and time (`site-2026-12-03_1800.zip`). Nothing changed = no zip.
It reads the zip back before telling the website it has it, so nothing is lost if the PC stops half way.
A zip opens with any zip program: `index.json` lists who changed what and when, each wiki version is a
plain `.txt` (plus a `.json` copy), pictures are in `pictures/`, every save of a front page article
is in `articles/<article>/<save>.txt` (plus `.json`), and every writer change you or a writer made
(adding, changing or removing a writer, a new byline or bio) is in `writers/`. If the website ever has fewer wiki
versions than the zips (a new Nanode, a lost volume), the bot sends them back by itself, with their
gallery pictures. Zips are kept for good for now (how long to keep them is still your call) and the
nightly backup packs them like the rest of `DATA_DIR`. Code: `flavrpromo/archive.py`. The website's
side: sensokasucks/vtuberhq-site, `vtuberhq/sync.py` and its `docs/SYNC.md` (the format; keep both in
step).

**Taking someone out of the archive (2026-12-03):**
- When someone presses "Delete my sign-in data" on the website, the bot rewrites every old zip with their Discord id and Discord name taken out. Who-made-it becomes `(removed)`.
- The changes themselves stay, the same as in the website's own page histories.
- Later zips leave them out too, because their id is kept in kv `site_forgotten`.
- For someone who asks you by email or in Discord, `/server forget-archive user:<their id>` does the same by hand.
- Code: `SiteArchive.forget` in `flavrpromo/archive.py`.

**Automatic pictures (Sen 2026-12-10):** the website also shows pictures nobody uploads, all sent by
this bot and re-saved by the website (vtuberhq-site docs/SYNC.md "Automatic pictures"):
- each talent's **channel avatar** (shown only while they uploaded no picture on the website),
- **stream thumbnails** (YouTube waiting rooms, live and VOD pictures; Twitch game box art is left out),
- the host's **"That's a wrap" / Stream Report** picture of each finished stream (saved when the go-live
  card turns into "was live"; needs hosts on, like in Discord),
- each home group's **week board**, drawn like the Discord post, with where every stream sits on it so
  the website can make each one clickable. Drawn again when the week changes (and every 20 minutes
  while someone is live).
They live in `DATA_DIR/site_auto` (not in the nightly backup: made again by themselves, and the website
keeps them), up to 12 platform pictures are fetched a round, and a file nothing asked for in 14 days
is deleted. Nothing to set up: it is on whenever the website link is on.

**Schedule picture from Discord (2026-12-03):** `/me schedule-picture picture:<file>` sets the same weekly
schedule picture as the website's upload (this week, or next week from Friday on, or pick `week`).
- The bot keeps the file in `DATA_DIR/site_pictures`.
- The next round sends it to the website, which re-saves it like any upload.
- `/me schedule-picture-off` takes it off.
- Only works while the website link is on.

* **Home always starts the connection.** The website never calls your PC; no port opens on the router.
* Every request is signed with `SITE_SYNC_KEY`, a long random word both sides share. Without it the
  website refuses the request; with an old timestamp too (5 minutes).
* Every change from the website is checked again here before it is saved: the talent themselves,
  someone with **Manage Server** in a server that follows them (asked of Discord at that moment), or
  you (`OWNER_ID`). Anything else is refused, and the website shows the reason under "Latest changes".
* Off until `SITE_URL` and `SITE_SYNC_KEY` both have a value.

**Test first.** Hook up the **test** bot stack to the **test** website (test.vtuberhq.com). The live
bot and the live website come later, on your word, with their own key.

## What you need

* The website's test stack running with sign-in (vtuberhq-site `docs/SIGN_IN.md`).
* The bot's test stack (`docs/TEST_STACK.md`), with a copy of the live data (Backups page →
  **Copy from the live bot**).
* About 15 minutes.

## Part 1: make the shared key (1 minute)

1. In your password manager, make a new random password: **40 characters, letters and digits only**
   (no symbols, so nothing breaks in Portainer).
2. Save it as "VTuberHQ test sync key". This is `SITE_SYNC_KEY` for both stacks below.

## Part 2: a Cloudflare service token (the test website is behind Cloudflare Access)

The bot isn't a person and can't type the email code, so it gets its own pass.

1. Open https://one.dash.cloudflare.com → your team (polished-surf-9049).
2. Left menu: **Access controls** → **Service credentials** → **Service Tokens** tab →
   **Create Service Token**.
3. Name: `flavr-promo-test`. Duration: **Non-expiring**. **Generate token**.
4. Copy the **Client ID** and the **Client Secret** into your password manager. Cloudflare shows the
   secret only this once. They are `SITE_ACCESS_ID` and `SITE_ACCESS_SECRET`.
5. Left menu: **Access controls** → **Applications** → the test site's application (test.vtuberhq.com)
   → **Edit** (or the three dots → **Edit**) → **Policies** tab.
6. **Add a policy** (or **Create new policy**): Policy name `bot sync`, **Action: Service Auth**.
   Under **Include**: Selector **Service Token**, Value `flavr-promo-test`. **Save**.
   Make sure the application lists this policy as well as your email one, and **Save** the application.

## Part 3: the website's test stack (Portainer, Nanode)

1. Portainer → environment **vtuberhq-front** → **Stacks** → `vtuberhq-site-test` → **Editor**.
2. **Environment variables** → **Advanced mode**, add:
   ```
   SITE_SYNC_KEY=the key from part 1
   ```
3. **Update the stack**. The log shows `Home bot sync address on (/api/sync)`.

## Part 4: the bot's test stack (Portainer, home PC)

1. Portainer → your home environment → **Stacks** → the FlaVR Promo **test** stack → **Editor**.
2. **Repository reference**: the branch to try (after the merge: `refs/heads/main`).
3. **Environment variables** → **Advanced mode**, add:
   ```
   SITE_URL=https://test.vtuberhq.com
   SITE_SYNC_KEY=the key from part 1
   SITE_ACCESS_ID=the Client ID from part 2
   SITE_ACCESS_SECRET=the Client Secret from part 2
   ```
4. **Update the stack** with **Re-pull image and redeploy** on.
5. The Discord container's log (the one without `-data`) shows
   `Website link on: https://test.vtuberhq.com every 60 s`. No warning after it = it works.

## Part 5: try it

1. Open https://test.vtuberhq.com/dashboard and sign in. The orange "Made-up data" note is gone, and
   the overview shows your real servers, groups and talents. "Last sent from home" shows a time.
2. Change a group's blurb on the website. Within a minute the change shows as **done** under "Latest
   changes", and the group's details in the bot carry it (`/group list`).
3. On the group's Edit page, set the mascot's name and a line (and an invite link if you want the
   "Join our Discord" button). The group page shows the speech bubble at once; within a minute or two
   the change shows **done**, and an uploaded mascot picture gets its copy in `site_pictures` too.
4. Add a promo on a talent page. Within a minute `/friend promo list` shows it in Discord.
5. Upload a picture on a talent's My page. Within a minute or two it shows **done**, and a `.webp` file
   with the same name appears in the bot's data folder under `site_pictures`.
6. In the test server, run `/community website show:True` and add one of your streams with
   `/community schedule`. Within a minute or two it shows under "Community streams" on the test
   website's Community group page (`https://test.vtuberhq.com/?group=community`).
7. On the test stack only **you** (`OWNER_ID`) and talents linked with `/talent link` can change
   things: the test bot is only in the test server, so it can't confirm Manage Server in the live
   servers, and changes from live-server managers come back **refused**. That is expected on test.

## When something goes wrong

| What the bot log says | Why | Fix |
|---|---|---|
| `Website link off: SITE_URL and SITE_SYNC_KEY both need a value` | One of the two is empty | Part 4 step 3 |
| `HTTP 401 bad signature` | The keys on the two stacks differ | Paste the same key into both (parts 3 and 4) |
| `HTTP 401 missing or stale X-VHQ-Time` | The PC's clock is more than 5 minutes off | Switch on automatic time on the PC |
| `HTTP 403` or `the answer wasn't JSON (a sign-in page?)` | Cloudflare Access didn't accept the service token | Part 2 steps 5 and 6; check the ID and secret in part 4 |
| `HTTP 404` | Sync is off on the website (`SITE_SYNC_KEY` missing or shorter than 32) | Part 3 |
| `Website archive round failed` | Writing or checking the zip failed (disk full?), or the website didn't answer | Tried again the next minute; nothing is cleared on the website until a zip checks out |
| A change shows **refused** on the website | The bot checked and said no; the reason is shown | Usually expected (see part 5 step 5) |

## Going live later (only on your word)

A **new** key (part 1 again, saved as the live one), `SITE_SYNC_KEY` on the live website stack and on
the live bot stack, `SITE_URL=https://vtuberhq.com` on the live bot, and **no** `SITE_ACCESS_*` (the
live website isn't behind Access).

## Talent page extras (2026-12-10)

For the website's livelier talent pages each finished stream also carries `played` (its games in order
with minutes, from `segments`) and `peak` (the most viewers seen), and each most-streamed game carries
what IGDB said about it (`gameinfo`: its page link, genres, year, cover) plus its newest VODs. The cover
is an automatic picture (kind `cover`, fetched from IGDB's image server like any platform picture). A game
nothing is known about yet is looked up on IGDB by the website link itself, at most
`GAME_LOOKUPS_PER_ROUND` a round (each kept 30 days, a miss asked again after a week). Each talent also
carries `stats` (the last 30 days: streams, minutes, longest stream in minutes, the game played longest;
`null` when they didn't stream) and `partners` (people they had confirmed collabs with in the last 90 days,
`[{"id", "times"}]`, most often first). Fields: vtuberhq-site docs/SYNC.md.

## Every platform's VOD (2026-12-16)

A stream that ran on Twitch, YouTube and Kick at once has a VOD on each. `Watcher.find_vods` asks every
platform the stream was on when it ends (one Twitch archive look-up and, with KICK_VODS, one Kick list read
more than before) and keeps the real VOD links in `sessions.vod_links` (`{platform: link}`; backfill,
`_add_missed` and `_kick_vod_in` add to it later). Each past item in the push carries `vods`:
`[{"platform", "url"}]` in `store.PLATFORMS` order (`sitelink._vods_of`, which also counts the main
`vod_url`, so older streams still give their one VOD). The website draws them as links on the stream's one
VOD card. Field: vtuberhq-site docs/SYNC.md.

## The Fact file (Sen 2026-12-12)

The website's My page has a **Fact file** (website feature `facts`): debut day, birthday (no year), fan name, main
hashtag, fan mark emoji, and who drew and rigged the model. It comes home as a `talent_update` with `facts` (the
whole dict); `EditApplier._facts` checks every field again (`sitelink.FACT_LIMITS`, the same as the website's
`sitedata.FACT_LIMITS`) and keeps it as JSON in `people.facts`; the push sends it back as talent `facts` ({} until
the first save). Same people as any `talent_update` (and the talent's email sign-in).

**How the hosts refer to someone (Sen 2026-12-15).** The Fact file also carries `pronoun`: `she`, `he`, `they`, a
mix of them in that order joined by `/` (`she/they`; Sen 2026-12-16, the website's tick boxes) or
empty (`sitelink.PRONOUNS`), picked by the talent on the website's My page and never shown publicly. Screen names
don't tell the AI hosts whether someone is a he or a she, so `kobold.pronoun_note` adds one sentence to every
KoboldCpp request: "How to refer to people: Lulu is she/her; ..." for the people named in that request's facts.
A mix reads "Lulu is she/her or they/them (either is fine)" (`kobold.pronoun_words`).
Nobody picked = no sentence, as before. An older website sends the Fact file without the key; it is taken as empty.

## Uploads, series and premieres (Sen 2026-12-10)

For the website's feature `videos` (vtuberhq-site docs/SYNC.md "Uploads and series"), each talent also
carries:

* `uploads`: their videos, Shorts, premieres that already played and Twitch highlights of the last 60
  days, newest first (the `uploads` table the reviews' "Also this week" already uses; no extra quota).
* `series`: a named set of videos shown as one card with its episodes in order. The bot makes
  **playthroughs** by itself (a game streamed with a VOD on 3 or more streams in the last year, oldest VOD
  = Part 1; Just Chatting never). Talents add their own on the website's **My series** page: a **YouTube
  playlist** of their own channel, or **videos linked by hand** (any https video links, in their order).
  Those arrive as the edits `series_add` / `series_update` / `series_remove`; hiding a playthrough is
  `series_hide`. Who may: the same people as any profile change (the talent, a manager, the owner, the
  talent's email sign-in).
* `premiere: true` on a planned, live or finished stream that is a YouTube premiere. The Discord week
  board tags those PREMIERE too.
* `clips` (Sen 2026-12-16, website feature `clips`, `flavrpromo/clips.py`): their most-watched Twitch clips of the
  last 7 days, up to 6, most viewed first: `{url, title, views, at, length, thumb, by}` (`by` = the clipper's
  Twitch name, `thumb` an automatic picture, kind `thumb`). The data half asks Twitch's documented Get Clips call
  once per Twitch account with the schedules (every 6 h, `watcher.refresh_schedules`) and keeps them in kv
  `site_clips`; nothing is posted in Discord. The website links each clip to Twitch; nothing plays there.

The watcher (data half) reads a series' playlist after its next YouTube check, then every 12 hours:
`playlists.list` (1 quota unit) to check the playlist belongs to one of the talent's own YouTube channels,
then `playlistItems.list` (1 unit per 50 videos, at most 200). A playlist of another channel is refused
with a note the talent sees on My series. Hand-linked YouTube videos get their titles once
(`videos.list`, 1 unit per 50). Code: `flavrpromo/series.py`; rows in the `series` table.
Every episode sent (up to 60 per series) asks for its picture; they are fetched a few a round (`AUTO_PER_ROUND`).

**Episode order** (Sen 2026-12-11): the website's Episodes editor sends `series_episodes` (`talent`, `series`
= a playthrough's `g-` id or one of their own `s-` ids, `order` `date` / `list` / `""`, `fixes` [{url, n,
title, skip}]). The bot checks each field (`series.clean_fix_list`), keeps them in kv `site_series_fixes`
(`<person id>:<series id>`) and sends them back on the series as `order` / `fixes`; the WEBSITE puts the
episodes in that order (episodes are still sent in their natural order). A removed series forgets them.

**Games of a stream** (Sen 2026-12-11): the website's My streams sends `stream_games` (`talent`, `at` = the
stream's start as the website showed it, `games` up to 4 names, `[]` = automatic again), kept in kv
`site_stream_games`. From the next push the planned, live and finished stream nearest to `at` (within 2 hours,
`MATCH_WINDOW`) carries `games`, `games_set` and `auto_games` (what the platform said); `game` = the first.
A finished stream with named games counts for THOSE games' playthroughs (`series.playthroughs`). The Discord
boards and go-live cards still show what the platform said.

**Collabs from the website** (Sen 2026-12-11, "include collab members not on the site"): My streams sends
`stream_collab` (`talent`, `at`, `on`, `with` up to 8: `{"talent": id}` or `{"name", "url"}`). The bot takes
the stream's old collab row out (`collabs.unlink`) and with `on` marks it like `/collab add` (`collabs.add`):
a followed talent whose stream overlaps it is linked, anyone else (or a talent with no stream then) is a tag.
Every live / planned / finished stream in the push carries `collab` and `collab_with` (`_collab_with`; a tag
with a followed person's name counts as that talent). The Discord boards show these collabs like the owner's.

**Stream channels from the website** (Sen 2026-12-12, "there's no way for talents to edit their stream
channels"): each pushed channel also carries `id` (accounts.id) and `typed` (the handle as typed; `handle`
stays the name pages show). My page's Stream channels editor sends `talent_channels` (`talent`, `channels` =
the WHOLE list, up to 9, at least one: `{"id": a pushed id or "", "platform", "handle"}`, and optionally
`main`: `""` = automatic or a platform they keep a channel on). `EditApplier._talent_channels` works like
`/friend edit` (a changed handle is looked up again) and `/friend drop` (a channel left out is no longer
followed, its upcoming streams go, past ones stay); a row without an id that matches one of their channels
keeps it. `Store.set_accounts` saves it all in one transaction, so a channel someone else has refuses the
whole edit. Who: the talent (Discord or their email sign-in), the owner, or a manager of their server, but a
manager only while ONE server follows them (the same rule as `bot.SHARED_FACTS`).

## Fan Discord card: invite look-ups (Sen 2026-12-16)

The website's feature `fancard` shows a talent's or group's own fan Discord as a card with the server's
name, picture and member counts. The website never contacts Discord, so the bot looks the invites up:

- The website's edits answer (`GET /api/sync/edits`) carries `"invites": [codes]`, every invite code a group
  or talent set on the site. `SiteLink._note_invites` keeps them in kv `site_invite_codes` (bad codes dropped).
- Each round `SiteLink._invite_lookups` asks Discord (`bot.fetch_invite(code, with_counts=True)`, the
  `_invite_lookup` helper in `__main__.py`) about at most `INVITE_LOOKUPS_PER_ROUND` codes that are due: never
  looked up or older than `INVITE_EVERY` (6 h); a failed try (network, rate limit) waits `INVITE_RETRY` (1 h).
  An invite Discord says is gone is saved as `ok: false`, and the website hides the card.
- The push's `invites` = `{code: {name, members, online, ok, checked, icon}}`; `icon` is an automatic picture
  of kind `guild` (the server picture, 128 px). Format = vtuberhq-site docs/SYNC.md.
- A website without `fancard` sends no list: nothing is asked and `invites` is pushed empty.

## Talent status and the collab web (Sen 2026-12-16, website features "status" and "collabweb")

The website's Status page sends the edit `talent_status` (vtuberhq-site docs/SYNC.md, docs/GROUP_TOOLS.md),
checked again by `EditApplier._talent_status`:

* `do` = `state` (`active` / `hiatus` / `graduated`, `talent_status.TALENT_STATES`): kept in kv
  `site_talent_status` (shared by every server). The watcher leaves hiatus and graduated people out of every
  platform check, schedule look-up and back-fill (`talent_status.paused_ids`), so they cost no API calls.
  The talent, a manager of one of their servers or the owner; only a manager or the owner undoes a graduation.
* `do` = `independent` with `leave`: in that group's server they are followed in its Friends list instead.
* `do` = `move` with `from`, `to` and `approved_by` {from, to}: both approvers are asked of Discord again
  (Manage Server in that group's server, or the owner) and `by` must be one of them. Another server: followed
  there first, then unfollowed in the old one.

The push also carries `partners_all` per talent: every confirmed collab ever, up to 40 people
(`MAX_PARTNERS_ALL`), for the website's collab web.

## Channel numbers (Sen 2026-12-16, website features "goals" and "numbers")

The website's goals can fill themselves in ("10,000 Twitch followers", "100 hours this month"), and its talent,
group and link pages can show a Channel numbers card. `flavrpromo/counts.py`:

- `counts.refresh` runs in the data half after each schedule round (`watcher.run_schedules`, every 6 h). It asks
  Twitch's documented Get Channel Followers (`platforms/twitch.py follower_total`, one call per Twitch account;
  the app token gets the total only) and YouTube's channels.list part=statistics (`platforms/youtube.py
  subscriber_counts`, 1 quota unit per 50 channels; YouTube rounds the number and hides it when the channel
  does). Kept in kv `site_counts`; a failed call keeps the old number. Kick is not asked (no follower count in
  its official API). People on a break / graduated are skipped.
- The push's talent `counts` = `{checked, twitch_followers, youtube_subs, minutes: {week, month, year, all},
  streams: {...}}`; minutes and streams come from the sessions table (`store.stream_totals`, a running stream
  up to its last sighting), periods in the bot's TZ, weeks from Sunday. Format = vtuberhq-site docs/SYNC.md
  "Channel numbers". Twitch subs, charity totals and subathon timers need the channel owner's own sign-in,
  so they are not fetched.
