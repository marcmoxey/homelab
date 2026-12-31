# Authentik (single sign-on)

One login (with MFA) for the homelab apps, for me and for friends.

| | |
|---|---|
| Stack | NAS, `nas/authentik/compose.yml` + `.env` (git-ignored; `.env.example` in Git) |
| Containers | `authentik-server` (web + API + embedded outpost), `authentik-worker` (background jobs), `authentik-db` (PostgreSQL) |
| Data | NVMe: `/opt/appdata/authentik/{postgres,data,certs}` |
| Public URL | `https://auth.<your-domain>`: Caddy + CrowdSec → `authentik-server:9000` |
| Admin UI | `https://auth.<your-domain>/if/admin/` from the LAN or Tailscale; direct `http://100.105.219.6:9000` over Tailscale only (no LAN port since 2026-12-27). From the internet, Caddy answers **403** on `/if/admin/` |
| Ports | `9000` on `192.168.0.231` + `100.105.219.6`; metrics `9300` on Tailscale only. **No Docker socket** |
| Backups | `nas/authentik/backup.sh` nightly 03:30 → `/tank/backups/authentik/` (14 kept) → restic → B2 |
| Monitoring | `ServiceDown{service="authentik"}` (LAN probe), `ServiceDown{service="authentik-public"}` (internet path), job `authentik` for metrics |
| Runbooks | [authentik-down.md](runbooks/authentik-down.md), [authentik-public-down.md](runbooks/authentik-public-down.md), [authentik-ldap-down.md](runbooks/authentik-ldap-down.md) |

## Security model

- **Login page public, everything else private.** Only `auth.<your-domain>` is new on the internet; no app becomes public because of Authentik.
- **MFA for every admin** (TOTP app or passkey): the validation stage checks any enrolled device. Friends without a device skip it on the `auth.` web login (*Not configured action: Skip*, since 2026-12-26); their media logins go through LDAP, which never asks for MFA. The admin UI block in Caddy is a second layer, not the main guard: the admin *API* works for any admin session, so the account itself must be strong.
- **No self-sign-up.** There is no enrollment flow. Friends get an account only when I create one (or send an invitation, later).
- **No Docker socket.** The official compose file gives the worker the socket to manage outposts. We use the embedded outpost instead, so a bug in Authentik can't control the host's containers.
- **Secrets** (`AUTHENTIK_SECRET_KEY`, `PG_PASS`) live only in `nas/authentik/.env` (mode 600), Vaultwarden and the off-NAS copy. Never in Git or chat.

## First-time setup (do the steps in this order)

> ⚠️ The first-time setup page lets **whoever opens it first** create the admin account.
> Finish steps 1–6 over the LAN **before** Caddy starts serving `auth.<your-domain>` (step 7).

### 1. Folders and secrets (NAS)
```bash
cd /opt/stacks && git pull
sudo mkdir -p /opt/appdata/authentik/{postgres,data/custom-templates,certs} /tank/backups/authentik
sudo chown -R 1000:1000 /opt/appdata/authentik/data /opt/appdata/authentik/certs
sudo chown mmoxey:mmoxey /tank/backups/authentik && chmod 700 /tank/backups/authentik

cd /opt/stacks/nas/authentik
cp .env.example .env && chmod 600 .env
echo "PG_PASS=$(openssl rand -base64 36 | tr -d '\n')" >> .env
echo "AUTHENTIK_SECRET_KEY=$(openssl rand -base64 60 | tr -d '\n')" >> .env
nano .env        # set DOMAIN, delete the two empty PG_PASS= / AUTHENTIK_SECRET_KEY= lines
```
Copy both secrets into Vaultwarden **and** the off-NAS copy now.

### 2. Pin PostgreSQL to the exact patch
```bash
docker pull postgres:17-alpine
docker run --rm postgres:17-alpine postgres --version     # e.g. "postgres (PostgreSQL) 17.x"
nano .env        # AUTHENTIK_PG_TAG=17.x-alpine  (the exact number you just saw)
```

