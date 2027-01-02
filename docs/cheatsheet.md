# Homelab Command Cheat Sheet

Last updated: 2026-12-16

## Golden rules

Every one of these comes from a real mistake in this homelab.

1. **Check where you are before `up -d` or `rm`:** run `hostname` and `pwd`. `nas/` folders run on the NAS; `monitoring/` runs on the Beelink.
2. **Validate, then restart:** run `docker compose config -q` before `up -d`, and `promtool check config` before restarting Prometheus.
3. **Drills use `stop <service>`, never `down`.** `down` also removes the monitor, so the alert can't fire.
4. **A drill isn't done until RESOLVED arrives** on your phone.
5. **ZFS commands use by-id disk names**, never `/dev/sdX`.
6. **No secrets in Git:** `.env`, ping URLs and API keys stay out. Commit `.env.example` with placeholders instead.
7. **Bind container ports to specific IPs** (`192.168.0.231`, `100.105.219.6`, or `127.0.0.1`). Docker-published ports bypass UFW.
8. **Test a whitelist name with `rcon whitelist add` before putting it in `.env`.** A bad name in `.env` crash-loops the server.
9. **Edit `sabnzbd.ini` only while SABnzbd is stopped,** or it overwrites your change.
10. **Restart gluetun and qBittorrent together** (`docker compose restart gluetun qbittorrent`), and run the leak test after any VPN change (`docs/media.md` → Torrents).
11. **`cat >` replaces a file; `cat >>` appends to it.**
12. **A "variable is not set" warning before `up -d` is an error.** An empty key in `.env` took Caddy (public access) down for 6 min on 2026-11-21.

## Where things live

Two machines, one repo cloned to `/opt/stacks` on both; each runs only its own folders.

| Machine | LAN IP | Tailscale IP | Runs |
| --- | --- | --- | --- |
| NAS (`nas`) | 192.168.0.231 | 100.105.219.6 | Everything in `nas/`: Minecraft, BookStack, Vaultwarden, Immich, media stack, exporters, Samba, NUT server |
| Beelink (`beelink`) | — | 100.66.160.124 | Everything in `monitoring/`: Prometheus, Grafana, Alertmanager, ntfy, blackbox exporter, Pi-hole (secondary DNS) + nebula-sync |
| Raspberry Pi (`pihole`) | — | 100.83.17.99 | Pi-hole (primary DNS), Tailscale exit node (travel only) |

| Path (NAS) | What goes there | In Git? |
| --- | --- | --- |
| `/opt/stacks/` | Instructions: `compose.yml`, scripts, configs | Yes |
| `/opt/appdata/` | Live app data on the NVMe: databases, Minecraft world, app settings | No |
| `/tank/files` | Samba file share | No |
| `/tank/photos` | Immich photos | No |
| `/tank/backups` | Backups (Minecraft, BookStack, Vaultwarden) | No |
| `/data/media`, `/data/usenet` | Media library and downloads (TRaSH layout) | No |
| `.env` files | Secrets for each stack | Never |

## Shell basics

Paths starting with `/` work from anywhere; paths without it are relative to `pwd`.

