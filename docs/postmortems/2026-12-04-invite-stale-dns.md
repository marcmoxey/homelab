# Postmortem #6: `invite.` unreachable after an ISP IP change (DDNS config never applied)

**Date:** 2026-12-04 · **Duration:** a few hours overnight (exact start: see Prometheus) · **Severity:** minor · **Status:** resolved

## Summary

The ISP assigned a new public IP overnight. DDNS updated `watch.`, `request.` and `music.` to the new address, but **not** `invite.`, which kept pointing at the old IP. Friend invite links timed out from the internet until the DDNS container was recreated with the correct domain list.

## Impact

- **Who:** anyone opening an invite link (`invite.<your-domain>`) from outside.
- **Not affected:** Jellyfin, Seerr and Navidrome, and every existing user. Only new sign-ups were blocked.

## Timeline (all times ET)

| Time | Event |
|---|---|
| 2026-11-26 | `invite` added to `DOMAINS` in `nas/ddns/compose.yml` and committed. **Container not recreated**, so the running DDNS kept the old list. The Cloudflare record for `invite` had been created by hand, so everything worked |
| overnight | ISP reassigns the public IP (likely a router/ONT reboot or ISP maintenance) |
| overnight | DDNS updates the 3 names it manages; `invite` stays on the old IP |
| ~05:00 | `ServiceDown{service="wizarr-public"}` fires; UptimeRobot red |
| 05:12 | Wizarr healthy, Caddy → Wizarr OK, so the problem is outside the NAS |
| 05:14 | `curl -v` to `invite.` times out on the **old** IP; `watch.` connects on the **new** IP |
| 05:15 | `docker inspect` shows the running DDNS `DOMAINS` without `invite` |
| 05:16 | `docker compose up -d` in `nas/ddns` → "Updated an outdated A record for invite" |
| ~05:20 | `[RESOLVED]` received; UptimeRobot green |

## Root cause

A configuration change was **committed but never applied**. Editing `compose.yml` does nothing until `docker compose up -d` recreates the container, so Git and the running system differed for 8 days. The gap was invisible because the manually created DNS record happened to be correct until the IP changed.

## What went well

- Inside **and** outside monitoring both caught it: the Beelink's public-path probe and UptimeRobot.
- The runbook's order (container → Caddy → full path) ruled out Wizarr in two commands.
- Comparing `curl -v` for a working and a broken hostname showed the two different IPs immediately.
- The DDNS logs confirmed the fix ("Updated an outdated A record").

## What went badly

- The change from Nov 26 had no "is it running?" check.
- The healthchecks.io DDNS heartbeat stayed green: it proves DDNS is **running**, not that it manages **every** record.

## Lessons

- **Committed ≠ deployed.** After every compose edit: `docker compose up -d`, then confirm the change is live (`docker inspect`, logs).
- Probes that resolve through public DNS catch outside-path problems. If home DNS is made local (Pi-hole), UptimeRobot must cover every public name.

## Action items

| # | Action | Type | Status |
|---|---|---|---|
| 1 | Recreate DDNS with `invite` in `DOMAINS` | Mitigate | ✅ Done |
| 2 | Cheatsheet "new public site" checklist: confirm the name is in the **running** container's `DOMAINS` | Prevent | ⬜ To do |
| 3 | UptimeRobot monitor for every public hostname | Detect | ✅ Done |
| 4 | Drift check: a weekly job that runs `docker compose up -d --dry-run` per stack and reports any container that would be recreated | Detect | ⬜ To do |
| 5 | Router and ONT on the UPS, to reduce reboots and IP changes | Prevent | ⬜ To do |

## Links

- DDNS: `nas/ddns/compose.yml`
- Runbook: `docs/runbooks/wizarr-public-down.md`
