# Postmortem #5: CrowdSec banned the home IP (subtitle fonts looked like crawling)

**Date:** 2026-12-03 · **Duration:** ~7 min · **Severity:** minor · **Status:** resolved

## Summary

CrowdSec banned my own home public IP with the scenario `crowdsecurity/http-crawl-non_statics`. Every device at home that reaches the sites through their public hostnames got **403 Forbidden** from Caddy. The trigger was the Jellyfin web player downloading an anime episode's embedded subtitle fonts: 135 requests to different URLs in about a minute.

## Impact

- **Who:** everyone at home using `watch.`, `request.`, `music.` or `invite.` by their public names (traffic hairpins through the router, so it arrives from the home public IP).
- **Not affected:** friends outside (different IPs), and anything using LAN/Tailscale addresses directly.
- **Risk beyond this incident:** any friend watching subtitled anime in a browser would have been banned the same way.

## Timeline (all times ET)

| Time | Event |
|---|---|
| 20:56 | Anime episode with styled subtitles started in Firefox on the home PC; the player requests `/Videos/<id>/<id>/Attachments/109`, `/110`, `/111` … |
| 20:57 | CrowdSec alert 233: 135 events, `http-crawl-non_statics` → 4 h ban on the home public IP |
| ~21:00 | Jellyfin returns 403 at home |
| 21:03 | `cscli decisions list` shows the ban; `cscli alerts inspect 233 -d` shows the Attachments URLs → false positive identified |
| 21:03 | Ban removed: `cscli decisions delete --ip <home-ip>` |
| 21:05 | Whitelist parser written for Jellyfin attachment and subtitle paths |
| later | Whitelist mounted into the container and confirmed loaded |

## Root cause

Anime releases with `.ass` subtitles embed dozens to hundreds of font files in the `.mkv`. The Jellyfin **web** player fetches each font as a separate request (`/Videos/…/Attachments/N`) in a burst. To CrowdSec that is "one IP requesting many different non-static pages quickly", which is what a crawler does.

**Contributing factors:**
- Home traffic to the public hostnames hairpins through the router and arrives from the **public** IP, so the existing LAN whitelist (`marc/home-whitelist`) didn't apply.
- The installed `crowdsecurity/jellyfin-whitelist` doesn't cover the `/Attachments/` paths.

## What went well

- `cscli alerts inspect -d` showed the exact URLs and user agent, which made the cause obvious within minutes.
- CrowdSec kept working normally throughout (a real scanner was banned the next morning).

## What went badly

- **No alert:** found by hitting the 403, not by monitoring. Nothing tells me when CrowdSec bans one of *my* IPs.

## Action items

| # | Action | Type | Status |
|---|---|---|---|
| 1 | Whitelist parser `marc/jellyfin-attachments-whitelist` for `^/Videos/[^/]+/[^/]+/(Attachments\|Subtitles)/` (`nas/media/crowdsec/`) | Prevent | ✅ Done |
| 2 | Pi-hole local DNS records for the public hostnames → NAS LAN IP, so home traffic arrives from LAN addresses | Prevent | ✅ Done |
| 3 | Keep UptimeRobot on every public hostname, since home probes now resolve locally | Detect | ✅ Done |
| 4 | Alert when CrowdSec bans an IP that is mine (home IP, Tailscale range) | Detect | ✅ Done 2026-12-18: every ban goes to ntfy ([postmortem #8](2026-12-18-crowdsec-banned-friend.md)) |

## Links

- CrowdSec config: `nas/media/crowdsec/`
- Runbook: `docs/runbooks/media-down.md`
