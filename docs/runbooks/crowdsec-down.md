# Runbook: CrowdSecDown

| | |
|---|---|
| **Alert** | `CrowdSecDown` (severity: warning), from cAdvisor on the NAS |
| **Means** | The `crowdsec` container is gone, stopped for 2+ min, or restarted more than twice in 10 min |
| **Impact** | Public sites **stay up** (Caddy's AppSec handler fails open since postmortem #9), but nothing is protected: no new bans, the WAF is skipped, the community blocklist isn't refreshed |
| **Urgency** | Same day. Not a friend-facing outage, but don't leave the edge unprotected overnight |

## 1. Confirm (NAS)

```bash
cd /opt/stacks/nas/media
docker compose ps crowdsec                        # Up / Restarting / Exited?
docker logs --tail 30 crowdsec 2>&1 | grep -i -E 'fatal|error' | tail -5
```

## 2. Fix

| Log says | Cause | Fix |
|---|---|---|
| `fatal ... while loading acquisition config ... appsec` | A rule or appsec-config named in `crowdsec/appsec.yaml` isn't installed | `docker exec crowdsec cscli appsec-configs list` (once it's up) and use a listed name; or remove the appsec mount and revert |
| `fatal ... collection` / hub errors | A collection in `COLLECTIONS=` failed to install (hub unreachable or renamed) | Check the name on the CrowdSec hub; `docker compose up -d crowdsec` again |
| Database / disk errors | `/opt/appdata/media/crowdsec/data` full or damaged | `df -h /opt/appdata`; restore the folder from restic if damaged |
| No errors, container `Exited` | Stopped by hand or by a failed update | `docker compose up -d crowdsec` |
| Started after a config change you just made | That change | `git revert` it on the Beelink, `git pull` here, `docker compose up -d crowdsec` |

Caddy does **not** need a restart: the bouncer reconnects by itself once CrowdSec is back.

## 3. Verify

```bash
docker compose ps crowdsec                                   # Up, and stays up for 2 min
D=<your-domain>
curl -s -o /dev/null -w '%{http_code}\n' https://watch.$D/.env   # 403 = WAF back
docker exec crowdsec cscli bouncers list                     # caddy-bouncer, recent "Last API pull"
```

- [ ] `CrowdSecDown` resolved in Alertmanager
- [ ] `/.env` returns 403 again

## History

| Date | Cause |
|---|---|
| 2026-12-27 | AppSec rollout named `appsec-default` (needs `experimental-*` rules) → crash loop; before fail-open this was a full public outage. [Postmortem #9](../postmortems/2026-12-27-appsec-crowdsec-crashloop.md) |
