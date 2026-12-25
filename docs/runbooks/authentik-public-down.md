# authentik-public down

`https://auth.<your-domain>/-/health/live/` failed from the Beelink for 2 minutes.

1. Is **authentik** (LAN probe) also down? Then fix that first: [authentik-down.md](authentik-down.md).
2. Are the other public names (`watch`, `request`) down too? Then it's Caddy, DNS or the router: [caddy-down.md](caddy-down.md).
3. Only `auth` broken:
   ```bash
   ssh nas
   cd /opt/stacks/nas/media
   docker compose logs --tail=50 caddy | grep -i auth     # certificate or upstream errors (don't paste the raw log: it has Jellyfin tokens)
   docker exec caddy wget -qO- http://authentik-server:9000/-/health/live/ && echo UP   # Caddy can reach Authentik?
   docker network inspect media_default | grep authentik-server   # server still attached to the media network?
   dig +short auth.<your-domain> @1.1.1.1                         # public A record present (DDNS)?
   ```
   | Result | Fix |
   |---|---|
   | Caddy can't reach `authentik-server` | `cd /opt/stacks/nas/authentik && docker compose up -d` (re-attaches the network) |
   | No public A record | Check `nas/ddns/compose.yml` lists `auth.${DOMAIN}`; `docker compose up -d` there |
   | Certificate error in Caddy log | See the certificate section of [caddy-down.md](caddy-down.md) |