### 3. Check the media network name and the config
```bash
docker network ls | grep media        # must show media_default
docker compose config >/dev/null && echo OK   # any "variable is not set" = stop and fix .env
```

### 4. Start it
```bash
docker compose pull && docker compose up -d
docker compose ps                     # all three "healthy"/"running"
docker compose logs -f server         # wait for "Starting authentik server", Ctrl-C
curl -fsS http://100.105.219.6:9000/-/health/ready/ && echo READY
```

### 5. Create the admin account (LAN only)
Open **`http://100.105.219.6:9000/`** (Tailscale) in a private window. Since 2026.5 the root URL forwards to `/setup`, which starts the setup flow. **Don't** open `/if/flow/initial-setup/` directly (it answers *Request has been denied*) and **don't** use `ak changepassword` first (setup then never completes and `/` loops into a 500 error; the fix is wiping `/opt/appdata/authentik/postgres` and starting over).

Set the email and a long password (from Vaultwarden). Leave **Base URL** at `http://100.105.219.6:9000` for now: the public name doesn't work yet, and setting it here can lock you out. It gets switched in step 7. This creates the user `akadmin`.

### 6. Harden before going public
1. **Your MFA:** top right → *Settings* → *MFA Devices* → enroll **TOTP** (authenticator app) and, if you like, a **passkey**. Also create **static recovery tokens** and store them off-NAS.
2. **MFA stage:** Admin → *Flows and Stages* → *Stages* → `default-authentication-mfa-validation` → edit:
   - *Device classes*: TOTP, WebAuthn, Static
   - *Not configured action*: **Skip** (users with a device must use it; friends without one aren't forced).
     Until 2026-12-26 this was *Force the user to configure an authenticator*; that made every friend
     enroll an authenticator app for a site they only use for password resets.
   - *Configuration stages*: the TOTP setup stage (and WebAuthn setup stage)
   - Catch: a **new admin account** must enroll MFA itself, then log out and back in to prove it asks.
3. **Check no sign-up exists:** Admin → *System* → *Brands* → default brand → *Enrollment flow* empty. *Flows* list has no enrollment flow bound to anything.
4. Log out and back in once: it must ask for the MFA code.

### 7. Go public
```bash
# DDNS creates the auth A record (nas/ddns/compose.yml lists it)
cd /opt/stacks/nas/ddns && docker compose up -d
# Pi-hole on the Pi ONLY (nebula-sync copies it to the Beelink hourly; `docker restart nebula-sync` on the Beelink to sync now):
#   Settings → Local DNS Records → auth.<your-domain> → 192.168.0.231
# Caddy: RESTART, not reload. The Caddyfile is a single-file bind mount; git pull/apply writes a new
# file, so the container keeps seeing the old one until it restarts (reload silently loads the old file).
cd /opt/stacks/nas/media
docker compose restart caddy
docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile
docker compose exec caddy wget -qO- http://127.0.0.1:2019/config/ | grep -o 'auth\.[a-z0-9.-]*' | sort -u   # must print the auth name
```
Switch the Base URL: Admin (Tailscale, `http://100.105.219.6:9000/if/admin/`) → *System* → *Settings* → **Base URL** = `https://auth.<your-domain>` → Save. Until then the public name shows Authentik's *Not Found* page. (`AUTHENTIK_WEB__BASE_URL` in `.env` only fills the setting when it's empty; the UI value wins.)

