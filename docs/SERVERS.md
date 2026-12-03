# One bot, several Discord servers

The bot has a HOME server (`GUILD_ID`, yours) and can serve other servers next to it. Every streamer
is on one master list and is checked once, however many servers follow them. Each server has its own
follows, groups, channels, calendar boards and settings.

Without `GUILD_ID` nothing here applies: the bot keeps one list for wherever it is, as before.

## Adding a server (only you can)

1. In the Discord developer portal, keep **Public Bot off**, so nobody else can invite the bot. To
   switch it off, first set **Installation → Install Link** to **None** and save, then **Bot → Public
   Bot** off; Discord refuses the second step before the first. Your own invite link (**OAuth2 → URL
   Generator**) keeps working for you.
2. In your own server: `/server allow server:<that server's id>` (right-click the server icon → Copy
   Server ID, with Developer Mode on).
3. Add the bot to that server with your invite link. It sets itself up and DMs you.

A server that isn't on the allow list is left at once, and you get a DM saying who tried.
`/server list` shows home, the servers being served and any the bot sits in without being allowed.
`/server remove server:<id>` makes the bot leave and forget that server's follows and settings;
streamers only that server followed are no longer checked.

## What a server's managers can do there

People with **Manage Server** in that server use the same commands as you do at home, for their own
server only:

- `/setup live-channel`, `/setup calendar-channel`, `/setup day-posts`, `/setup review-times`
- `/friend add`, `/friend import`, `/friend remove`, `/friend hide`, `/friend group`, `/friend list`
- `/group add | edit | remove | list` (they start with one group named after their server, and Friends)
- `/calendar view | post | focus | refresh`, `/live`, `/schedule`

`/friend add` with a channel someone already follows finds that streamer on the master list and
follows them there too, so nobody is checked twice.

## What stays yours

- **A streamer's shared details** (their channels, main platform, X handle, games, sign-off lines,
  weekly times): once two servers follow someone, only you can change them. A server that is the only
  one following someone can still edit them.
- **Home-only for now:** DMs to the owner (`/pings`, calendar share text), `/status`, the hosts
  (`/host`), collabs (`/collab`), talent channels (`/talent`, `/me`), the community calendar, the
  settings pages on port 3871, and the YouTube deep check.
- Times (review days, the Sunday preview) follow the bot's `TZ` in every server.

## How it works inside

`flavrpromo/store.py` explains "which server a call means": code runs "as" a server
(`store.as_server(id)`), and then people, streams, settings and post ids are that server's. The bot
sets it per slash command (`PromoBot.gate`), per go-live card (`PromoBot._each_server`) and per
calendar loop (`PromoBot.adopt`). The watcher never does: it works on the master list.

## If your own server says "This server isn't set up for this bot yet"

The bot remembers its home server in the database from the first start that had a `GUILD_ID`. If that
first start had the wrong id (for example the test stack's), the right server was treated as a stranger.
The bot now puts this right by itself at start-up: when `GUILD_ID` differs from the remembered home, home
becomes `GUILD_ID` and the streamer list and settings move with it (the log says so). The one case it
refuses is a `GUILD_ID` that names a server already set up as one of the bot's OTHER servers, because
swapping would throw that server's own list away; the log then says what to do.

## Moving home to a new Discord server (`/server move`)

For when the group gets a NEW Discord server and the bot should treat that one as home.

1. In the current home server: `/server move server:<the new server's id>`. Nothing changes yet; the bot
   only notes where home is going. `/server move server:<the current home's id>` cancels.
2. Add the bot to the new server (if it isn't there already). It stays and waits.
3. In Portainer, set `GUILD_ID` to the new id on the stack and redeploy it.
4. In the new server: `/setup live-channel`, `/setup calendar-channel`, and `/talent channel` for anyone
   who had their own channel.

What comes along: the streamer list, groups, hosts, share style, DM choices, quiet hours, schedules and
history. What is forgotten: the old server's channels, the weekly boards and day posts the bot was
editing there, talent channels, and the community calendar's roles (they are that server's own). Posts
already in the old server stay as they are; the bot stops touching them and takes its slash commands
away there. It does not leave the old server by itself: remove it there when you are ready.

If the old server is already gone (deleted, or the bot was removed from it), step 1 can't be typed in
Discord. Run it from the bot's own page instead: `http://<the bot's PC>:3871/settings/commands`, find
"server move", fill in the new server's id and press Run. The rest of the steps are the same.

Take a backup first (Backups page). Changing `GUILD_ID` WITHOUT `/server move` also makes the new id
home, but keeps the old channels: that path is for putting a wrong `GUILD_ID` right, not for a move.

If you changed `GUILD_ID` first and the move already happened that way, run `/server move` with the
new home's OWN id (in Discord or on the commands page). It then tidies up: every saved channel, talent
channel and community calendar role that is not in the home server is forgotten, and it tells you how
many. What does belong to the home server is left alone, so it is safe to run whenever something from
another server seems to be in the way.
