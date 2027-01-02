# Firefly III + SimpleFIN (personal finance)

Bank and card transactions arrive by themselves every night: **SimpleFIN Bridge** reads them
(read-only) from the banks, the **Firefly Data Importer** pulls them at 02:30, and **Firefly III**
shows them. No CSV files.

```
banks ──(read-only)──► SimpleFIN Bridge ──► firefly-importer ──(API, Docker network)──► firefly ──► firefly-db
                        (paid subscription)   sync.sh, root cron 02:30                  money.<domain>
```

| Piece | Where | Notes |
|---|---|---|
| Firefly III | `nas/firefly/compose.yml`, container `firefly` | `https://money.<your-domain>`, its own login + **2FA**. No host ports |
| Data Importer | same file, container `firefly-importer` | `https://money-import.<your-domain>`, **Authentik forward auth** (it has no login of its own). Web import endpoints off |
| Database | same file, container `firefly-db` (MariaDB 11.8) | Default network only: nothing outside the stack reaches it |
| Account mapping | `/opt/appdata/firefly/importer/simplefin.json` | Which SimpleFIN account goes to which Firefly account. Not in Git |
| Secrets | `nas/firefly/.env` (mode 600) | `APP_KEY`, DB passwords, Firefly access token, SimpleFIN token. Also in Vaultwarden + the off-NAS copy. **Never in Git or chat** |
| Sync | `nas/firefly/sync.sh`, root cron 02:30 (Ansible) | Log `/var/log/firefly-sync.log`; writes `firefly.prom` → alert **FireflySyncStale** |
| Backup | `nas/firefly/backup.sh`, root cron 03:20 (Ansible) | `/tank/backups/firefly/` (700), 14 kept → restic → B2 at 05:00 |
| Probe | Beelink, `targets/private.yml` | `https://money.<your-domain>/health` → **ServiceDown** `service=firefly` |

**Rules for this stack:** internal-only, never a public route, never an AI/cloud connection to
this data. Pin versions; read the changelog before bumping.

---

## Setup (do the steps in order)

### 0. SimpleFIN Bridge (browser)
1. Go to SimpleFIN Bridge, check that **every bank and card issuer you use is supported**, then sign up.
2. Connect your banks there. Don't create the app token yet (step 5).

### 1. Folders and secrets (NAS)
```bash
hostname                                  # must say nas
cd /opt/stacks && git pull
sudo mkdir -p /opt/appdata/firefly/{db,upload,importer}
sudo chown 33:33 /opt/appdata/firefly/upload /opt/appdata/firefly/importer   # www-data in both images

cd /opt/stacks/nas/firefly
cp .env.example .env && chmod 600 .env
echo "APP_KEY=$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)" >> .env
echo "DB_PASSWORD=$(openssl rand -base64 36 | tr -dc 'A-Za-z0-9')" >> .env
echo "DB_ROOT_PASSWORD=$(openssl rand -base64 36 | tr -dc 'A-Za-z0-9')" >> .env
nano .env      # set DOMAIN and SITE_OWNER; delete the three EMPTY APP_KEY= / DB_PASSWORD= / DB_ROOT_PASSWORD= lines
awk -F= '/^APP_KEY=/{print length($2)}' .env    # must print 32
```
Copy `APP_KEY` and both DB passwords into Vaultwarden **and** the off-NAS copy now.

### 2. DNS (on the Pi only)
Pi-hole → *Settings → Local DNS Records*: `money.<your-domain>` → `192.168.0.231` and
`money-import.<your-domain>` → `192.168.0.231`. Then on the Beelink: `docker restart nebula-sync`.

### 3. Start it, reload Caddy, register right away
```bash
cd /opt/stacks/nas/firefly
docker compose config >/dev/null && echo OK
docker compose pull && docker compose up -d
docker compose ps                         # firefly-db "healthy", all three up
docker compose logs --tail=30 firefly

cd /opt/stacks/nas/media
docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile && docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
```
Open `https://money.<your-domain>` and **register your account now** (the first account is the admin).
Then:
- *Profile → 2FA*: turn it on, save the backup codes in Vaultwarden.
- *Administration → Configuration*: **Single user mode** on (no more registrations).
- Create your asset accounts (checking, savings) and credit cards, named like the bank's.