Test from the **phone on cellular**:
- `https://auth.<your-domain>` → Authentik login page, valid certificate
- `https://auth.<your-domain>/if/admin/` → **403 Forbidden**
- From the LAN, `https://auth.<your-domain>/if/admin/` → admin UI loads
- At home and on Tailscale, use `https://auth.<your-domain>/if/admin/` (Pi-hole answers the NAS's LAN IP, so Caddy sees a private address); `http://100.105.219.6:9000/if/admin/` is the Tailscale fallback

### 8. Monitoring + backups
```bash
# Beelink: add the public probe, then restart Prometheus (lifecycle API is off)
cd /opt/stacks && git pull
nano monitoring/prometheus/targets/public.yml   # add the auth line from public.yml.example
cd monitoring && docker compose restart prometheus
# NAS: run the backup once by hand, then let Ansible add the cron
/opt/stacks/nas/authentik/backup.sh && ls -la /tank/backups/authentik/
```
Then the usual Ansible run on the NAS (`hostname` first!) to install the `authentik-backup` cron.

## Adding a friend

Use an invitation (Phase 5 → F, and `docs/media.md` → *Adding a friend*): the `friend-enrollment`
flow puts them in `jellyfin-users`. By hand instead: *Directory → Users → Create* (username, name,
**email**), add to `jellyfin-users`, then **Email recovery link**.

## Who can open what (application bindings)

An application with **no binding is open to every logged-in user**, and is shown on everyone's
dashboard. Every application gets at least one binding (*Applications → app → Policy / Group / User
Bindings*). Check after any change: *Users → ldaptest → Impersonate → `/if/user/`* shows only the
friend tiles.

| Application | Bound to | What it guards |
|---|---|---|
| Moonfin (Public Facing), Seer (Public Facing) | `jellyfin-users` | Friends' dashboard tiles |
| Homelab apps (Proxy provider) | `homelab-admins` | Forward auth for every *arr app, SABnzbd, qBittorrent, Homepage… |
| Grafana | `homelab-admins` | OIDC login |
| Immich | `immich-users` | OIDC login |
| LDAP | `jellyfin-users` + user `ldapservice` | Who can bind through the outpost (Jellyfin, Moonfin, TV apps, Seerr) |
| Bookstack, Jellystat, Moonfin, Seerr (Request), Navidrome, Vaultwarden, Jellyfin (Public Facing) | `homelab-admins` | Admin tiles (the apps have their own logins or are LAN/Tailscale only) |

## App integrations (phases)

| Phase | App | Method | Status |
|---|---|---|---|
| 2 | Grafana (Beelink) | OIDC (native), group `homelab-admins` only | ✅ done |
| 3 | Immich | OIDC (native), group `homelab-admins` only, still Tailscale/LAN-only | ✅ done |
| 4 | Sonarr, Radarr, Prowlarr, SABnzbd, qBittorrent, Bazarr, Houndarr, Clonarr, Jellystat, Homepage | Forward auth via Caddy (embedded outpost, domain level), internal-only names, wildcard cert | ✅ done (Dec 26) |
| 5 | Jellyfin (+ Moonfin, TV apps), Seerr | **Option B:** Authentik LDAP outpost (own container, no socket) + Jellyfin LDAP plugin. One password everywhere; Seerr logs in through Jellyfin. Existing friends matched by username; Wizarr retired Dec 26 | ✅ live, friends moving over one at a time |

## Phase 2: Grafana

Grafana gets a **"Sign in with Authentik"** button. Only members of the Authentik group `homelab-admins` get in (as Admin); friends are refused twice: by Authentik (app bound to the group) and by Grafana (`ROLE_ATTRIBUTE_STRICT`). The local `admin` login stays as break-glass.

### In Authentik (`https://auth.<your-domain>/if/admin/`)
1. *Directory* → *Groups* → **Create** `homelab-admins` → *Users* tab → add yourself.
2. *Applications* → *Applications* → **Create with provider**:
   - Application: name `Grafana`, slug **`grafana`** (the sign-out URL uses it)
   - Provider: **OAuth2/OpenID Connect**, authorization flow `default-provider-authorization-implicit-consent`
   - Client type **Confidential**. Copy the **Client ID** and **Client Secret** now
   - Redirect URI (Strict): **`https://grafana.<your-domain>/login/generic_oauth`**
   - Scopes: `openid`, `email`, `profile` (profile carries the `groups` claim)
   - Signing key: `authentik Self-signed Certificate`
3. Open the new Grafana application → *Policy / Group / User Bindings* → **Bind existing group** → `homelab-admins`.
4. *Application* settings → Launch URL `https://grafana.<your-domain>` (so it shows on your Authentik dashboard).

### On the Beelink
```bash
cd /opt/stacks && git pull && cd monitoring
nano .env      # add the four GRAFANA_* lines from .env.example; ENABLED=true; paste ID + secret
docker compose config >/dev/null && echo OK
docker compose up -d grafana          # `up`, not `restart`: restart doesn't re-read .env
docker exec grafana wget -qO- "https://auth.$(grep ^DOMAIN= .env | cut -d= -f2)/-/health/live/" && echo "grafana -> authentik OK"
```

### Test
1. Private window → `https://grafana.<your-domain>` → **Sign in with Authentik** → password + MFA → lands in Grafana as **Admin** (*Profile* shows the role).
2. Log in as a test user **not** in `homelab-admins` → Authentik says *Permission denied*.
3. Break-glass still works: the normal username/password form with `admin`.

| Problem | Fix |
|---|---|
| `redirect_uri` mismatch | The URL you open Grafana with must match `GRAFANA_ROOT_URL` and the Strict redirect URI exactly |
| `Login failed: role is empty` / user not authorized | User isn't in `homelab-admins`, or the `profile` scope is missing on the provider |
| Grafana log: `dial tcp ... timeout` to the token URL | Beelink can't reach `192.168.0.231:443`: check the `wget` test above and Caddy |

## Phase 4: forward auth for the internal apps

Every internal web UI gets an Authentik login (password + MFA, group `homelab-admins`) in front of it,
at a new name, from home and over Tailscale. **The old addresses keep working** and the apps no longer publish ports.

| App | New address | Old address (still works) | Skips the login (needs the app's API key) |
|---|---|---|---|
| Sonarr | `https://sonarr.<your-domain>` | `http://nas:8989` | `/api/*`, `/ping`, `/feed/*` |
| Radarr | `https://radarr.<your-domain>` | `http://nas:7878` | `/api/*`, `/ping`, `/feed/*` |
| Prowlarr | `https://prowlarr.<your-domain>` | `http://nas:9696` | `/api/*`, `/ping`, `/<id>/api`, `/<id>/download` |
| SABnzbd | `https://sabnzbd.<your-domain>` | `http://nas:8085` | `/api`, `/sabnzbd/api` |
| qBittorrent | `https://qbit.<your-domain>` | `http://nas:8090` | `/api/v2/*` (qBittorrent's own login still applies) |
| Bazarr | `https://bazarr.<your-domain>` | `http://nas:6767` | `/api/*` |
| Houndarr | `https://houndarr.<your-domain>` | `http://nas:8877` | `/api/health` |
| Clonarr | `https://clonarr.<your-domain>` | `http://nas:6060` | — |
| Jellystat | `https://jellystat.<your-domain>` | `http://nas:3001` | — |
| Homepage | `https://home.<your-domain>` | `http://nas:3000` | — |

How it works:
- **Names exist only in Pi-hole**, never in public DNS. Caddy gets one **wildcard certificate** (`*.<your-domain>`) through Cloudflare DNS-01, so the names don't appear in certificate transparency logs either.
- Caddy answers **403** to anything not from LAN, Docker or Tailscale, even with a forged Host header.
- **Old ports are Caddy now:** API paths pass straight to the app, everything else redirects to the new name. Apps keep talking to each other by container name (`sonarr:8989`, `gluetun:8090`), which never went through these ports.
- The apps' own logins stay on. Optional later: Sonarr/Radarr/Prowlarr *Authentication* → *External* to skip the second login (safe now, because every UI path goes through Authentik).

### Rollout (in this order)

**1. Cloudflare token** (DNS-01): Cloudflare → *My Profile → API Tokens → Create Token → Custom*:
Permissions **Zone · Zone · Read** and **Zone · DNS · Edit**, Zone Resources **Include · Specific zone · <your-domain>**. A separate token from DDNS, so each can be revoked alone.
```bash
cd /opt/stacks/nas/media && nano .env      # CADDY_CLOUDFLARE_TOKEN=<token>   (Vaultwarden too)
```

**2. Pi-hole (on the Pi only)**: *Settings → Local DNS Records*, each → `192.168.0.231`:
`sonarr`, `radarr`, `prowlarr`, `sabnzbd`, `qbit`, `bazarr`, `houndarr`, `clonarr`, `jellystat`, `home` (+ `.<your-domain>`). Then on the Beelink `docker restart nebula-sync`.

**3. Authentik** (`https://auth.<your-domain>/if/admin/`):
- *Applications → Create with provider*: name `Homelab apps`, slug `homelab-apps`, provider type **Proxy**
  → mode **Forward auth (domain level)**, Authentication URL `https://auth.<your-domain>`, Cookie domain `<your-domain>`
  → bind group **`homelab-admins`**
- *Applications → Outposts* → `authentik Embedded Outpost` → edit → *Applications*: add **Homelab apps**.
  In *Advanced settings* set `authentik_host: https://auth.<your-domain>/`.

**4. App settings that check the hostname** (before the switch, or their UI refuses the new name):
- SABnzbd: *Config → Special → host_whitelist* → add `sabnzbd.<your-domain>` → Save (restart SAB if asked).

**5. Build Caddy with the Cloudflare module and check the config:**
```bash
cd /opt/stacks && git pull && cd nas/media
docker compose build caddy
docker compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile   # must end with "Valid configuration"
```

**6. Switch** (apps first so they release their ports, then Caddy; ~1 min of downtime for these UIs):
```bash
docker compose up -d sonarr radarr prowlarr sabnzbd bazarr houndarr clonarr jellystat homepage gluetun qbittorrent
docker compose up -d caddy
docker compose ps --format '{{.Name}}\t{{.Status}}' | sort
docker compose logs caddy --since 3m 2>&1 | grep -iE 'certificate obtained|could not get certificate' | grep -o '"identifier":"[^"]*"\|certificate obtained successfully\|could not get certificate' | sort | uniq -c
```
Expect `certificate obtained successfully` for `*.<your-domain>`.

**7. Test at home:** `https://sonarr.<your-domain>` → Authentik login → Sonarr. `http://nas:8989` → redirects there.
Homepage widgets, Seerr requests and Bazarr still work (they use the API). From the phone on cellular **without** Tailscale: nothing answers (no public DNS).

**8. Tailscale (away from home):**
```bash
# NAS: route just the NAS's LAN IP over Tailscale (keeps your other flags)
sudo tailscale set --advertise-routes=192.168.0.231/32
```
Tailscale admin console:
- *Machines → nas → Edit route settings* → approve `192.168.0.231/32`
- *DNS → Nameservers → Add nameserver → Custom*: `100.66.160.124` (Beelink Pi-hole), **Restrict to domain** `<your-domain>` (split DNS)

Test on the phone, cellular + Tailscale on: `https://sonarr.<your-domain>` → login → Sonarr. Bonus: `https://auth.<your-domain>/if/admin/` now works away from home too (the request arrives over Tailscale, not the internet).

**9. Monitoring (Beelink):** probes for SABnzbd and qBittorrent changed (`/` redirects now).
```bash
cd /opt/stacks && git pull && cd monitoring
./blackbox/render.sh && docker compose restart blackbox prometheus
```

### Rollback
```bash
cd /opt/stacks && git revert --no-edit <phase-4 commit> && cd nas/media
docker compose up -d caddy          # releases the old ports first this time
docker compose up -d                # apps publish their ports again
```

| Problem | Fix |
|---|---|
| Authentik page says *Not Found* after login | Embedded outpost doesn't have *Homelab apps*, or `authentik_host` is wrong |
| Redirect loop between app and `auth.` | Cookie domain must be `<your-domain>` (no leading dot, no `auth.`) |
| SABnzbd: *Access denied - Hostname verification failed* | Step 4 (host_whitelist) |
| `could not get certificate` with `403`/`authentication` | Cloudflare token permissions or zone; check step 1 |
| `403 Forbidden` at home | Your device isn't using the Pi-hole (resolves to the public IP) |
| Away: name doesn't resolve | Split DNS not set, or Tailscale off |

## Phase 5: one account for Jellyfin, Moonfin, TV apps and Seerr (LDAP)

Friends get **one Authentik account** (by invitation link) and use that password everywhere Jellyfin asks for one:
web, Moonfin, TV and phone apps, Quick Connect, and Seerr (which logs in through Jellyfin). Jellyfin checks the
password with Authentik over LDAP, inside the Docker network.

| Piece | Where | Notes |
|---|---|---|
| LDAP outpost | `authentik-ldap` (nas/authentik/compose.yml) | No host ports; Jellyfin reaches `authentik-ldap:3389` on the media network |
| LDAP provider + app | Authentik → Applications → `LDAP` | Bind flow without MFA (TV apps can't ask for codes); access: group `jellyfin-users` + the service account |
| Service account | `ldapservice` | Its app password is Jellyfin's bind password; may search the directory, nothing else |
| Groups | `jellyfin-users` (may log in), `jellyfin-admins` (Jellyfin admins) | |
| Invitations | Directory → Invitations | Single use, expire; new accounts land in `jellyfin-users` automatically |
| Jellyfin plugin | LDAP Authentication (official catalog) | Only users switched to the LDAP provider (or created by it) use it |

**Nothing changes for a friend until you switch their Jellyfin user to the LDAP provider.** Roll out one friend at a time.
Keep your existing local Jellyfin admin as break-glass (Default provider, never switched).

### A. Authentik: groups, your watching account
1. *Directory → Groups*: create `jellyfin-users` and `jellyfin-admins`.
2. *Directory → Users → Create*: a normal user for **you to watch with**, username **exactly** your current Jellyfin username (not `akadmin`). Set a password (user → *Set password*). Add to `jellyfin-users` and `jellyfin-admins`.

### B. LDAP bind flow (password only)
*Flows and Stages → Flows → Create*: name `LDAP authentication`, slug `ldap-authentication-flow`, designation **Authentication**. Open it → *Stage Bindings*:
- **Create and bind stage** → Identification Stage `ldap-identification`: User fields **Username**, Password stage **default-authentication-password**, order `10`
- **Bind existing stage** → `default-authentication-login`, order `30`

### C. Service account + LDAP provider + outpost
1. *Directory → Users → New Service Account*: username `ldapservice`, **uncheck** "create group", no expiry → copy the **token** (= bind password). Into Vaultwarden.
2. *Applications → Applications → Create with provider*: name `LDAP`, slug `ldap`, provider **LDAP**: Bind flow `ldap-authentication-flow`, Unbind flow `default-invalidation-flow`, Base DN `DC=ldap,DC=goauthentik,DC=io`, Search mode / Bind mode **Cached**, Code-based MFA **off**. Bindings: group **`jellyfin-users`** + user **`ldapservice`**.
3. *Directory → Roles → Create* `ldap-search`, add user `ldapservice`. Then *Applications → Providers → LDAP → Permissions → Assign Role Object Permission*: role `ldap-search`, **Search full LDAP directory**.
4. *Applications → Outposts → Create*: name `LDAP`, type **LDAP**, integration **none (manual)**, applications **LDAP** → *View deployment info* → copy `AUTHENTIK_TOKEN`.

```bash
# NAS
cd /opt/stacks/nas/authentik
nano .env                      # AUTHENTIK_LDAP_TOKEN=<token>
docker compose config >/dev/null && echo OK
docker compose up -d ldap
docker compose logs ldap --tail 20       # "Starting LDAP server" / connected, no 403
```
Authentik → *Outposts*: `LDAP` shows **healthy** with a version.

### D. Jellyfin LDAP plugin
1. Jellyfin *Dashboard → Plugins → Catalog → LDAP Authentication → Install*, then `cd /opt/stacks/nas/media && docker compose restart jellyfin` (streams pause ~30 s).
2. *Dashboard → Plugins → LDAP Authentication*:

| Field | Value |
|---|---|
| LDAP Server | `authentik-ldap` |
| LDAP Port | `3389` |
| Secure LDAP / StartTLS | off (container-to-container on the media network only) |
| LDAP Bind User | `cn=ldapservice,ou=users,dc=ldap,dc=goauthentik,dc=io` |
| LDAP Bind User Password | the service account token |
| LDAP Base DN for searches | `dc=ldap,dc=goauthentik,dc=io` |

→ **Save and Test LDAP Server Settings** → `Connect (Success); Bind (Success); Base Search (Found N Entities)`

| Field | Value |
|---|---|
| LDAP User Filter | `(&(objectClass=user)(memberOf=cn=jellyfin-users,ou=groups,dc=ldap,dc=goauthentik,dc=io))` |
| LDAP Admin Base DN | `dc=ldap,dc=goauthentik,dc=io` |
| LDAP Admin Filter | `(memberOf=cn=jellyfin-admins,ou=groups,dc=ldap,dc=goauthentik,dc=io)` |
| LDAP Attributes | `uid, cn, mail, displayName` |
| LDAP Name Attribute | `cn` |
| Enable User Creation | on (invited friends get a Jellyfin account at first login) |

→ **Save and Test LDAP Filter Settings** → finds your watching account (1 user, 1 admin).

### E. Test with a throwaway account (friends untouched)
Authentik: user `ldaptest` in `jellyfin-users`, set a password → log in to Jellyfin as `ldaptest` in a private window → account is created, empty libraries until you grant access. Moonfin / a TV app with the same login. Then delete `ldaptest` in Authentik and Jellyfin.

### F. Invitations
*Directory → Invitations → New Invitation* → Flow: **Create a new enrollment flow with invitation stage…** (once; slug `friend-enrollment`, user type Internal). Then *Flows and Stages → Stages* → that flow's **User Write** stage → *Create users group* = **`jellyfin-users`**.
Check afterwards: `default-authentication-identification` still has **no** Enrollment flow (no public sign-up link).

Per invitation: Single use **on**, Expires in 7 days, Custom attributes for an existing friend `{"username": "<their Jellyfin username>"}` → send the link (`https://auth.<your-domain>/if/flow/friend-enrollment/?itoken=…`) privately.

### G. Moving an existing friend (one at a time)
1. Invitation with their **exact Jellyfin username** (step F); they set their new password.
2. Jellyfin *Dashboard → Users → <friend> → Authentication Provider* = **LDAP-Authentication** → Save. Watch history, libraries and Seerr requests stay (same Jellyfin user).
3. Tell them: same username, new password, everywhere. Logged-in TVs keep working.

New friends: invitation without username → they log in to Jellyfin once (account created) → grant libraries in Jellyfin → in Seerr *Users → Import Jellyfin Users*.

### H. Wizarr retired (Dec 26, 2026)
Removed from compose, Caddy (`invite.`), DDNS and the public probes; its runbook is gone. Existing Jellyfin accounts were unaffected (Wizarr only created them). Manual leftovers: Cloudflare `invite` A record, Pi-hole `invite.` record, the Beelink's `targets/public.yml` line, Jellyfin API key "Wizarr", and `/opt/appdata/wizarr` (delete after a restic run).

## Password reset (self-service, by email)

Friends reset their own password from the login page: **Forgot username or password?** → their
username or email → a link by email (valid 30 minutes) → new password. The new password works
everywhere Authentik does, including Jellyfin/Moonfin through LDAP. Jellyfin's own "Forgot
password" does not help LDAP users; ignore it.

### A. Email (NAS)

1. Brevo → **Senders, domains & dedicated IPs**: the From address must be a verified sender
   (or the whole domain authenticated with its DKIM/SPF records in Cloudflare).
2. Brevo → **SMTP & API → SMTP**: note the Login, then **Generate a new SMTP key** named `authentik`.
3. Add the four `AUTHENTIK_EMAIL_*` lines from `.env.example` to `nas/authentik/.env`
   (key into Vaultwarden too), then:
   ```bash
   cd /opt/stacks/nas/authentik && docker compose up -d
   docker compose exec worker ak test_email you@example.com     # your own address
   ```
   No email within a minute → `docker compose logs --tail 30 worker | grep -i -E 'smtp|email'`.

### B. Recovery flow (admin UI)

1. **Customization → Blueprints → Create**: name `recovery-email`, path
   `example/flows-recovery-email-verification.yaml` (ships inside the image), **Enabled** → Create.
   It builds the flow `default-recovery-flow`: identify → email link → new password → log in.
2. Once it shows **Successful**, edit the blueprint and turn **Enabled off**. The flow and stages
   stay; this just stops the blueprint re-applying and undoing the edits below (🔒 = blueprint-managed).
3. **Flows and Stages → Stages → `default-recovery-identification` → Edit**: User fields Username +
   Email; turn on **Pretend user exists**, so the form doesn't reveal which usernames are real.
4. **System → Brands → `authentik-default` → Edit → Default flows → Recovery flow**:
   `default-recovery-flow` (takes up to 30 s).
5. **Prompts → `default-user-settings-field-email` → Required** on: a friend with no email address
   can't reset their own password.
6. If the login page shows no "Forgot username or password?" link: **Stages →
   `default-authentication-identification` → Edit → Recovery flow** → `default-recovery-flow`.

### C. Test (with ldaptest, before telling friends)

1. Give the test user an address (a Gmail `+alias` lands in your own inbox), then private window →
   `https://auth.<your-domain>` → **Forgot username or password?** → `ldaptest`. With *Pretend user
   exists* on, a typo still says "Check your inbox" and sends nothing: check `docker compose logs
   server | grep invalid_identifier` for what was actually typed.
2. The email arrives (check spam). Open the link, set a new password, land on the dashboard.
3. Moonfin or Jellyfin web: sign in as `ldaptest` with the **new** password. If the old one still
   works or the new one fails, the outpost cached it: `docker compose restart ldap`, try again.
4. Try an unknown username: the page should say the same thing as for a real one.

### D. Admin fallback

Directory → Users → expand them → **Email recovery link** (sends the same email for you),
**Create recovery link** (you text it to them), or **Set password** for a temporary one they change
at `auth.<your-domain>` → Settings.

### E. Sender and deliverability

Mail goes out as `no-reply@<your-domain>` through Brevo, with the domain authenticated in Brevo
(Cloudflare: `brevo-code` TXT on `@`, CNAMEs `brevo1._domainkey` + `brevo2._domainkey` **DNS only**,
`_dmarc` TXT `p=none`). Tested 2026-12-26: inbox, not spam. A friend who clicks Brevo's
**Unsubscribe** stops getting reset emails: unblock them in Brevo → Transactional → Blocked contacts.

## Upgrades

One minor version at a time (2026.11.x → next release → ...), never skip. Read the release notes, run `backup.sh`, bump `AUTHENTIK_TAG` in `.env`, then:
```bash
cd /opt/stacks/nas/authentik && docker compose pull && docker compose up -d && docker compose logs -f server
```
