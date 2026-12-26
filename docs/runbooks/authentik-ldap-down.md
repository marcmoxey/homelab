# Runbook: AuthentikLDAPDown

| | |
|---|---|
| **Alert** | `AuthentikLDAPDown` (severity: critical), plus `TargetDown{job="authentik-ldap"}` |
| **Means** | Prometheus can't scrape the LDAP outpost (`authentik-ldap`, metrics on `100.105.219.6:9301`) |
| **Impact** | Jellyfin, Moonfin and TV-app sign-ins fail for every LDAP user. People already signed in keep watching. Seerr sign-in (via Jellyfin) fails too. |
| **Does NOT cover** | Authentik itself down (`ServiceDown{service="authentik"}`, [authentik-down.md](authentik-down.md)) or a wrong bind password in the Jellyfin plugin (outpost up, logins still fail) |

## Check (NAS)

```bash
cd /opt/stacks/nas/authentik          # ALWAYS run docker compose from here
docker compose ps
docker compose logs --tail 50 ldap
curl -s -o /dev/null -w '%{http_code}\n' http://100.105.219.6:9301/metrics   # 200 = outpost up
```

| You see | Fix |
|---|---|
| `authentik-ldap` exited / restarting, log says `403` or token invalid | Token was rotated or the outpost recreated: Admin → Outposts → LDAP outpost → **View deployment info**, put the token in `.env` as `AUTHENTIK_LDAP_TOKEN` (never in chat/Git), then `docker compose up -d ldap` |
| Log: can't reach `authentik-server:9000` | Fix Authentik first ([authentik-down.md](authentik-down.md)), then `docker compose restart ldap` |
| Container running but `:9301` doesn't answer | `docker compose up -d ldap` (re-publishes the port); check Tailscale on the NAS: `tailscale status` |
| Outpost image older than the server after an upgrade | Both use `AUTHENTIK_TAG`: `docker compose pull && docker compose up -d` |
| Up again, but one user still can't log in | Outpost caches users: `docker compose restart ldap`; check they're in `jellyfin-users` |

## Get in while it's broken

The Jellyfin admin `mmoxey` uses the **Default** provider, not LDAP, so it still signs in.

## Done when

- [ ] `curl http://100.105.219.6:9301/metrics` returns 200
- [ ] Prometheus → Alerts → `AuthentikLDAPDown` **Inactive**
- [ ] A test LDAP login in Jellyfin works
