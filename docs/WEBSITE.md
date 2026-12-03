# VTuberHQ website (vtuberhq.com)

The public website runs on the Akamai Nanode (`vtuberhq-front`), not on the home Linux PC. It is its
own Portainer stack built from this repo (`site/docker-compose.yml`), with the code in `vtuberhq/`.

**Round 1 (owner 2026-12-03): a landing page only.** It shows the name, one line about the site,
"Coming soon", what the site will hold, and (optional) a "Join our Discord" button, plus a privacy
page. No sign-in, no cookies, no scripts, and no data from the bot yet. Group subdomains
(flavr.vtuberhq.com) show the same landing page for now. Sign-in, talent pages and live data come
later, and get tried on the test website first.

## How visitors reach it

```
visitor -> Cloudflare -> (tunnel, dialled OUT from the Nanode) -> cloudflared container -> site container
```

The stack's `cloudflared` container keeps a connection open to Cloudflare and brings visitors in.
So the Nanode opens **no** web ports, needs no certificate, and its address stays hidden. Cloudflare
also caches the pages for a minute, so a crowd barely touches the Nanode.

## One-time setup

You need: vtuberhq.com's DNS on Cloudflare (a free Cloudflare account). If it isn't yet:
Cloudflare dashboard → **Add a domain** → `vtuberhq.com` → Free plan, then at the registrar where you
bought it, change the nameservers to the two Cloudflare shows. It says "Active" within an hour or so.

### 1. Make the tunnel (Cloudflare dashboard, in your browser)

1. Cloudflare dashboard → **Zero Trust** → **Networks** → **Tunnels** → **Create a tunnel**.
2. Type **Cloudflared**, name `vtuberhq-site`, **Save tunnel**.
3. On the install page pick **Docker**. The command it shows ends in `--token eyJ...`: copy only the
   long token after `--token`. That is `TUNNEL_TOKEN` below. Keep it in your password manager; anyone
   with it can serve pages as your site. Click **Next** (ignore the install command itself).
4. **Public hostnames**, add three, each with Service type **HTTP** and URL `vtuberhq-site:8080`:
   * Subdomain empty, domain `vtuberhq.com`
   * Subdomain `www`, domain `vtuberhq.com`
   * Subdomain `*`, domain `vtuberhq.com` (every group subdomain). If the page refuses `*`, add
     `flavr` instead, and one per group later.
5. **Save**. Cloudflare makes the DNS records for you. Any older A record for those names has to be
   deleted first (DNS → Records) or the save complains.

### 2. Make the stack (home Portainer, Nanode environment)

1. Portainer → environment **vtuberhq-front** → **Stacks** → **Add stack**.
2. Name `vtuberhq-site`. Build method **Repository**.
3. Repository URL `https://github.com/sensokasucks/flavr-promo`, reference `refs/heads/main`,
   compose path `site/docker-compose.yml` (a private repo needs the same GitHub token as the bot's stack).
4. **Environment variables** → *Advanced mode* → paste [site/.env.example](../site/.env.example),
   then fill in `TUNNEL_TOKEN` (step 1.3) and, if you want the button, `SITE_DISCORD_URL` (a Discord
   invite set to never expire). The rest can stay as it is.
5. Optional: **GitOps updates** on, so a merge into main redeploys the site by itself.
6. **Deploy the stack.** Two containers start: `vtuberhq-site` (log line
   `VTuberHQ starting on port 8080; host names: vtuberhq.com, ...`) and `vtuberhq-site-tunnel`
   (log lines `Registered tunnel connection`). In Cloudflare the tunnel turns **Healthy**.
7. Open https://vtuberhq.com on your phone.

### 3. Close the web ports on the Nanode (Akamai Cloud Manager)

The tunnel needs no inbound ports, so in **Firewalls → vtuberhq-fw → Rules** you can delete the
inbound HTTP (80) and HTTPS (443) rules. Keep SSH until it moves to Tailscale only.

## Changing it later

* Words, Discord button, contact address: the stack's environment variables → **Update the stack**.
* A new version: merge into main → Portainer **Pull and redeploy** (or wait for GitOps).
* Trying a branch first: the test website (below) with that branch as its reference.

## Test website (test.vtuberhq.com)

A second stack from the same compose file on the same Nanode, so changes can be checked before the
live site gets them. The "Build the test FlaVR Promo website" thread writes the full steps
(Cloudflare Access sign-in on test.vtuberhq.com). What differs from the live stack:

| Setting | Live | Test |
|---|---|---|
| Stack name / `SITE_STACK_NAME` | `vtuberhq-site` | `vtuberhq-site-test` |
| `SITE_PORT` | 8080 | 8081 |
| `SITE_HOSTS` | `vtuberhq.com,www.vtuberhq.com,*.vtuberhq.com` | `test.vtuberhq.com` |
| `SITE_BASE_URL` | `https://vtuberhq.com` | `https://test.vtuberhq.com` |
| `SITE_TEST_MODE` | empty | `1` (orange TEST bar, noindex, robots.txt blocks all, `?group=flavr`) |
| `TUNNEL_TOKEN` | the `vtuberhq-site` tunnel | its own tunnel, hostname `test.vtuberhq.com` → `http://vtuberhq-site-test:8081` |

The `*.vtuberhq.com` hostname on the live tunnel does not catch `test.vtuberhq.com` once the test
tunnel has its own exact record (an exact name wins over the wildcard). Each copy uses about 40 MB
of memory plus about 20 MB for its tunnel.
