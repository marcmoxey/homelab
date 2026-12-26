# Runbook: cloudflare-ddns DOWN (healthchecks.io)

| | |
|---|---|
| **Alert** | healthchecks.io check `cloudflare-ddns` → ntfy: "cloudflare-ddns is DOWN" |
| **Means** | The DDNS container (`nas/ddns`) sent a failure ping, or stopped pinging. It checks every 5 min |
| **Impact** | None while the public records still match the home IP. Only if the home IP changed AND updates keep failing can friends not reach `watch.`, `request.`, `music.`, `auth.` |

## 1. Is anyone affected? (1 min, NAS)

```bash
D=<your-domain>
echo "home IP: $(curl -s https://ipv4.icanhazip.com)"
for h in watch request music auth; do echo "$h -> $(dig +short $h.$D @1.1.1.1)"; done
```

All four match the home IP → nobody is affected; take your time.

## 2. Why did it fail?

```bash
docker logs --since 30m cloudflare-ddns 2>&1 | tail -25
```

| Log says | Cause | Fix |
|---|---|---|
| `IPv4 detection timed out` / `No valid IPv4 addresses were detected` | Slow or failed public-IP lookup (seen 2026-12-23 and 2026-12-26) | Usually nothing: the next run recovers. If it repeats, raise `DETECTION_TIMEOUT` in `compose.yml` (now 15s) |
| `401`, `403`, `Invalid API Token`, `authentication` | Cloudflare token expired, deleted or lost permission | New token: Cloudflare → My Profile → API Tokens, **Zone → DNS → Edit**, this zone only. Put it in `nas/ddns/.env` (never Git/chat), then `docker compose up -d` |
| `timeout` / `5xx` talking to the Cloudflare API | Cloudflare outage | Check cloudflarestatus.com; wait |
| A name you removed (e.g. `invite.`) | Container still runs an old config | `cd /opt/stacks/nas/ddns && docker compose up -d` |
| No new lines at all | Container stopped or hung | `docker compose ps`; `docker compose up -d` |

## 3. Records already wrong and friends can't connect?

Restore access first: Cloudflare dashboard → DNS → edit each A record to the home IP (DNS only, grey cloud). Then fix the cause above; the container takes over again on its next run.

## 4. Verify

- [ ] All four names resolve to the home IP via `@1.1.1.1`
- [ ] Log shows `already up to date` and `Sent a ping to Healthchecks`
- [ ] healthchecks.io shows the check **UP** (ntfy sends "is UP")

## History

| Date | Cause | Friends affected? |
|---|---|---|
| 2026-12-23 | Transient failure, recovered in 4 min | No |
| 2026-12-26 | Cloudflare trace IPv4 detection timed out (5 s default) → raised `DETECTION_TIMEOUT` to 15s | No |
