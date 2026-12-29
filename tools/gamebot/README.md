# gamebot

Friends start game servers from Discord; idle servers stop themselves to free RAM.
The bot is based on discord.py's `examples/app_commands/basic.py`; the Minecraft ping follows the
[Server List Ping](https://minecraft.wiki/w/Java_Edition_protocol/Data_types) data types.

```
Discord ──► bot ──(Bearer token)──► manager ──► socket-proxy ──► Docker   (inspect / start / stop only)
  /ping /status                           │
  /start <game>                           └──► game servers: player counts (Minecraft ping, Steam A2S, Palworld REST)
```

| Piece | Does | Can reach |
|---|---|---|
| **bot** | Slash commands `/ping`, `/status`, `/start <game>` | Discord (outbound), manager API |
| **manager** | Polls each game every 60 s; stops `managed` games after `idle_minutes` with 0 players; HTTP API + `/metrics` | socket-proxy, game ports |
| **socket-proxy** | Lets the manager inspect, start and stop containers, nothing else (`POST=0`) | Docker socket |

Only containers listed in `nas/gameservers/gamebot/games.toml` can be started or stopped.

## Rules it follows

- **Idle** = 0 players, or not answering after `startup_grace_minutes` (a hung server counts as nobody playing).
- A fresh boot that doesn't answer yet is **starting**, never idle.
- `managed = false` games are never stopped by gamebot (Prominence II: mc-router already does it).
- Stops use `docker stop -t stop_timeout_seconds` so the game can save.
- `/start` needs the Discord role in `DISCORD_ROLE_ID`, works only in your server, and has a 60 s per-user cooldown.
- When a server finishes starting, the "✅ is up!" message pings `@everyone` (`READY_MENTION` in compose: `everyone`, `role` = only the gamer role, or `none`). No other message pings anyone. The bot needs **Mention @everyone, @here, and All Roles** in that channel, or Discord shows the text without notifying.

## Setup (once)

1. **Discord app**: <https://discord.com/developers/applications> → *New Application* (e.g. "Homelab Games") → *Bot* → *Reset Token* → copy into `.env` as `DISCORD_TOKEN`. Leave all *Privileged Gateway Intents* off; it doesn't need them.
2. **Invite it**: *OAuth2* → *URL Generator* → scopes `bot` + `applications.commands`, bot permission `Send Messages` → open the URL, pick your server.
3. **IDs**: Discord *Settings → Advanced → Developer Mode* on. Right-click the server → *Copy Server ID* → `DISCORD_GUILD_ID`. Create a role (e.g. "Gamers"), give it to friends, right-click it → *Copy Role ID* → `DISCORD_ROLE_ID`.
4. **Token between bot and manager**: `openssl rand -hex 32` → `GAMEBOT_TOKEN`. Also set `MC_JOIN` (the address friends type).
5. Deploy:
   ```bash
   cd /opt/stacks/nas/gameservers/gamebot
   cp .env.example .env && chmod 600 .env && nano .env
   docker compose build
   docker compose run --rm manager check      # validates games.toml with your .env
   docker compose up -d
   docker compose logs -f bot                 # "synced 3 command(s) to guild ..."
   ```

## Add a game

1. Run the game in its own compose file with a `container_name`, a `mem_limit`, and `stop_grace_period` ≥ `stop_timeout_seconds`.
2. Add a `[[game]]` block to `games.toml` (examples for Palworld and Valheim are at the bottom).
3. `docker compose run --rm manager check`, then `docker compose restart manager`.
4. Add the game's world folder to backups, and a probe + runbook if friends rely on it.

## Troubleshooting

| Symptom | Check |
|---|---|
| Commands don't show in Discord | `docker compose logs bot`; bot invited with `applications.commands`? Right `DISCORD_GUILD_ID`? |
| "You need the gamer role" | Role ID in `.env` matches the role the friend has |
| `/status` says it can't reach the manager | `docker compose ps` (manager healthy?), `curl -s http://100.105.219.6:9151/healthz` |
| Game stuck on `starting` / `unknown` | `docker logs <game>`; is the query port right in `games.toml`? Palworld needs its REST API enabled |
| `docker error` on start | `docker compose logs manager socket-proxy`; container name in `games.toml` exists? |
| Server stopped while people played | `docker compose logs manager | grep idle`; did the query report 0 (wrong port answers something else)? |

Metrics: `gamebot_status{game,status}`, `gamebot_players{game}`, `gamebot_starts_total`, `gamebot_idle_stops_total`, `gamebot_docker_errors_total`, `gamebot_last_poll_timestamp_seconds`. Prometheus job `gamebot` (Beelink); `TargetDown` fires if it disappears.

## Develop

```bash
cd tools/gamebot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
python -m gamebot          # runs the bot locally with .env
```