### 4. Access token for the importer
Firefly → *Profile → OAuth → Personal Access Tokens → Create*, name `data-importer` → copy it.
```bash
cd /opt/stacks/nas/firefly
nano .env                     # FIREFLY_III_ACCESS_TOKEN=<token>
docker compose up -d firefly-importer
```
Into Vaultwarden. It lets anyone who has it read and write all your Firefly data.

### 5. Connect SimpleFIN (first import, in the browser)
1. SimpleFIN Bridge → *New app connection* → copy the **setup token**. It can be claimed **once**.
2. Open `https://money-import.<your-domain>` (Authentik login) → **SimpleFIN** → paste the token.
3. Map each SimpleFIN account to the Firefly account you made in step 3. Date range: the default (about 90 days) is fine.
4. Run the import, then check a few transactions in Firefly against your bank.
5. On the last page, **download the configuration file**.

If the importer shows the long-lived **access URL** after claiming, put it in `.env` as
`SIMPLEFIN_TOKEN=` (and Vaultwarden), then `docker compose up -d firefly-importer`, so the nightly
run doesn't need the one-time setup token. If a later run says the token is already claimed,
this is the fix (or make a new app connection in SimpleFIN and repeat this step).

### 6. Save the mapping where the nightly job finds it
From the computer you downloaded it to (Mac shown; on Windows use `$HOME\Downloads\...`):
```bash
scp ~/Downloads/<downloaded-file>.json mmoxey@nas:/tmp/simplefin.json
```
On the NAS:
```bash
sudo mv /tmp/simplefin.json /opt/appdata/firefly/importer/simplefin.json
sudo chown 33:33 /opt/appdata/firefly/importer/simplefin.json && sudo chmod 640 /opt/appdata/firefly/importer/simplefin.json
sudo /opt/stacks/nas/firefly/sync.sh --dry-run; sudo tail -3 /var/log/firefly-sync.log
sudo /opt/stacks/nas/firefly/sync.sh; sudo tail -20 /var/log/firefly-sync.log    # a real run: should end with "ok"
cat /var/lib/node_exporter/textfile/firefly.prom
```
A second run right after the first should import nothing new (duplicate detection).

### 7. Schedules, probe, alert rule (Beelink)
```bash
cd /opt/stacks && git pull
cd /opt/stacks/ansible
ansible-playbook site.yml --limit nas --check --diff -K
ansible-playbook site.yml --limit nas -K        # adds the firefly-sync and firefly-backup cron jobs

cd /opt/stacks/monitoring
nano prometheus/targets/private.yml             # add the firefly block from private.yml.example, real domain
docker compose restart prometheus               # picks up the new alert rule too
```
Then on the NAS: `sudo /opt/stacks/nas/firefly/backup.sh && sudo ls -la /tank/backups/firefly/`.
And restart Homepage for the new tile: `cd /opt/stacks/nas/media && docker compose restart homepage` (on the NAS).

### 8. Check it's all watched
- Prometheus → *Status → Targets*: `https://money.<your-domain>/health` **up**.
- Prometheus → query `firefly_sync_last_success_timestamp_seconds`: a recent timestamp.
- Homepage → Personal → **Firefly III** tile is green.
- Next morning: `/var/log/firefly-sync.log` has a 02:30 run ending in `ok`.

---

## Restore (from `/tank/backups/firefly/<date>/`)
```bash
cd /opt/stacks/nas/firefly
docker compose stop firefly firefly-importer
B=/tank/backups/firefly/<date>
sudo zcat "$B/db.sql.gz" | docker exec -i firefly-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot'
sudo tar -xzf "$B/files.tar.gz" -C /opt/appdata/firefly
docker compose up -d
```
Needs the same `APP_KEY` as when the backup was made (Vaultwarden).

## Updating
Same as the other stacks: read the changelogs (Firefly III and the Data Importer release notes),
change the pins in `compose.yml`, `docker compose pull && docker compose up -d`, check the
version in Firefly (*Administration*), run `sudo ./sync.sh` once, commit and push.
