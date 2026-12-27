# Postmortem #9: CrowdSec AppSec rollout crash-looped CrowdSec, every public site returned HTTP 500

**Date:** 2026-12-27 · **Duration:** ~3 min (09:33 → 09:36 ET) · **Severity:** major (all friend-facing sites down) · **Status:** resolved

## Summary
Adding CrowdSec's AppSec (WAF) used the `crowdsecurity/appsec-default` config, which needs rules that
weren't installed. CrowdSec exited on start and kept restarting. Caddy's AppSec handler fails closed by
default, so every request to `watch.`, `request.`, `music.` and `auth.` got HTTP 500. Caught by the
rollout's own test, rolled back with `git revert`, then redone the same morning with the right config
and fail-open.

## Impact
- **Who:** everyone outside the house (friends), and me on the public names.
- **Services:** Jellyfin/Moonfin, Seerr, Navidrome and the Authentik login all returned 500. Internal
  apps over LAN/Tailscale were unaffected. Nothing was lost; streams already playing may have stalled.
- **Monitoring:** the outage was found by the rollout test (`curl` → 500) within a minute. Check ntfy
  for whether `ServiceDown` on the public probes fired: at ~3 min it was right at the edge of `for:`.

## User comms
| | |
|---|---|
| **Friends affected?** | Yes, for ~3 minutes on a Sunday morning |
| **First notice posted** | None (fixed before a notice would have gone out) |
| **Channels** | None |
| **Time from detection to first notice** | n/a (detection to fix ~3 min, under the 10 min notice target) |
| **Resolved notice posted** | None needed |

See [user-comms.md](../runbooks/user-comms.md).

## Timeline (ET)
| Time | Event |
|---|---|
| 09:33 | `docker compose up -d crowdsec` with the new AppSec listener; CrowdSec logs `fatal ... unable to load outofband rule crowdsecurity/experimental-*` and starts restart-looping |
| 09:33 | Caddyfile validates; `docker compose restart caddy` puts `appsec` in front of the public sites |
| 09:34 | Rollout test: `/.env` → 500 and `/health` → 500 instead of 403 / 200; `cscli` can't reach the restarting container |
| 09:35 | Cause read from the CrowdSec log; `git revert 77ac1e7` on the Beelink, pushed |
| 09:36 | NAS: pull, CrowdSec up, Caddy restarted, `/health` → 200. **Resolved** |
| 09:36 | `cscli appsec-configs list` shows `crowdsecurity/virtual-patching` exists |
| 09:39 | Second attempt (`1e47933`): CrowdSec `Appsec listening on 0.0.0.0:7422`, Caddyfile valid, then Caddy live: `/health` 200, `/.env` 403 (`vpatch-env-access`), CrowdSec stopped → still 200 |

## Root cause
Two things together:

1. **Wrong AppSec config.** `appsec.yaml` named `crowdsecurity/appsec-default`, which also loads
   `crowdsecurity/experimental-*` out-of-band rules. Only `crowdsecurity/appsec-virtual-patching` was
   installed, so loading the acquisition failed and CrowdSec refused to start at all (not just AppSec).
2. **Fail-closed by default.** The Caddy plugin returns an error (HTTP 500) when the AppSec endpoint is
   unreachable, so a crashed CrowdSec took the public sites down with it.

**Contributing factors:**
- **Trigger:** deploying the AppSec config without checking which rules `appsec-default` expects.
- The rollout steps didn't **gate** Caddy on CrowdSec being healthy: they printed the CrowdSec log (which
  showed `fatal`) and carried on to the Caddy restart in the same paste.
- One paste of all steps made it easy not to stop and read the output between them.

## What went well
- A test was built into the rollout, so the outage was seen in about a minute, not reported by a friend.
- Rollback was one `git revert`; every change was in Git.
- The cause was in one log line; the second attempt was done 3 minutes after recovery, with the safety
  net (fail-open) tested by stopping CrowdSec on purpose.

## What went badly
- Friends could see it (HTTP 500 on everything public) for ~3 minutes.
- The config choice was assumed from docs, not checked against what was installed (`cscli appsec-configs list`).
- The dependency "CrowdSec down = public sites down" wasn't known until it happened.

## Lessons
- A change that puts a new dependency **in the request path** gets a gated rollout: start the
  dependency, prove it's healthy, only then point traffic at it.
- For any inline security control, decide fail-open vs fail-closed deliberately. For a friends' media
  server, availability wins: fail open and alert instead.
- `cscli <type> list` before naming hub items in config.

## Action items
| # | Action | Type | Status |
|---|---|---|---|
| 1 | Use `crowdsecurity/virtual-patching` in `appsec.yaml` | Prevent | ✅ Done (`1e47933`) |
| 2 | `appsec_fail_open` in the Caddyfile; tested by stopping CrowdSec (still 200) | Mitigate | ✅ Done (`1e47933`) |
| 3 | Rollout steps for request-path changes are gated (check, then next step), one block at a time | Prevent | ✅ Done (used for the second attempt) |
| 4 | Alert when the CrowdSec container is down (with fail-open, a dead CrowdSec is now silent: no bans, no WAF) | Detect | ⬜ To do |
| 5 | Watch `cscli metrics show appsec` and `cscli alerts list` for false positives for 2 weeks before adding `appsec-generic-rules` | Verify | ⬜ To do |
