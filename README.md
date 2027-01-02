# homelab

A two-machine homelab run like a small production environment: everything is defined in Git, every alert has a runbook, and every outage, real or drilled, gets a blameless postmortem.

| | |
|---|---|
| **Machines** | NAS (does the work) · Beelink (watches everything) · Raspberry Pi (DNS) |
| **Open to the internet** | 2 ports: 443/80 (Caddy) and 25565 (Minecraft) |
| **Identity** | One Authentik login with MFA for every app; friends join by invitation |
| **Encryption** | HTTPS everywhere, on the LAN too |
| **Monitoring** | 20 alert rules, each with a runbook; alerts reach my phone in about 3 min |
| **Backups** | Nightly, restore-tested, encrypted off-site copy in Backblaze B2 |
| **Postmortems** | 9 so far (see [below](#postmortems)) |

![Homelab diagram](docs/homelab-diagram.png)

## Contents

- [Machines](#machines)
- [How it's reached](#how-its-reached)
- [Security](#security)
- [Storage](#storage)
- [Monitoring and alerts](#monitoring-and-alerts)
- [Backups and recovery](#backups-and-recovery)
- [How changes are made](#how-changes-are-made)
- [Repo layout](#repo-layout)
- [Postmortems](#postmortems)

## Machines

### NAS: does the work

Jonsbo N5 · i5-14600K · 64 GB RAM · ZFS RAIDZ1 on 4× 18 TB (47 TiB usable) · 2.5 GbE · Ubuntu 26.04

| Area | Services |
|---|---|
| Media | Jellyfin, Seerr, Sonarr, Radarr, Prowlarr, SABnzbd, qBittorrent (VPN-only via gluetun), Bazarr, Clonarr, Jellystat ([docs/media.md](docs/media.md)) |
| Music | Navidrome |
| Edge | Caddy (custom build with CrowdSec + Cloudflare DNS), CrowdSec with AppSec WAF, Cloudflare DDNS |
| Identity | Authentik: SSO + MFA, OIDC, forward auth, LDAP outpost for Jellyfin, invitations, password reset by email ([docs/authentik.md](docs/authentik.md)) |
| Apps | Vaultwarden, Immich (`photos.`), BookStack (`notes.`), Firefly III + SimpleFIN sync (`money.`), Homepage dashboard (`home.`) |
| Games | Modded Minecraft + mc-monitor, Discord bot that starts and idle-stops servers |
| Infra | Samba, NUT server (UPS over USB), node_exporter, smartctl-exporter, cAdvisor |

### Beelink SER Pro: watches everything

Ubuntu 26.04 · Prometheus, Grafana, Alertmanager, blackbox exporter, ntfy (push to phone), node_exporter, NUT client, Pi-hole (secondary DNS) + nebula-sync

### Raspberry Pi: home DNS

Raspberry Pi OS · Pi-hole (primary DNS), Tailscale exit node (for travel)

### Outside services

| Service | Job |
|---|---|
| healthchecks.io | Watches the watcher: dead man's switch for alerting, backup checks, DDNS heartbeat |
| UptimeRobot | Checks the public sites every 5 min from the internet (DNS → ISP → router → Caddy) |
| Backblaze B2 | Encrypted restic backups; bucket and key managed with Terraform |
| Cloudflare | DNS for the domain (DNS only, not proxied), DNS-01 for the wildcard certificate |
| Brevo | Sends password-reset email from the domain (DKIM + DMARC) |

## How it's reached

**From the internet, and nothing else:**

| Port | Goes to | Protection |
|---|---|---|
| 443 / 80 | Caddy → `watch.` (Jellyfin), `request.` (Seerr), `music.` (Navidrome), `auth.` (Authentik) | Automatic HTTPS, CrowdSec bans + AppSec WAF, admin pages blocked from outside |
| 25565 | Minecraft | Whitelisted game server |

**From home and Tailscale:**

- Every app has an HTTPS name with a real wildcard certificate: `sonarr.`, `photos.`, `notes.`, `pihole.` and so on. These names exist only in Pi-hole, and Caddy answers `403` to anyone outside the LAN and Tailscale.
- Admin pages sit behind Authentik forward auth (SSO + MFA).
- Direct app ports are bound to the Tailscale IP only, which is WireGuard-encrypted. Old `http://nas:<port>` addresses redirect to HTTPS.
- Vaultwarden is reachable only through `tailscale serve` (HTTPS, tailnet only).
- The two machines talk to each other over Tailscale.

## Security

- **One identity.** Authentik is in front of everything: OIDC for Grafana and Immich, forward auth for admin UIs, LDAP for Jellyfin and its apps. Friends join by single-use invitation and reset their own passwords; every app has an explicit group binding.
- **Encrypted everywhere, LAN included.** No app port speaks plain HTTP on the LAN; Samba requires SMB3 encryption; Pi-hole sync runs over Tailscale + HTTPS.
- **Edge protection.** CrowdSec reads Caddy and Jellyfin logs and bans scanners and brute-force IPs; home and Tailscale ranges are whitelisted. Its AppSec WAF checks every request to the public sites and **fails open**, so a CrowdSec crash can't take the sites down ([postmortem #9](docs/postmortems/2026-12-27-appsec-crowdsec-crashloop.md)); `CrowdSecDown` covers the gap.
- **Least exposure.** Two ports forwarded; internal names `403` from outside; the Jellyfin admin account can't log in from the internet. Docker-published ports bypass UFW, so nothing internal listens on `0.0.0.0`.
- **Kill-switched torrents.** qBittorrent shares the VPN container's network, so it can't reach the internet if the VPN drops (tested).
- **Secrets stay out of Git.** `.env` files, tokens, ping URLs and the domain are git-ignored; `*.example` files show the format.

## Storage

| Dataset / disk | Mount | Used for |
|---|---|---|
| `tank/data` (recordsize 1M) | `/data` | Media library + Usenet downloads (TRaSH Guides hardlink layout) |
| `tank/files` | `/tank/files` | Samba file share |
| `tank/photos` | `/tank/photos` | Immich library + its database dumps |
| `tank/gameservers` | `/tank/gameservers` | Game server data |
| `tank/backups` | `/tank/backups` | App backups: Minecraft, BookStack, Vaultwarden, Authentik, Firefly |
| NVMe (1 TB) | `/opt/appdata` | Live app data and databases (fast tier) |

- RAIDZ1 survives any one drive failing; monthly scrubs.
- lz4 compression and `atime=off` everywhere; ZFS ARC capped at 16 GiB.
- Databases live on the NVMe and their backups on the pool, so each copy is on different hardware.
- Before any data was stored: drives got SMART short + long tests and a 48-hour destructive `badblocks` pass; RAM got 4 passes of MemTest86. Zero errors.

## Monitoring and alerts

```
exporters / blackbox probes → Prometheus (every 15 s) → alert rule
    → Alertmanager → ntfy → phone (with a runbook link)
Alertmanager → Watchdog heartbeat every minute → healthchecks.io → email / push
```

- **Black-box probes** load each app the way a user would, so "container up, app broken" still alerts.
- **Inside and outside:** Prometheus probes from the Beelink; UptimeRobot checks the public URLs from the internet.
- **One generic `ServiceDown` rule** covers every probed app: its `service` and `severity` come from labels on the probe, and the runbook link is built from the service name. Adding an app is one line of config.

| Area | Alert | Fires when | Runbook |
|---|---|---|---|
| **Monitoring itself** | Watchdog | healthchecks.io stops getting heartbeats | [watchdog-down.md](docs/runbooks/watchdog-down.md) |
| | TargetDown | Prometheus can't scrape a target for 2 min | [target-down.md](docs/runbooks/target-down.md) |
| **Apps** | ServiceDown | A probed app stops answering for 2 min (Jellyfin, Vaultwarden and public Jellyfin critical; the rest warning) | `<service>-down.md`, e.g. [media-down.md](docs/runbooks/media-down.md) |
| | CertExpiringSoon | A TLS certificate expires in under 14 days | [caddy-down.md](docs/runbooks/caddy-down.md) |
| **Identity and edge** | AuthentikLDAPDown | LDAP outpost unreachable for 2 min: friends can't sign in to Jellyfin | [authentik-ldap-down.md](docs/runbooks/authentik-ldap-down.md) |
| | CrowdSecDown | CrowdSec gone, stopped or restart-looping: sites up but unprotected | [crowdsec-down.md](docs/runbooks/crowdsec-down.md) |
| **DNS** | PiholeDown / AllDNSDown | One Pi-hole down for 2 min / both for 1 min | [pihole-down.md](docs/runbooks/pihole-down.md) |
| **Games** | GameServerDown / GamebotDown | A game server or the Discord bot's manager isn't answering for 5 min | [minecraft-down.md](docs/runbooks/minecraft-down.md) |
| **Storage** | ZpoolNotOnline | The pool is degraded or worse for 1 min | [zpool-not-online.md](docs/runbooks/zpool-not-online.md) |
| | DiskSpaceLow / PoolSpaceLow / DiskWillFillIn24h | A disk < 15% free, the pool < 7 TiB free, or anything filling within 24 h | [disk-space-low.md](docs/runbooks/disk-space-low.md) |
| **Hardware** | DriveHot | A drive above 50 °C for 10 min | [drive-hot.md](docs/runbooks/drive-hot.md) |
| | DriveFailing | A drive's SMART status reports FAILED | [drive-failing.md](docs/runbooks/drive-failing.md) |
| | HBAHot / HBAFanStopped / HBATempMissing | HBA chip too hot, its fan stopped, or its temperature metric missing | none yet |
| | LowMemory | A host below 10% free RAM for 10 min | [low-memory.md](docs/runbooks/low-memory.md) |

New runbooks start from [`_TEMPLATE.md`](docs/runbooks/_TEMPLATE.md).

### Dashboards

Saved as JSON in `monitoring/grafana/dashboards/` and provisioned from Git.

| Dashboard | Answers |
|---|---|
| Node Exporter Full | Is the machine healthy? (CPU, RAM, disk, network) |
| cAdvisor | Which container is using the resources? |
| Minecraft | Is the game up, how fast does it answer, and who's playing? |
| Drives (SMART) | Drive health, temperatures, warning counters, NVMe wear |

## Backups and recovery

**3-2-1:** each app dumps itself to the pool every night, and restic copies everything irreplaceable off-site to Backblaze B2 at 05:00 (encrypted before it leaves the NAS; 7 daily / 4 weekly / 6 monthly; weekly integrity check). Media is not backed up, by design.

| What | When | Kept |
|---|---|---|
| Minecraft worlds | Hourly + nightly | 24 hourly, 7 nightly |
| BookStack, Vaultwarden, Authentik, Firefly | Nightly | 7 to 30 |
| Immich database | Immich's own dumps | In `tank/photos` |
| Off-site copy (all of the above + photos, files, music, app data) | 05:00 | 7 daily / 4 weekly / 6 monthly |

- Every backup is **restore-tested** into a throwaway container; missed or failed runs alert via healthchecks.io.
- Schedules are managed by Ansible.

**Rebuild from scratch.** If the NAS's OS disk dies: install Ubuntu → clone this repo → run one Ansible playbook → restore secrets from the password manager → `docker compose up`. The playbook sets up hardening, firewall, Docker and Tailscale, imports the ZFS pool, mounts the NVMe, and restores Samba, the UPS config and every backup schedule.

| Doc | Covers |
|---|---|
| [docs/rebuild.md](docs/rebuild.md) | Rebuild for three scenarios (OS disk, app-data NVMe, whole machine), secrets checklist, verification |
| [docs/backups.md](docs/backups.md) | What is backed up where, and how to restore from B2 |
| [ansible/README.md](ansible/README.md) | What each role manages; dry run → apply → `changed=0` |

## How changes are made

- **Infrastructure as code.** Docker Compose for every service, Ansible for the hosts (storage, shares, UPS, firewall, backup schedules). A second Ansible run reports `changed=0`.
- **Pinned versions.** Images are pinned; an upgrade is a deliberate one-line change. (Exception: the Minecraft modpack follows the latest CurseForge release.)
- **Validate before restart.** `docker compose config -q`, `caddy validate`, `promtool check`, `amtool check-config` and `ansible-playbook --check --diff` before anything goes live.
- **Gated rollouts.** A change that adds something to the request path is rolled out one step at a time, each checked before the next.
- **Drills.** Alerts are tested by breaking things on purpose; a drill isn't finished until the *Resolved* notification arrives.
- **Planned maintenance under a silence.** Alertmanager silences scoped to the host being worked on, expired when it's back.
- **Power protection.** A CyberPower UPS shared via NUT, so both machines shut down cleanly.
- **Redundant DNS.** Pi-hole on the Pi (primary) and the Beelink (secondary, synced hourly). Router DHCP and Tailscale hand out both; the servers ignore Tailscale DNS, so monitoring never depends on the thing it watches ([postmortem #7](docs/postmortems/2026-12-07-pihole-powered-off.md)).

## Repo layout

```
ansible/              Host configuration (see ansible/README.md)
  roles/              base, docker, tailscale (all hosts) · nas (ZFS, NVMe, Samba, NUT, backup schedules)
  group_vars/         UFW rules per group
terraform/b2/         Backblaze B2 bucket + bucket-scoped restic key (state kept out of Git)
monitoring/           Beelink: Prometheus, Grafana, Alertmanager, blackbox, ntfy, Pi-hole (secondary)
  prometheus/rules/   Alert rules
  grafana/dashboards/ Dashboard JSON
nas/
  media/              Media apps, Navidrome, Homepage, Caddy, CrowdSec (+ AppSec WAF)
  authentik/          Single sign-on (server, worker, PostgreSQL, LDAP outpost) + backup script
  vaultwarden/        Password manager + backup script
  immich/             Photos
  bookstack/          Wiki + MariaDB + backup script
  firefly/            Firefly III + Data Importer (SimpleFIN) + MariaDB, sync and backup scripts
  gameservers/        Minecraft + mc-monitor + backups · gamebot (Discord bot, socket proxy)
  restic/             Nightly off-site backup script + excludes
  ddns/               Cloudflare DDNS (scoped API token, locked-down container)
  samba/              smb.conf (deployed by Ansible)
  exporters/          node_exporter, smartctl-exporter, cAdvisor
  nut/                UPS config (deployed by Ansible; passwords in *.example only)
tools/
  sonarr-autoimport/  Python service that imports Sonarr downloads stuck on manual import
docs/
  media.md            Media stack, public access, hardening, CrowdSec
  authentik.md        Single sign-on: setup, phases, bindings, password reset
  backups.md          What is backed up where, off-site restic/B2, restore steps
  rebuild.md          Rebuild the NAS from scratch (disaster recovery)
  cheatsheet.md       Everyday commands and every service's address
  runbooks/           What to do when each alert fires
  postmortems/        Blameless write-ups of every outage and drill
```

The same repo is cloned to `/opt/stacks` on both machines; each one runs only its own folders.

## Postmortems

New write-ups start from [`_TEMPLATE.md`](docs/postmortems/_TEMPLATE.md), which also records how friends were told (target: first notice within 10 min; see [`user-comms.md`](docs/runbooks/user-comms.md)).

| # | Date | What happened |
|---|---|---|
| 9 | 2026-12-27 | [AppSec rollout crash-looped CrowdSec: every public site HTTP 500 for ~3 min](docs/postmortems/2026-12-27-appsec-crowdsec-crashloop.md) |
| 8 | 2026-12-18 | [CrowdSec banned a friend (Moonfin's Discover page looked like crawling)](docs/postmortems/2026-12-18-crowdsec-banned-friend.md) |
| 7 | 2026-12-07 | [Pi-hole host powered off: home-wide DNS outage, misleading alerts](docs/postmortems/2026-12-07-pihole-powered-off.md) |
| 6 | 2026-12-04 | [`invite.` stale DNS after an IP change (config never applied)](docs/postmortems/2026-12-04-invite-stale-dns.md) |
| 5 | 2026-12-03 | [CrowdSec banned the home IP (subtitle fonts looked like crawling)](docs/postmortems/2026-12-03-crowdsec-banned-home-ip.md) |
| 4 | 2026-11-17 | [Minecraft drill left the server down ~9 h](docs/postmortems/2026-11-17-minecraft-down-drill.md) |
| 3 | 2026-11-09 | [Power loss: monitoring down ~10 h](docs/postmortems/2026-11-09-power-loss-monitoring-outage.md) |
| 2 | 2026-11-08 | [Alertmanager / dead man's switch drill](docs/postmortems/2026-11-08-alertmanager-deadmans-drill.md) |
| 1 | 2026-11-08 | [node_exporter drill](docs/postmortems/2026-11-08-node-exporter-drill.md) |
