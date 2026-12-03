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

## 4. Moving day (new hardware, or after a wipe)

Only one machine may run the bot at a time: a Discord bot token can only be connected once.

**On the old machine** (skip if it is already gone; then use the newest nightly file):

1. Backups page → **Pack up now**. Note the file name.
2. Stop the stack in Portainer (Stacks → flavr-promo → Stop).
3. Note two stack settings that are not inside the backup, because they are about folders on the
   machine: `BACKUP_FOLDER` and `IMPORT_DIR`.

**On the new machine:**

1. Install Docker and Portainer, and mount the backup folder as in part 2.
2. Portainer → Stacks → Add stack → Repository, as in [PORTAINER.md](PORTAINER.md), but leave
   `DISCORD_TOKEN` **empty** for now and deploy. This builds the image and makes the data volume.
   The bot can't log in without a token (its log says so), so stop the stack once the build is done.
3. In the terminal, unpack (it asks for the passphrase):
   ```bash
   docker run --rm -it -v flavr-promo_flavr-promo-data:/data -v /mnt/flavr-backups:/backup \
     flavr-promo:latest python -m flavrpromo.backup unpack --force /backup/flavr-promo-<date>.fpb
   ```
   It checks the file first and says how many people, channels and streams came back. `--force` is
   needed because step 2 already made a new, empty database; it is moved aside into
   `replaced-<date>/`, not deleted.
4. Show the settings that were inside, and paste them into the stack's Environment variables
   (Advanced mode). Add `BACKUP_FOLDER` (and `IMPORT_DIR` if you used it):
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

`unpack` refuses a data folder that already has a database. `--force` moves what is there into
`replaced-<date>/` first (nothing is deleted).

## The one-time copy before the master list

The first start of the version that added the master list (one streamer list, followed per Discord
server) copies the whole database to `/data/backups/before-master-list-<date>.db` before changing
anything, and says so in the log. Going back to an older version keeps working with the changed
database (the old columns are still filled in). If you ever need that copy: stop the stack, and put
it in place of `/data/flavr_promo.db`.
