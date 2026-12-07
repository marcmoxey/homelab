# Postmortem #7: Pi-hole host powered off -> home-wide DNS outage and misleading alerts

**Date:** 2026-12-07 · **Duration:** ~1 h (alerts to recovery; exact start: see Prometheus) · **Severity:** major (all internet access for Tailscale devices) · **Status:** resolved

## Summary
The Raspberry Pi running Pi-hole (the only DNS server, and the Tailscale exit node) was powered off. Every device using Tailscale DNS, including the monitoring box, lost name resolution. Monitoring fired `ServiceDown` for Jellyfin, Seerr and Minecraft, which were all healthy; only the probes that resolve hostnames failed. My phone (using the Pi as exit node) and PC (Tailscale DNS) had no internet until Tailscale was turned off.

## Impact
- **Who:** every device with Tailscale on (PC, phone, NAS, Beelink); devices on plain LAN DHCP fell back to a public resolver.
- **Services:** none were actually down. Friends outside were unaffected.
- **Monitoring:** three false `ServiceDown` alerts pointed at the wrong layer; nothing alerted on DNS itself.

## Timeline (ET)
| Time | Event |
|---|---|
| ~00:45 | `ServiceDown` for Jellyfin, Seerr, Minecraft (public-hostname probes) |
| 00:53 | Noticed; "everything is down" |
| 00:56 | Can't reach any website, including ones unrelated to the homelab -> not a homelab problem |
| 00:57 | Turning Tailscale off restores browsing -> Tailscale DNS / exit-node path suspected |
| 00:58 | Pi found powered off; powered on; services recover |
| 01:02-01:34 | Secondary Pi-hole built on the Beelink, nebula-sync from the Pi, router DHCP + Tailscale DNS updated to both, failover tested (Pi stopped, resolution continued) |

## Root cause
A single DNS server with no redundancy and no monitoring. When its host lost power, every client configured to use only it (Tailscale "override local DNS" with one nameserver, and devices using it as exit node) lost name resolution.

**Contributing factors:**
- **Trigger:** the Pi's power cord had worked loose (found unplugged). The public IP also changed overnight, most likely an unrelated router/ONT restart. The Pi was also on Wi-Fi.
- Router DHCP handed out a public resolver as secondary: devices sometimes bypassed Pi-hole (ads, and local records skipped -> hairpin traffic that CrowdSec could ban).
- Phone used the Pi as exit node while at home.
- Servers accepted Tailscale DNS, so monitoring depended on the thing it should detect.
- Stale SSH host key for the Pi slowed recovery (verified via Tailscale before trusting).

## What went well
- "Can I reach unrelated sites?" quickly moved the investigation off the homelab.
- Toggling Tailscale isolated the dependency in one step.
- Host-key mismatch was verified through an authenticated channel (Tailscale) instead of blindly accepted.
- Redundancy was built and failover tested the same night.

## What went badly
- Alerts named the symptoms (3 services), not the cause (DNS).
- No one had logged into the Pi in ~5 months; it was out of date.

## Lessons
- Monitor the dependency, not just the services on top of it.
- Infrastructure that everything depends on (DNS) needs redundancy and its own alert.
- Monitoring must not share fate with what it monitors.

## Action items
| # | Action | Type | Status |
|---|---|---|---|
| 1 | Secondary Pi-hole on the Beelink + nebula-sync | Prevent | ✅ Done |
| 2 | Router DHCP and Tailscale DNS hand out both Pi-holes (no public secondary) | Prevent | ✅ Done |
| 3 | Failover test (stop primary, resolution continues) | Verify | ✅ Done |
| 4 | Servers: `tailscale set --accept-dns=false` | Prevent | ✅ Done |
| 5 | Blackbox DNS probes + `PiholeDown` / `AllDNSDown` alerts + runbook | Detect | ✅ Done |
| 6 | Update the Pi (OS, Pi-hole, Tailscale) | Prevent | ✅ Done |
| 7 | Pi on Ethernet (update DHCP reservation to the new MAC) | Prevent | ✅ To do |
| 8 | Secure the Pi's power cable (snug PSU, strain relief); UPS not needed for this cause | Prevent | ⬜ To do |
| 11 | Router and ONT on the UPS (separate: overnight IP change) | Prevent | ⬜ To do |
| 9 | No exit node while at home | Prevent | ✅ Done |
| 10 | Ansible role for the Beelink DNS setup (resolved stub off, Pi-hole stack) | Prevent | ✅ To do |

## Links
- Runbook: `docs/runbooks/pihole-down.md`
- Secondary Pi-hole: `monitoring/pihole/compose.yml`
