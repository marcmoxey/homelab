# Postmortem #8: CrowdSec banned a friend (Moonfin's Discover page looked like crawling)

**Date:** 2026-12-18 · **Duration:** ~3 h 10 min locked out (09:48 → 12:58), ~8 min from diagnosis to fix · **Severity:** minor · **Status:** resolved

## Summary

CrowdSec banned a friend's home IP twice within 4 seconds, under `crowdsecurity/http-crawl-non_statics` and `crowdsecurity/http-probing`, for 4 hours each. The trigger was the Moonfin app browsing its Discover pages: 49 requests in 4 s to `/Moonfin/Seerr/Api/…`, all answered 200. Nothing alerted on the ban. I found it about three hours later while chasing my own Moonfin trouble, lifted both bans, and added a scoped whitelist, 1-hour bans and a push message for every ban.

## Impact

- **Who:** one friend (Optimum home connection): `watch.`, `request.`, `music.` and `invite.` all returned 403 for them.
- **Services:** nothing was down. Jellyfin, Caddy and CrowdSec were healthy throughout.
- **Monitoring:** no alert fired, and none could: probes run from inside the network, and nothing watched CrowdSec's decisions.
- **Side effect:** while debugging I pasted Caddy log lines that contained my Jellyfin token (`ApiKey=` in stream URLs, `X-Emby-Token`). The Moonfin for iOS session was deleted to revoke it.

## User comms

| | |
|---|---|
| **Friends affected?** | Yes, one |
| **First notice posted** | None: the friend's lockout was discovered after the fact |
| **Channels** | Not recorded |
| **Time from detection to first notice** | n/a |
| **Resolved notice posted** | Not recorded (fill in if you told them) |

See [user-comms.md](../runbooks/user-comms.md).

## Timeline (ET)

| Time | Event |
|---|---|
| 09:47:57 | Friend opens Moonfin's Discover; 49 requests to `/Moonfin/Seerr/Api/…` in 4 s (all 200) |
| 09:48:01 | Alert 476 `http-crawl-non_statics` and alert 477 `http-probing` → two 4 h bans on the friend's IP |
| 12:48–12:49 | My own Moonfin (iPhone, cellular) drops: WebSocket closes, HTTP/3 aborts (unrelated network churn) |
| 12:50 | "Jellyfin down": container up 3 weeks, `/health` Healthy on LAN and on the public name |
| 12:54 | Realised the "public" check from the NAS stays on the LAN (Pi-hole answers the LAN IP), so it proves nothing about outside access |
| 12:55 | DNS matches the home IP; `cscli decisions list` shows the ban; IP confirmed as a friend's |
| 12:57 | Ban 1 (`http-probing`) deleted by ID |
| 12:58 | Ban 2 (`http-crawl-non_statics`) deleted; "No active decisions" |
| 12:59 | `cscli alerts inspect 476 -d`: Moonfin user agent, `/Moonfin/Seerr/Api/discover/…`, all 200 → false positive |
| 13:01 | Whitelist for `/Moonfin/` and `/Items/*/Images/` on `watch.` loaded |
| 13:29 | CrowdSec crash-looped for ~2 min: `notification:` instead of `notifications:` in `profiles.yaml` |
| 13:39 | ntfy plugin returns 403 → write-only ntfy user `crowdsec` + token added |
| 13:43 | Whitelist and `profiles.yaml` moved into Git as read-only mounts; config verified |
| 13:53 | `cscli notifications reinject 476` → ban message arrives on the phone; end-to-end confirmed |

## Root cause

Moonfin (a Jellyfin plugin plus app) proxies Seerr through Jellyfin at `/Moonfin/Seerr/Api/…`. Its Discover screen loads every row at once, so one person opening it produces dozens of distinct non-static URLs in a few seconds. `http-crawl-non_statics` counts exactly that, and the burst also tipped `http-probing`.

**Contributing factors:**
- **Trigger:** Moonfin's Discover page, a normal action by a normal user.
- The hub's `crowdsecurity/jellyfin-whitelist` covers Jellyfin's own API, not plugin paths under `/Moonfin/`. My earlier whitelists (Seerr's `/api/v1/` 401/403s, Jellyfin attachments) didn't cover it either.
- **No ban alert:** the 2026-12-03 postmortem's action item #4 ("alert when CrowdSec bans an IP that is mine") was still open. A friend's ban is the same blind spot.
- Bans lasted 4 hours, so a false positive cost a whole evening.
- My first "public" check (`curl https://watch.<domain>/health` from the NAS) never left the LAN, which made the outage look like a client problem.

## What went well

- `cscli alerts inspect <id> -d` showed the paths and user agent at once; the false positive was clear in under a minute.
- Unbanning by decision ID worked even when the shell variable for the IP was empty.
- The new notification was tested end to end with `cscli notifications reinject`, without banning anyone.

## What went badly

- ~3 hours with a friend locked out and nothing telling me.
- I pasted raw Caddy logs, which carry Jellyfin tokens in stream URLs.
- I caused a 2-minute CrowdSec outage with a one-letter typo, and the first ntfy attempt failed (403) because the topic needs auth.
- My own iPhone trouble at the same time was a different problem, which slowed finding the real one.

## Lessons

- A health check from inside the network says nothing about outside access when local DNS points the public name at the LAN. Test from outside (cellular), or check the CrowdSec decisions first.
- Whitelist the app's path, scoped to its host, not the person's IP: home IPs change, and paths don't.
- Short bans plus a push message beat perfect detection: a false positive becomes a one-minute fix.
- Logs carry secrets. Filter them before they go anywhere.

## Action items

| # | Action | Type | Status |
|---|---|---|---|
| 1 | `nas/media/crowdsec/moonfin-whitelist.yaml`: `/Moonfin/` and `/Items/*/Images/` on `watch.` only | Prevent | ✅ Done |
| 2 | Every CrowdSec ban → ntfy `homelab-alerts`, with the unban command (`profiles.yaml` + `notifications/ntfy.yaml`); closes 2026-12-03 action #4 | Detect | ✅ Done |
| 3 | Bans 1 h instead of 4 h (`profiles.yaml`, now in Git) | Mitigate | ✅ Done |
| 4 | Revoke the leaked Jellyfin token (Dashboard → Devices → Moonfin for iOS) | Mitigate | ✅ Done |
| 5 | "A friend got banned" steps in `docs/media.md` → CrowdSec | Mitigate | ✅ Done |
| 6 | Caddy log filter that strips `ApiKey` from logged URLs, so logs are safe to share | Prevent | ⬜ To do |
| 7 | An outside-in probe that bypasses Pi-hole (resolver 1.1.1.1, or UptimeRobot on `watch.`) checked before calling anything "up" | Detect | ⬜ To do |

## Links

- CrowdSec config: `nas/media/crowdsec/` · docs: `docs/media.md` → CrowdSec
- Earlier, same failure mode: [2026-12-03-crowdsec-banned-home-ip.md](2026-12-03-crowdsec-banned-home-ip.md)
