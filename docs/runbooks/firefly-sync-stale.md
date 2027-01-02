# Runbook: FireflySyncStale

| | |
|---|---|
| **Alert** | `FireflySyncStale` (severity: warning) |
| **Rule** | last successful sync older than 36h, **or** last run's exit code ≠ 0, for 30m — `monitoring/prometheus/rules/alerts.yml` |
| **Fires when** | The 02:30 SimpleFIN → Firefly import failed, or hasn't run (cron, script or NAS problem) |
| **Impact** | New bank transactions stop showing in Firefly. Nothing is lost while SimpleFIN still has them (~90 days); the next good run catches up |
| **Notified via** | Alertmanager → ntfy-alertmanager → ntfy `homelab-alerts` → phone |
| **Expected detection time** | A failed run: ~30 min after 02:30. A run that never happens: ~36h after the last good one |
| **Does NOT cover** | Firefly's website being down (**ServiceDown** `service=firefly`); a bank that SimpleFIN itself stopped reading (the import "succeeds" with nothing new: check SimpleFIN Bridge for connection errors); wrong categories |

## How the check works
`nas/firefly/sync.sh` (root cron 02:30) runs the importer with `/opt/appdata/firefly/importer/simplefin.json`, then writes `/var/lib/node_exporter/textfile/firefly.prom`: last run time, last success time, exit code. node_exporter on the NAS exposes it; Prometheus on the Beelink alerts on it.

| Piece | Where | Details |
|---|---|---|
| Script | NAS, `nas/firefly/sync.sh` | Log `/var/log/firefly-sync.log` |
| Cron | Ansible `roles/nas/tasks/main.yml`, `firefly-sync` | root, 02:30 |
| Mapping | `/opt/appdata/firefly/importer/simplefin.json` | Not in Git |
| Tokens | `nas/firefly/.env` | `FIREFLY_III_ACCESS_TOKEN`, `SIMPLEFIN_TOKEN` (copies in Vaultwarden) |
| Metrics | `firefly_sync_last_success_timestamp_seconds`, `firefly_sync_last_exit_code` | via the node_exporter textfile collector |

---

## 1. Confirm (1 min)
```bash
hostname                                          # nas
sudo tail -40 /var/log/firefly-sync.log
cat /var/lib/node_exporter/textfile/firefly.prom
sudo crontab -l | grep -A1 firefly-sync
```

## 2. Diagnose
| What the log says | Usually means |
|---|---|
| `container ... is not running` | The stack is down → [firefly-down.md](firefly-down.md) |
| `simplefin.json is missing` | Mapping file gone or never copied (`docs/firefly.md`, step 6) |
| 401 / "Unauthenticated" talking to Firefly | `FIREFLY_III_ACCESS_TOKEN` expired or revoked: make a new one (step 4) |
| 403 / "claimed" / "invalid token" from SimpleFIN | Setup token used up, or the access was revoked in SimpleFIN: step 5 again, then put the access URL in `.env` |
| Timeouts / 5xx from SimpleFIN | SimpleFIN or the bank is having problems: wait for the next night, check SimpleFIN Bridge |
| No log line at 02:30 at all | Cron missing (rerun Ansible) or the NAS was off |
| `Failed to create account ... already in use` | The config was downloaded from a screen that still listed "New accounts to create". Redo step 5 mapping every account to the **existing** one, download again, replace `simplefin.json` |
| Account not found | An account was renamed/deleted in Firefly: redo the mapping (step 5) and replace `simplefin.json` |

## 3. Fix
Fix the cause from the table, then run it by hand:
```bash
sudo /opt/stacks/nas/firefly/sync.sh; sudo tail -20 /var/log/firefly-sync.log
```
After changing `.env`: `cd /opt/stacks/nas/firefly && docker compose up -d firefly-importer` first.

**Don't:** paste a SimpleFIN token or access URL into chat, a ticket or Git to "debug" it. Whoever has it can read your bank data. If one leaks, revoke it in SimpleFIN Bridge and make a new one.

## 4. Verify
- [ ] Log ends with `ok`; `firefly_sync_last_exit_code 0` in `firefly.prom`
- [ ] Yesterday's transactions are in Firefly
- [ ] Prometheus → Alerts → `FireflySyncStale` **Inactive**
- [ ] **`[RESOLVED] FireflySyncStale` arrived on the phone**

## 5. Follow up
- [ ] Row in the History table below
- [ ] Step missing or wrong? Fix this runbook and commit

## History
| Date | What happened | Detect | Down for | Postmortem |
|---|---|---|---|---|
