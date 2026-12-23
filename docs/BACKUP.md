# Backups, and moving FlaVR Promo to another machine

Everything FlaVR Promo keeps is in one folder (`/data` inside the container: the database, the
hosts' uploaded pictures, your settings made in Discord and on the settings pages). Every night the
bot packs that folder into one dated file, opens the file again to check it, and removes old ones.
If a night fails you get a DM. The page **Bot → Backups** (`http://<this PC>:3871/settings/backup`)
shows the last result and has a **Pack up now** button.

## 1. Set a passphrase (once)

In Portainer: Stacks → flavr-promo → Environment variables, set `BACKUP_PASSPHRASE` to a long phrase
and save it in your password manager. Then **Update the stack**.

* With a passphrase the files are locked (`flavr-promo-<date>.fpb`) and also hold the stack's
  settings (Discord token, platform keys), so one file rebuilds everything.
* Without one they are plain archives (`.tar.gz`) and leave the settings out.
* Nobody, including the bot, can open a locked file without the passphrase.

## 2. Keep the files off this PC

By default the files go to a Docker volume on the same PC. That survives redeploys, but not a wipe
or a dead disk. Point `BACKUP_FOLDER` at a folder that lives on another machine.

**A shared folder on a Windows PC** (run these on the Linux PC, in its terminal):

1. On the Windows PC: make a folder (say `D:\flavr-backups`), right-click → Properties → Sharing →
   Share, and note the share name and the Windows user that may write to it.
2. On the Linux PC:
   ```bash
   sudo apt-get install -y cifs-utils
   sudo mkdir -p /mnt/flavr-backups
   sudo nano /etc/flavr-backups.cred      # two lines: username=YOUR_WINDOWS_USER  and  password=...
   sudo chmod 600 /etc/flavr-backups.cred
   ```
3. Add one line to `/etc/fstab` (replace `WINDOWS-PC` and the share name):
   ```
   //WINDOWS-PC/flavr-backups /mnt/flavr-backups cifs credentials=/etc/flavr-backups.cred,uid=1000,gid=1000,nofail,x-systemd.automount 0 0
   ```
   `uid=1000` is the user the bot runs as inside its container. `nofail` keeps the Linux PC booting
   when the Windows PC is off.
4. `sudo mount -a`, then `touch /mnt/flavr-backups/test && rm /mnt/flavr-backups/test` to see it works.
5. In Portainer set `BACKUP_FOLDER=/mnt/flavr-backups` and **Update the stack**.
6. Open the Backups page and press **Pack up now**. The file shows up on the Windows PC.

If the Windows PC is off at backup time, that night fails and you get a DM; the next start of the
bot makes up for it. A USB drive mounted on the Linux PC works the same way (`BACKUP_FOLDER` = its
mount point).

## 3. Checking a file by hand

```bash
docker exec -it flavr-promo python -m flavrpromo.backup list
docker exec -it flavr-promo python -m flavrpromo.backup verify /backup/flavr-promo-<date>.fpb
docker exec -it flavr-promo python -m flavrpromo.backup pack
```

## 4. Download, upload and restore on the Backups page

Bot → Backups (`http://<this PC>:3871/settings/backup`) does the everyday jobs without a terminal:

- **Download** next to a file saves it to the computer you are browsing from. A locked file stays
  locked, so it is safe to keep on a USB stick or in cloud storage.
- **Upload a backup** puts a file from your computer into the backup folder. It is opened and checked
  first; a file that is damaged, or locked with a passphrase other than the stack's
  `BACKUP_PASSPHRASE`, is not kept.
- **Restore** swaps what the bot has now for that file. Tick "replace what the bot has now", press
  **Restore**, and wait about half a minute: the bot checks the file, restarts itself, unpacks while
  nothing is open, and the page comes back saying how it went. What the bot had before is moved to
  `replaced-<date>/` in the data volume, never deleted (delete those folders yourself once you are
  sure). A file that fails its check changes nothing.

With the two containers, the Discord one (which has the page and the backup folder) does the
unpacking; the Data one notices, restarts too and waits until the unpack is done before it opens the
database again.

The restart relies on the stack's `restart: unless-stopped`. If the page says the bot hasn't come
back, start the container in Portainer; the restore runs when it starts.

These pages have no password unless you set `SETTINGS_PASSWORD` (then the browser asks for it on every
settings page); without it anyone on your home network could restore an old backup. Other websites
can't use them either way (flavrpromo/guard.py). Never forward port 3871.

## 5. Moving day (new hardware, or after a wipe)

Only one machine may run the bot at a time: a Discord bot token can only be connected once.

**On the old machine** (skip if it is already gone; then use the newest nightly file):

1. Backups page → **Pack up now**. Note the file name.
2. Stop the stack in Portainer (Stacks → flavr-promo → Stop).
3. Note two stack settings that are not inside the backup, because they are about folders on the
   machine: `BACKUP_FOLDER` and `IMPORT_DIR`.

**On the new machine, with the Backups page (the easy way):**

1. Install Docker and Portainer, and mount the backup folder as in part 2.
2. Portainer → Stacks → Add stack → Repository, as in [PORTAINER.md](PORTAINER.md). Fill in only
   `DISCORD_TOKEN`, `OWNER_ID` and `BACKUP_PASSPHRASE` (the same passphrase as before) and deploy.
   The bot starts with nothing in it.
3. Open `http://<new PC>:3871/settings/backup`. If the file isn't in the list yet, **Upload** it.
   Tick the box and press **Restore**; the page comes back with how many people, channels and
   streams returned.
4. Show the rest of the settings that were inside the backup, and paste them into the stack's
   Environment variables (Advanced mode). Add `BACKUP_FOLDER` (and `IMPORT_DIR` if you used it):
   ```bash
   docker run --rm -v flavr-promo_flavr-promo-data:/data flavr-promo:latest cat /data/restored-settings.env
   ```
   Then delete that file, since it holds your tokens:
   ```bash
   docker run --rm -v flavr-promo_flavr-promo-data:/data flavr-promo:latest rm /data/restored-settings.env
   ```
5. **Update the stack.** Check: the bot is online in Discord, `/live` answers, and the Backups page
   shows a fresh backup after you press **Pack up now**.
6. Only now wipe the old machine.

**Without the page** (the bot won't start, or you prefer the terminal): deploy the stack with
`DISCORD_TOKEN` empty so only the image and the empty data volume are made, stop it, then unpack (it
asks for the passphrase) and carry on from step 4 above:

```bash
docker run --rm -it -v flavr-promo_flavr-promo-data:/data -v /mnt/flavr-backups:/backup \
  flavr-promo:latest python -m flavrpromo.backup unpack --force /backup/flavr-promo-<date>.fpb
```

`--force` is needed because the first deploy already made a new, empty database; it is moved aside
into `replaced-<date>/`, not deleted.

`unpack` refuses a data folder that already has a database. `--force` moves what is there into
`replaced-<date>/` first (nothing is deleted).

## The one-time copy before the master list

The first start of the version that added the master list (one streamer list, followed per Discord
server) copies the whole database to `/data/backups/before-master-list-<date>.db` before changing
anything, and says so in the log. Going back to an older version keeps working with the changed
database (the old columns are still filled in). If you ever need that copy: stop the stack, and put
it in place of `/data/flavr_promo.db`.