| Command | What it does |
| --- | --- |
| `hostname` / `pwd` | Which machine / which folder you're in |
| `cd /opt/stacks/nas/media` | Go to a folder (`cd ..` = up one) |
| `ls -la` | List files, including hidden ones like `.env` |
| `cat file` | Print a file |
| `nano file` | Edit a file (Ctrl+O save, Ctrl+X exit, Ctrl+W search; a `>` at a line's end = it continues off-screen) |
| `cat > file <<'EOF' … EOF` | Write a whole file in one paste (replaces it) |
| `cat >> file <<'EOF' … EOF` | Append to the end of a file |
| `grep -n "text" file` | Find lines containing text, with line numbers |
| `sed -i 's\|old\|new\|' file` | Replace text in a file |
| `mkdir -p a/{b,c}` | Make folders (`{b,c}` makes both) |
| `sudo chown -R mmoxey:mmoxey path` | Make yourself the owner |
| `chmod 600 .env` | Only you can read/write (secrets) |
| `chmod +x script.sh` | Make a script runnable |
| `cp a b` / `mv a b` / `rm file` | Copy / move or rename / delete (no trash: gone for good) |
| `rm -rf dir` | Delete a folder and everything in it. Check `hostname` and the path first |
| `find /data -maxdepth 3 -type d \| sort` | List folders |
| `du -sh path` / `ls -lh path` | Folder size / file sizes (on ZFS, `du` right after a write can show 512) |
| `openssl rand -hex 24` | Generate a random password |
| `curl -I http://host:port` | Is a web service answering? (200/302 = yes) |

## Docker and Compose

Run `docker compose` from the stack's folder (where `compose.yml` is); add a service name to act on just that one.

| Command | What it does |
| --- | --- |
| `docker compose config -q` | Check the file. No output = valid |
| `docker compose up -d [svc]` | Create/update and start. Re-reads `compose.yml` and `.env` (recreates the container if they changed) |
| `docker compose stop svc` / `start svc` | Pause / resume with the same settings. Use for drills |
| `docker compose restart svc` | Stop + start. Does **not** re-read `.env` |
| `docker compose down` | Remove the stack's containers. Avoid for drills |
| `docker compose ps` | This stack's containers, status, ports |
| `docker compose logs -f --tail=50 svc` | Follow logs (Ctrl+C to stop watching) |
| `docker compose pull` | Download newer images for the pinned tags |
| `docker ps` / `docker ps -a` | All running / all including stopped containers |
| `docker exec -it name sh` | Shell inside a container |
| `docker inspect name --format '{{.RestartCount}} {{.State.OOMKilled}}'` | Crash-looping? Out of memory? |
| `docker inspect name --format '{{range .Config.Env}}{{println .}}{{end}}'` | Settings the container is actually running with |
| `docker inspect IMAGE --format '{{index .Config.Labels "build_version"}}'` | Exact version of a LinuxServer image, for pinning |
| `docker stats --no-stream` | CPU and RAM per container |
| `docker image prune -a` | Delete unused images (frees disk) |

**Reading `docker ps`:** `Restarting (2)` = crash loop; `Exited (0)` = stopped on purpose; `(healthy)` = healthcheck passing; CREATED older than "Up" = stopped/started, not recreated. In PORTS, `0.0.0.0:` = open to every network.

**Container to container** in the same stack: use the container name and its *inside* port, e.g. `sabnzbd:8080`, not the host port.

## Git workflow

The everyday loop, from `/opt/stacks` on either machine:

```bash
git pull                 # get the other machine's changes first
git status               # what changed? no .env, no .tfstate, no ping URLs
git add path/to/file     # add specific files, not everything
git commit -m "area: what changed"
git push
```

| Situation | Fix |
| --- | --- |
| `pull` says an **untracked** file would be overwritten | Delete or move that local file, then `git pull` |
| `status` shows a file **deleted** that you still want in the repo | `git restore path/to/file` |
| Undo uncommitted edits to a file | `git restore path/to/file` |
| Unstage something you `add`-ed by mistake | `git restore --staged path/to/file` |
| `push` rejected (remote has newer commits) | `git pull` (merge), then `git push`. Never `git push --force` |
| Check a secret isn't tracked | `git ls-files \| grep -i env` should list only `.env.example` files |
| See recent history | `git log --oneline -10` |

## Minecraft

Server container `prominence2`, stack in `nas/gameservers/minecraft`, world in `/opt/appdata/minecraft/prominence`. Prominence II v4.1.8, Fabric 1.20.1.

| Command | What it does |
| --- | --- |
| `docker exec prominence2 rcon-cli list` | Who's online |
| `docker exec prominence2 rcon-cli whitelist add NAME` | Add to whitelist instantly, no restart (spelling must be exact; case doesn't matter) |
| `docker exec prominence2 rcon-cli whitelist remove NAME` | Remove from whitelist |
| `docker exec prominence2 rcon-cli whitelist list` | Show the whitelist |
| `docker exec prominence2 rcon-cli op NAME` | Make someone an operator |
| `docker exec prominence2 rcon-cli say Restarting in 5 min` | Message everyone in game |
| `docker logs -f prominence2 \| grep -i done` | Wait for startup to finish (2–5 min) |
| `docker compose stop prominence2` | Drill: stop the server only (mc-monitor keeps running) |
| `./backup.sh hourly` / `./backup.sh daily` | Take a backup now (to `/tank/backups/minecraft/prominence2/`) |
| `tail -20 /home/mmoxey/mc-backup.log` | Recent backup results |

**Whitelist rule:** `rcon whitelist add` first; only once it works, add the name to `WHITELIST=` in `.env`. Don't recreate the container just for that; `.env` is picked up at the next recreate.

## Monitoring (Beelink)

All from `/opt/stacks/monitoring` on the Beelink. Alerts reach the phone via Alertmanager → ntfy, about 3 minutes after a failure; RESOLVED takes up to 5 more.

| Command | What it does |
| --- | --- |
| `curl -sS http://100.66.160.124:9090/api/v1/query --data-urlencode 'query=probe_success' \| jq -r '.data.result[] \| "\(.metric.service)\t\(.value[1])"' \| sort` | **Is everything up?** Every probed service, internal and public, 1 = up. Prometheus only listens on the Beelink's Tailscale IP, not localhost |
| `docker exec prometheus promtool check config /etc/prometheus/prometheus.yml` | Validate config **and** rule files. Run before every restart |
| `docker compose restart prometheus` | Load new config/rules (only after SUCCESS) |
| `docker exec prometheus wget -qO- "http://blackbox:9115/probe?target=URL&module=http_2xx&debug=true"` | See exactly what a probe sees and why it fails |
| `curl -s http://100.105.219.6:2283/api/server/ping` | Immich health (`{"res":"pong"}`) |
| `curl -I https://nas.<tailnet>.ts.net/alive` | Vaultwarden health, through HTTPS |
| `curl -I http://100.105.219.6:6875/login` | BookStack health |
| `curl -s http://100.105.219.6:9150/metrics \| grep healthy` | Minecraft health (via mc-monitor) |

**Useful Prometheus queries:** `probe_success` (all probed apps, 1 = up), `up` (all scrape targets), `minecraft_status_healthy`, `node_zfs_zpool_state{state="online"}`.

**Planned maintenance:** add a silence in Alertmanager (matcher on `instance` or `service`) before you start, and expire it when you're done.

## ntfy (phone notifications)

Server: `https://ntfy.<your-domain>` (Caddy → Beelink `:8080`, home/Tailscale only). Login required for everything (`deny-all`); the phone app stores logins **per server URL**.

| Topic | Who posts | Subscribe on the phone? |
|---|---|---|
| `homelab-alerts` | Alertmanager (via ntfy-alertmanager), CrowdSec ban notices | **Yes**: every alert lands here |
| `watch-dog-…` on **ntfy.sh** | healthchecks.io dead man's switch (outside the homelab) | Yes, leave it on ntfy.sh |

Topic names are **case-sensitive**: iPhone capitalizes the first letter when you type it (`Homelab-alerts` is a different, empty topic).

| Command | What it does |
|---|---|
| `curl -u <user> -d "test" https://ntfy.<your-domain>/homelab-alerts` | Send a test push (curl prompts for the password; nothing lands in shell history) |
| `docker logs ntfy --since 5m \| tail -2` | `messages_published` going up = ntfy received it; `subscribers=0` is normal on iPhone (no open connection in the background) |
| `grep -i topic /opt/stacks/monitoring/ntfy-alertmanager/config` | Which topic Alertmanager's bridge publishes to |

**If the server address ever changes** (base URL): on the iPhone, add a user for the new URL (Settings → Users), **unsubscribe and re-subscribe** every topic on the new URL, and delete the old ones. iPhone push is tied to the exact URL a topic was subscribed with, so old subscriptions silently stop waking up. Then run a real drill: stop `node-exporter`, wait ~3 min for TargetDown, start it, wait for RESOLVED.

## ZFS, drives and system health (NAS)

Pool `tank`: RAIDZ1 on 4× 18 TB, about 47 TiB usable. Survives one drive failing.

| Command | What it does |
| --- | --- |
| `zpool status -x` | "all pools are healthy" = fine |
| `zpool status tank` | Each drive's state and READ/WRITE/CKSUM error counts |
| `zpool list` / `zfs list` | Pool size and free space / each dataset's usage |
| `sudo zpool scrub tank` | Check every block (also runs monthly from cron) |
| `ls -l /dev/disk/by-id/ \| grep ZVT \| grep -v part` | Drive by-id names (use these, never `/dev/sdX`) |
| `sudo smartctl -H /dev/sdX` | Drive's own health verdict: PASSED / FAILED |
| `sudo smartctl -A /dev/sdX` | Temperatures and warning counters (reallocated, pending sectors) |
| `df -h /data /tank/files /opt/appdata` | Free space where it matters |
| `free -h` | RAM (look at "available") |
| `awk '/^size/ {printf "%.1f GiB\n", $3/2^30}' /proc/spl/kstat/zfs/arcstats` | ZFS cache (ARC) size; capped at 16 GiB |
| `sudo dmesg -T \| tail -30` | Recent kernel messages (disk errors, OOM kills) |
| `timedatectl` | Time zone and clock |
| `systemctl status smbd` | Is a system service running? |

## Networking and access

Port-forwarded, and nothing else: **80/443 → Caddy** (`watch.` → Jellyfin, `request.` → Seerr) and **25565 → Minecraft** (whitelisted). Everything else is LAN + Tailscale only; never forward 445 (Samba) or any app port.

| Command | What it does |
| --- | --- |
| `sudo ufw status numbered` | Firewall rules (edit them in `ansible/group_vars/storage.yml`, then run the playbook) |
| `ansible-playbook site.yml --limit nas --check --diff` | Dry run: show what would change |
| `ansible-playbook site.yml --limit nas` | Apply |
| `tailscale status` | Your devices and how they're connected |
| `tailscale serve status` | The HTTPS proxy for Vaultwarden |
| `sudo ss -tlnp \| grep PORT` | What's listening on a port |
| `curl -4 -s ifconfig.me` | Your current public IP |
| `nslookup NAME 1.1.1.1` | What a DNS name points to (`NXDOMAIN` under an answer = no IPv6, ignore) |
| `cd /opt/stacks/nas/media && docker compose logs -f caddy` | Caddy log (certificates, errors); Ctrl+C to stop watching |
| `docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile` | Check the Caddyfile before restarting Caddy |
| `curl -sI --resolve watch.<your-domain>:443:192.168.0.231 https://watch.<your-domain>/health` | Test Caddy + certificate + Jellyfin from inside, skipping DNS and the router |
| `docker compose -f /opt/stacks/nas/ddns/compose.yml logs --tail=20` | DDNS: did the A records update? |
| `docker exec crowdsec cscli decisions list` | IPs CrowdSec has banned right now |
| `docker exec crowdsec cscli decisions delete --ip IP` | Unban an IP |
| `docker exec crowdsec cscli bouncers list` | Caddy bouncer connected? (recent "Last API pull") |
| `ssh nas` / `ssh beelink` | Log in (SSH keys only) |
| `scp file nas:/path/` | Copy a file to the NAS (needs an SSH key on the sending machine) |
| `testparm -s` | Check the Samba config |
| `sudo systemctl restart smbd` | Apply Samba changes |

**File share:** Mac `smb://nas/nasfileshare`; Windows `\\192.168.0.231\nasfileshare` (or map it as a drive: `net use Z: \\192.168.0.231\nasfileshare /user:mmoxey /persistent:yes`). Lands in `/tank/files`.

**From Windows:** `Test-NetConnection 192.168.0.231 -Port 445` checks a port is reachable.

## Backups and cron

> Schedules are managed by Ansible (`ansible/roles/nas/tasks/main.yml`). Don't edit them with `crontab -e`: change the role and run the playbook. Lines marked `#Ansible:` are Ansible's.

Every backup pings healthchecks.io on success, so a missed run alerts. They land on the pool, then **restic copies everything irreplaceable to Backblaze B2 at 5:00** (details: `docs/backups.md`).

| Backup | Run it now | Schedule | Goes to | Keeps |
| --- | --- | --- | --- | --- |
| Minecraft | `nas/gameservers/minecraft/backup.sh hourly` (or `daily`) | Hourly :00, daily 4:30 | `/tank/backups/minecraft/prominence2/` | 24 hourly, 7 daily |
| BookStack | `nas/bookstack/backup.sh` | Daily 3:15 | `/tank/backups/bookstack/` | 7 |
| Vaultwarden | `sudo nas/vaultwarden/backup.sh` (root cron) | Daily 3:45 | `/tank/backups/vaultwarden/` | 30 |
| Immich database | Built in (Administration → Settings → Backup) | Daily | `/tank/photos/backups/` | Set in Immich |
| **Off-site (restic → B2)** | `sudo nas/restic/backup.sh` (root cron) | Daily 5:00 | Backblaze B2, encrypted | 7 daily, 4 weekly, 6 monthly |

| Command | What it does |
| --- | --- |
| `crontab -l` / `crontab -e` | Your scheduled jobs: list / edit (change schedules in Ansible, not here) |
| `sudo crontab -l` | Root's scheduled jobs (Vaultwarden backup, restic) |
| `sudo bash -c 'source /root/.restic.env && restic snapshots'` | Off-site snapshots in B2 |
| `sudo bash -c 'source /root/.restic.env && restic stats --mode raw-data'` | How much is stored in B2 |
| `sudo tail -20 /var/log/restic-backup.log` | Last off-site run (`=== … ok` at the end) |
| `ls -1t /tank/backups/bookstack/ \| head` | Newest backups first |
| `tail -20 /home/mmoxey/bookstack-backup.log` | Recent results (also `mc-backup.log`; root's in `/var/log/vaultwarden-backup.log`) |

**Cron format:** `minute hour day month weekday`. `0 * * * *` = every hour on the hour; `15 3 * * *` = 3:15 every day.

**Restore tests:** each runbook has the exact steps. The rule: restore into a throwaway container, check real content came back, then delete the throwaway.

## Service quick links

Use the HTTPS names everywhere: at home they resolve through Pi-hole, away they work over Tailscale. Internal names answer `403` from the internet. Direct `http://100.105.219.6:<port>` still works over Tailscale for debugging; the LAN IP has no plain-HTTP app ports since 2026-12-27. Logins are in Vaultwarden.

| Service | Browser | From other containers | Stack folder |
| --- | --- | --- | --- |
| Vaultwarden | https://nas.<tailnet>.ts.net | — | `nas/vaultwarden` |
| Authentik admin | https://auth.<your-domain>/if/admin/ (LAN/Tailscale; 403 from the internet) | `authentik-server:9000` | `nas/authentik` |
| Pi-hole admin | https://pihole.<your-domain>/admin · https://pihole-backup.<your-domain>/admin | — | Pi (bare metal) · `monitoring/pihole` |
| Homepage | https://home.<your-domain> | `homepage:3000` | `nas/media` |
| Immich | https://photos.<your-domain> | — | `nas/immich` |
| BookStack | https://notes.<your-domain> | — | `nas/bookstack` |
| Firefly III | https://money.<your-domain> (importer: https://money-import.<your-domain>) | `firefly:8080` | `nas/firefly` |
| SABnzbd | https://sabnzbd.<your-domain> | `sabnzbd:8080` | `nas/media` |
| qBittorrent (via VPN) | https://qbit.<your-domain> | `gluetun:8090` | `nas/media` |
| Prowlarr | https://prowlarr.<your-domain> | `prowlarr:9696` | `nas/media` |
| Sonarr | https://sonarr.<your-domain> | `sonarr:8989` | `nas/media` |
| Radarr | https://radarr.<your-domain> | `radarr:7878` | `nas/media` |
| Jellyfin | https://watch.<your-domain> (anywhere) | `jellyfin:8096` | `nas/media` |
| Seerr | https://request.<your-domain> (anywhere) | `seerr:5055` | `nas/media` |
| Navidrome (music) | https://music.<your-domain> (anywhere) | `navidrome:4533` | `nas/media` |
| Bazarr / Clonarr / Jellystat | https://bazarr. / clonarr. / jellystat.<your-domain> | — | `nas/media` |
| Minecraft | Game address on port 25565 (public) | `prominence2:25565` | `nas/gameservers/minecraft` |
| File share | `smb://nas/nasfileshare` | — | `/etc/samba/smb.conf` (copy in `nas/samba`) |
| Music share | `\\192.168.0.231\music` (= `/data/media/music`) | — | `/etc/samba/smb.conf` |
| Prometheus | https://prometheus.<your-domain> (Authentik) | `prometheus:9090`, `100.66.160.124:9090` (Tailscale) | `monitoring` (Beelink) |
| Grafana | https://grafana.<your-domain> | `100.66.160.124:3000` (Tailscale) | `monitoring` (Beelink) |
| Alertmanager | https://alertmanager.<your-domain> (Authentik) | `alertmanager:9093`, `100.66.160.124:9093` (Tailscale) | `monitoring` (Beelink) |

Sonarr, Radarr and Jellyfin are listed with their planned ports; they aren't running yet. Prometheus, Grafana and Alertmanager ports are their defaults; change them here if yours differ.

## Terraform (B2)

Run from `/opt/stacks/terraform/b2` on the NAS. Needs the **B2 master key** (Vaultwarden), only for plan/apply.

```bash
alias tf='docker run --rm -it -u "$(id -u):$(id -g)" -e HOME=/tmp -e B2_APPLICATION_KEY_ID -e B2_APPLICATION_KEY -v "$PWD":/work -w /work hashicorp/terraform:1.17.2'
export B2_APPLICATION_KEY_ID='<master keyID>'
read -rsp 'Master applicationKey: ' B2_APPLICATION_KEY; echo; export B2_APPLICATION_KEY
tf plan -out=b2.tfplan && tf apply b2.tfplan && rm b2.tfplan
unset B2_APPLICATION_KEY B2_APPLICATION_KEY_ID
```

`terraform.tfstate` contains the restic key: never commit it (copy attached in Vaultwarden).

## Adding a new public site (order matters)

1. Service running and reachable from Caddy: `docker exec caddy wget -qO- http://<container>:<port> | head -3`
2. Add the name to `DOMAINS` in `nas/ddns/compose.yml`, `docker compose up -d` there; Cloudflare record = public IP, grey cloud
3. Check public DNS: `dig +short <name> @1.1.1.1` → same IP as `watch.`
4. **Only then** add the Caddy block, `caddy validate`, `caddy reload`, look for "certificate obtained successfully"
5. Probe (`service: <name>-public`), runbook `<name>-public-down.md`, UptimeRobot, README

If anything looked the name up before step 3, it cached "doesn't exist" (negative caching):
`docker compose restart caddy` (NAS) , `sudo systemctl restart pihole-FTL` (Pi) and `docker restart pihole` (Beelink), then `sudo resolvectl flush-caches`.

## DNS (two Pi-holes)

Primary = the Pi. Secondary = the Beelink (Docker, `monitoring/pihole`). nebula-sync copies the Pi's config to the Beelink every hour.

Admin pages (since 2026-12-27, no plain HTTP on the LAN):

| Pi-hole | Admin URL | Notes |
|---|---|---|
| Pi (primary) | **`https://pihole.<your-domain>/admin`** (Caddy, real cert, Authentik first) | Direct fallback `https://192.168.0.112/admin` (self-signed warning). The Pi serves HTTPS only (`webserver.port = 443s,[::]:443s`) |
| Beelink (replica) | **`https://pihole-backup.<your-domain>/admin`** | Direct fallback `http://100.66.160.124:8081/admin` (Tailscale). Changes there are overwritten hourly anyway |

nebula-sync reaches the Pi at `https://100.83.17.99` (Tailscale). If the Pi's Tailscale is down, the hourly sync fails and logs an error; DNS keeps working.

| Task | How |
|---|---|
| Add/change a local DNS record or blocklist | **On the Pi only** (web UI → Settings → Local DNS Records). It reaches the Beelink at the next hourly sync |
| Sync now | `docker restart nebula-sync` (Beelink), then `docker logs nebula-sync --tail 5` → `Sync completed` |
| Test both | `dig +short watch.<your-domain> @<pi-ip>` and `@<beelink-ip>` → both return the NAS LAN IP |
| Test failover | Pi: `sudo systemctl stop pihole-FTL` → browsing still works → `sudo systemctl start pihole-FTL` |
| Alerts | `PiholeDown` (one fails), `AllDNSDown` (both). Runbook: `docs/runbooks/pihole-down.md` |

Rules: never set a public resolver (1.1.1.1) as a secondary on the router; it bypasses local records. Don't use the exit node at home.
