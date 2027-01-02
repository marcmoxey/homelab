# Runbook: ServiceDown (service=firefly)

| | |
|---|---|
| **Alert** | `ServiceDown` with `service="firefly"` (severity: warning) |
| **Rule** | `probe_success{job!="blackbox-dns"} == 0` for 2m — `monitoring/prometheus/rules/alerts.yml` |
| **Fires when** | The Beelink can't load `https://money.<your-domain>/health` through Caddy for 2 minutes |
| **Impact** | Only you: the finance app is unavailable. Nothing is lost; the next sync catches up (SimpleFIN keeps ~90 days) |
| **Notified via** | Alertmanager → ntfy-alertmanager → ntfy `homelab-alerts` → phone |
| **Expected detection time** | ~3 min (15s scrape + 2m `for` + 30s `group_wait`) |
| **Does NOT cover** | The nightly bank sync failing while the site is up (**FireflySyncStale**); Caddy down (many ServiceDown at once, see [caddy-down.md](caddy-down.md)); a missed backup |

## How the check works
The blackbox exporter on the Beelink resolves `money.<your-domain>` through Pi-hole to the NAS, goes through Caddy's internal wildcard site, and loads Firefly's `/health` page.

| Piece | Where | Details |
|---|---|---|
| Firefly III | NAS, `nas/firefly/compose.yml` | Container `firefly`, `firefly:8080` on the media network, no host port |
| Database | same file | Container `firefly-db` (MariaDB 11.8), default network only |
| Caddy route | `nas/media/caddy/Caddyfile` | `@money` → `firefly:8080` |
| Probe | Beelink, `prometheus/targets/private.yml` (git-ignored) | module `http_2xx`, job `blackbox-http` |
| Setup and restore | `docs/firefly.md` | |

---

## 1. Confirm (1 min)
```bash
# Beelink
curl -s "http://localhost:9115/probe?target=https://money.<your-domain>/health&module=http_2xx&debug=true" | tail -20
# NAS
hostname
cd /opt/stacks/nas/firefly && docker compose ps
docker exec caddy wget -qO- http://firefly:8080/health; echo
```
`OK` from the last command = Firefly is fine and the problem is Caddy, DNS or the network.

## 2. Diagnose
```bash
cd /opt/stacks/nas/firefly
docker compose logs --tail=50 firefly
docker compose logs --tail=50 firefly-db
df -h /opt/appdata
```

| What you see | Usually means |
|---|---|
| `firefly-db` not healthy | Disk full, corrupted files, or wrong DB password in `.env` |
| `SQLSTATE` / connection refused in `firefly` logs | Firefly is up but can't reach the database |
| "The MAC is invalid" / key errors | `APP_KEY` missing or changed (must be exactly 32 characters) |
| `/health` works from Caddy, probe fails | Pi-hole record for `money.` missing, or a Caddy route/cert problem |
| Other apps down too | Not Firefly: see [caddy-down.md](caddy-down.md) or [target-down.md](target-down.md) |

## 3. Fix
| Cause | Fix |
|---|---|
| Container stopped | `docker compose up -d` (in `nas/firefly`) |
| DB not healthy | `docker compose restart firefly-db`, watch logs; disk full → free space on `/opt/appdata` |
| Bad `.env` | Restore the values from Vaultwarden, `docker compose up -d` |
| DNS | Pi → Local DNS Records → `money.<your-domain>` → `192.168.0.231`; Beelink: `docker restart nebula-sync` |
| Broken after an update | Put the previous pin back in `compose.yml`, `docker compose up -d`; if the DB migrated, restore the last backup (`docs/firefly.md` → Restore) |

**Don't:** give Firefly a host port or a public Caddy route to "test from outside". This is financial data: internal only.

## 4. Verify
- [ ] `docker exec caddy wget -qO- http://firefly:8080/health` prints `OK`
- [ ] `https://money.<your-domain>` logs in (with 2FA)
- [ ] Prometheus → Alerts → `ServiceDown` for firefly **Inactive**
- [ ] **`[RESOLVED] ServiceDown` arrived on the phone**

## 5. Follow up
- [ ] Real outage or drill? Postmortem in `docs/postmortems/YYYY-MM-DD-<name>.md`
- [ ] Row in the History table below + the brag doc's Incidents table
- [ ] Step missing or wrong? Fix this runbook and commit

## History
| Date | What happened | Detect | Down for | Postmortem |
|---|---|---|---|---|
