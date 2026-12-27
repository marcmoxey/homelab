# Runbook: ServiceDown — Authentik

| | |
|---|---|
| **Alert** | `ServiceDown{service="authentik"}` (severity: warning) |
| **Rule** | `probe_success == 0` for 2m — `monitoring/prometheus/rules/alerts.yml` |
| **Fires when** | The Beelink can't get a healthy answer from `http://100.105.219.6:9000/-/health/ready/` for 2 minutes (server down, or it can't reach its database) |
| **Impact** | Nobody can **log in** through SSO. Apps you're already logged in to keep working until their session ends. Apps with their own login (Jellyfin passwords, API keys) are unaffected |
| **Notified via** | Alertmanager → ntfy-alertmanager → ntfy `homelab-alerts` → phone |
| **Expected detection time** | ~3 min (15s scrape + 2m `for` + 30s `group_wait`) |
| **Does NOT cover** | Only the internet path broken (**`authentik-public`**, see [authentik-public-down.md](authentik-public-down.md)); the worker down (logins work, background jobs don't: check `docker compose ps`); missed backups |

## How the check works

`/-/health/ready/` answers 200 only when the server is up **and** connected to PostgreSQL.

| Piece | Where | Details |
|---|---|---|
| Authentik | NAS, `nas/authentik/compose.yml` + `.env` | `authentik-server`, `authentik-worker`, `authentik-db` |
| Port | `100.105.219.6:9000` | Tailscale only since 2026-12-27; at home use `https://auth.<your-domain>/if/admin/` |
| Data | `/opt/appdata/authentik/` (NVMe) | `postgres/` (live DB), `data/`, `certs/` |
| Backups | `/tank/backups/authentik/<date>/` | `db.sql.gz` + `data.tar.gz` |
| Probe | Beelink, `prometheus.yml` job `blackbox-http` | Label `service: authentik` |

---

## 1. Confirm (1 min)
```bash
curl -s -o /dev/null -w '%{http_code}\n' http://100.105.219.6:9000/-/health/ready/   # 200 = fine
```

## 2. Diagnose
```bash
ssh nas
cd /opt/stacks/nas/authentik          # ALWAYS run docker compose from here
docker compose ps
docker compose logs --tail=100 server
docker compose logs --tail=50 postgresql
df -h /opt/appdata
```

| What you see | Usually means |
|---|---|
| `authentik-db` restarting / unhealthy | Database problem: disk full, permissions, or a wrong `AUTHENTIK_PG_TAG` major version |
| Server log: `connection refused` / `password authentication failed` | DB not up yet, or `PG_PASS` in `.env` changed after first start |
| Server log: base URL / `AUTHENTIK_WEB__BASE_URL` error | `DOMAIN` missing in `.env` (required since 2026.11) |
| Server log: migration error right after an upgrade | Skipped a version, or upgrade interrupted |
| Containers missing entirely | Stack not started after a reboot / someone ran `down` |

## 3. Fix
| Cause | Fix |
|---|---|
| Stopped | `docker compose up -d` |
| DB not healthy yet | `docker compose restart postgresql && sleep 20 && docker compose restart server worker` |
| Disk full | Free space on `/opt/appdata` (see [disk-space-low.md](disk-space-low.md)), then restart |
| Bad upgrade | Put the previous `AUTHENTIK_TAG` back **only if** migrations didn't run; otherwise restore (below) |

**Restore from backup** (last resort, overwrites the database):
```bash
cd /opt/stacks/nas/authentik
docker compose stop server worker
B=$(ls -1dt /tank/backups/authentik/20*/ | head -1); echo "$B"
zcat "$B/db.sql.gz" | docker exec -i authentik-db psql -U authentik -d authentik
docker compose start server worker
```

**Don't:** change `AUTHENTIK_SECRET_KEY` to "fix" something: every MFA device and token becomes unreadable. Don't delete `/opt/appdata/authentik/postgres` to start fresh: that deletes every user.

## 4. Verify (the incident isn't over until all are true)
- [ ] `curl http://100.105.219.6:9000/-/health/ready/` → 200
- [ ] `docker compose ps` → all three running, DB healthy
- [ ] Prometheus → Alerts → `ServiceDown{service="authentik"}` **Inactive**
- [ ] **`[RESOLVED] ServiceDown` arrived on the phone**
- [ ] Log in at `https://auth.<your-domain>/if/admin/` with MFA

## 5. Follow up
- [ ] Real outage or drill? Postmortem in `docs/postmortems/YYYY-MM-DD-<name>.md`
- [ ] Row in the History table below
- [ ] Step missing or wrong? Fix this runbook and commit

## History
| Date | What happened | Detect | Down for | Postmortem |
|---|---|---|---|---|
