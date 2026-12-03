# A test stack next to the live bot

A second copy of the whole stack on the same PC, for trying a branch before the live bot gets it.
It has its own Discord bot, its own data and its own port. It can read a copy of the live bot's data
and can never write to it.

Worth having once other Discord servers depend on the live bot: a bad branch then only ever hits the
test server.

## What keeps it harmless (TEST_MODE)

- It posts only in its own server (`GUILD_ID`). The copied data names the live server's channels;
  every one of them is swapped for `TEST_CHANNEL`.
- It DMs only you (`OWNER_ID`), never a talent or another server's owner.
- It serves no other server: `/server allow` does nothing here.
- It leaves Twitch, YouTube and Kick alone (no second bite of the YouTube quota) unless `TEST_CHECKS=1`.
- The copy it fetches from the live bot is a plain pack-up, which never holds tokens or keys.

## Set it up (once)

**In the Discord developer portal:** make a second application, for example "FlaVR Promo Test", with
its own bot token. Switch "Public Bot" off: first set **Installation → Install Link** to **None** and
save (Discord refuses a private bot that still has its public install link), then **Bot → Public Bot**
off. Add it to your test server only, with the link from **OAuth2 → URL Generator** (`bot` and
`applications.commands`, the same permissions as the live bot); that link works for you alone.

**On the live stack** (Portainer → Stacks → flavr-promo → Environment variables): add `LINK_KEY` with
one long random word, then update the stack.

**In Portainer, add a second stack** named `flavr-promo-test`, from the same repository, with the
branch you want to test as its reference. Its environment variables:

| Setting | Value |
|---|---|
| `STACK_NAME` | `flavr-promo-test` |
| `LISTEN_PORT` | `3872` |
| `DISCORD_TOKEN` | the TEST application's token |
| `OWNER_ID` | your Discord user id (the same as live) |
| `GUILD_ID` | your test server's id |
| `TEST_MODE` | `1` |
| `TEST_CHANNEL` | a channel in the test server |
| `LIVE_URL` | `http://127.0.0.1:3871` |
| `LINK_KEY` | the same word as on the live stack |
| `TZ` | the same as live |

Leave `BACKUP_PASSPHRASE` and the platform keys empty unless a test needs them. Never give the test
stack the live bot's `DISCORD_TOKEN`: two bots on one token both answer everything.

## Use it

1. **Get real data:** open `http://<this PC>:3872/settings/backup` → **Copy from the live bot**. The test
   bot restarts with the live bot's streamers, schedules and past streams, now filed under the test
   server.
2. **Replay a stream:** `/test replay name:<someone>` posts their last stream's go-live card in the test
   channel, edits it, then turns it into the "was live" card. Good for a bug that only shows for one
   person or one odd stream.
3. **Calendars and reviews:** `/setup calendar-channel` in the test server, then `/calendar post`.
4. **Try a branch:** change the test stack's repository reference and redeploy. The live stack stays on
   `main` the whole time.

Switch the test stack off in Portainer when you aren't testing; nothing depends on it.

## What it does not do yet

It does not follow the live bot's "who is live right now" minute by minute. Fresh data comes from
**Copy from the live bot**, and go-live cards from `/test replay` (or from its own checks with
`TEST_CHECKS=1`).

## If the log says "Slash commands were NOT set up"

Discord refused to give the server in `GUILD_ID` the slash commands ("Missing Access"). The bot keeps
running (pages, calendar boards and go-live cards still work), but the commands are missing until this
is fixed. The usual cause with two stacks is a crossed pair: one stack has the other's `DISCORD_TOKEN`
or `GUILD_ID`. The next log line names the bot that token belongs to and the servers it is really in,
so compare that with `GUILD_ID`. Each stack needs its OWN token and the id of a server that bot was
invited to (with the `bot` and `applications.commands` boxes ticked). Fix the variables in Portainer,
then redeploy that stack.
