# Runbook: Pi-hole down (PiholeDown / AllDNSDown)

**Alerts:** `PiholeDown` (one Pi-hole failing) · `AllDNSDown` (both failing; home DNS out)
**Setup:** Primary = Raspberry Pi (bare metal). Secondary = Beelink (Docker), synced hourly from the Pi by nebula-sync. Router DHCP and Tailscale DNS hand out both.

> **Who's affected?** `PiholeDown` alone: nobody (the other Pi-hole answers). `AllDNSDown`: everyone **at home** loses internet, including the TVs; friends outside are unaffected. Tell the household by **text**: a Moonbase message can't reach devices that have no DNS. See [user-comms.md](user-comms.md).

## 1. Which one, and what kind of failure?
Check the `service` label on the alert, then test both:

    dig +short google.com @<pi-ip>
    dig +short google.com @<beelink-ip>
    dig +short watch.<your-domain> @<pi-ip>
    dig +short watch.<your-domain> @<beelink-ip>

- No answer at all -> the Pi-hole (or its host) is down: step 2
- Answers google.com but local record wrong/missing -> sync problem: step 3

## 2. Pi-hole not answering
**Pi:**

    ping -c2 <pi-ip>                         # host up?
    ssh <user>@<pi-ip> 'uptime; df -h /; systemctl status pihole-FTL --no-pager | head -5'
    sudo systemctl restart pihole-FTL

Host down -> check power (it was found switched off once; see postmortem #7) and the SD card.

**Beelink:**

    docker ps | grep -E 'pihole|nebula'
    docker logs pihole --tail 30
    cd /opt/stacks/monitoring/pihole && docker compose up -d

## 3. Local records missing on the Beelink (sync broken)

    docker logs nebula-sync --tail 20

- `context deadline exceeded` on the replica -> REPLICAS must use `http://pihole:80` (container name), not the host IP
- `400` on `/api/config` -> a setting is forced with `FTLCONF_` env on the replica; only the web password should be forced
- Auth errors -> passwords in `.env`; Pi with 2FA needs an app password

## 4. Both down (AllDNSDown)
Devices lose internet. Fix whichever is quicker (usually the Beelink: `docker compose up -d`). Stop-gap on one device: set its DNS to 1.1.1.1 temporarily.

## 5. Follow up
- [ ] `AllDNSDown`? Text the household when it's back; postmortem with a User comms section
- [ ] Row in the brag doc's Incidents table

## Notes
- Servers (NAS, Beelink) use `tailscale set --accept-dns=false` so they don't depend on Tailscale DNS.
- Don't use an exit node at home; it routes all traffic through the Pi.
