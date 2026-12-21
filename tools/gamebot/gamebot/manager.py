"""The manager: watches game servers, stops idle ones, and serves a small HTTP API for the bot.

Only the manager can reach Docker (through the socket proxy). The bot only
talks to this API, and only games listed in games.toml can be touched.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from aiohttp import web

from .config import Game
from .docker_api import DockerAPI, DockerError
from .queries import QueryError

log = logging.getLogger("gamebot.manager")

# What friends see. asleep = container stopped. starting = running, not answering yet (inside grace).
# online = answering. unknown = running but not answering after grace. missing = no such container.
STATUSES = ("asleep", "starting", "online", "unknown", "stopping", "missing")

PlayerQuery = Callable[[Game], Awaitable[int]]


@dataclass
class GameState:
    status: str = "asleep"
    players: int | None = None
    empty_since: float | None = None
    error: str = ""


@dataclass
class Supervisor:
    games: list[Game]
    docker: DockerAPI
    query: PlayerQuery
    clock: Callable[[], float] = time.time
    state: dict[str, GameState] = field(default_factory=dict)
    starts: Counter = field(default_factory=Counter)
    idle_stops: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)
    last_poll: float = 0.0

    def __post_init__(self) -> None:
        self.by_name = {g.name: g for g in self.games}
        for g in self.games:
            self.state.setdefault(g.name, GameState())
        self._busy: set[str] = set()       # games being started/stopped right now

    async def poll_once(self) -> None:
        for game in self.games:
            if game.name in self._busy:
                continue
            try:
                await self._poll(game)
            except DockerError as e:
                self.errors[game.name] += 1
                self.state[game.name].error = str(e)
                log.warning("%s: %s", game.name, e)
        self.last_poll = self.clock()

    async def _poll(self, game: Game) -> None:
        st = self.state[game.name]
        c = await self.docker.inspect(game.container)
        now = self.clock()
        if not c.exists:
            st.status, st.players, st.empty_since, st.error = "missing", None, None, f"no container {game.container}"
            return
        if not c.running:
            st.status, st.players, st.empty_since, st.error = "asleep", None, None, ""
            return

        booting = c.started_at is not None and now - c.started_at < game.startup_grace_minutes * 60
        try:
            st.players = await self.query(game)
            st.status, st.error = "online", ""
        except QueryError as e:
            st.players, st.error = None, str(e)
            st.status = "starting" if booting else "unknown"

        # Idle clock: no players, or not answering after the boot grace (counts as nobody playing).
        idle_now = st.players == 0 or (st.players is None and not booting)
        if not idle_now:
            st.empty_since = None
            return
        if st.empty_since is None:
            st.empty_since = now
            log.info("%s: empty, idle clock started (%s)", game.name, st.status)
        if game.managed and now - st.empty_since >= game.idle_minutes * 60:
            await self._idle_stop(game)

    async def _idle_stop(self, game: Game) -> None:
        st = self.state[game.name]
        log.info("%s: idle %d min, stopping %s", game.name, game.idle_minutes, game.container)
        self._busy.add(game.name)
        st.status = "stopping"
        try:
            await self.docker.stop(game.container, game.stop_timeout_seconds)
            self.idle_stops[game.name] += 1
            st.status, st.players, st.empty_since = "asleep", None, None
        finally:
            self._busy.discard(game.name)

    async def start(self, name: str, source: str) -> str:
        """Start a game by its games.toml name. Returns 'started', 'already-running' or 'busy'."""
        game = self.by_name.get(name)
        if game is None:
            raise KeyError(name)
        if name in self._busy:
            return "busy"
        self._busy.add(name)
        try:
            started = await self.docker.start(game.container)
        finally:
            self._busy.discard(name)
        st = self.state[name]
        st.empty_since = None
        if started:
            self.starts[(name, source)] += 1
            st.status, st.players, st.error = "starting", None, ""
            log.info("%s: started by %s", name, source)
            return "started"
        return "already-running"

    def snapshot(self) -> list[dict]:
        out = []
        for g in self.games:
            st = self.state[g.name]
            idle_for = int(self.clock() - st.empty_since) if st.empty_since is not None else None
            out.append({
                "name": g.name, "title": g.title, "status": st.status, "players": st.players,
                "join": g.join, "managed": g.managed, "idle_minutes": g.idle_minutes,
                "idle_seconds": idle_for, "error": st.error,
            })
        return out

    def metrics(self) -> str:
        lines = [
            "# HELP gamebot_status 1 for the game's current status (asleep, starting, online, unknown, stopping, missing).",
            "# TYPE gamebot_status gauge",
        ]
        for g in self.games:
            for s in STATUSES:
                lines.append(f'gamebot_status{{game="{g.name}",status="{s}"}} {int(self.state[g.name].status == s)}')
        lines += ["# HELP gamebot_players Players online (absent when unknown).", "# TYPE gamebot_players gauge"]
        for g in self.games:
            p = self.state[g.name].players
            if p is not None:
                lines.append(f'gamebot_players{{game="{g.name}"}} {p}')
        lines += ["# HELP gamebot_starts_total Starts requested through gamebot.", "# TYPE gamebot_starts_total counter"]
        for (name, source), n in sorted(self.starts.items()):
            lines.append(f'gamebot_starts_total{{game="{name}",source="{source}"}} {n}')
        lines += ["# HELP gamebot_idle_stops_total Containers stopped for being idle.",
                  "# TYPE gamebot_idle_stops_total counter"]
        for g in self.games:
            lines.append(f'gamebot_idle_stops_total{{game="{g.name}"}} {self.idle_stops[g.name]}')
        lines += ["# HELP gamebot_docker_errors_total Docker API errors.", "# TYPE gamebot_docker_errors_total counter"]
        for g in self.games:
            lines.append(f'gamebot_docker_errors_total{{game="{g.name}"}} {self.errors[g.name]}')
        lines += ["# HELP gamebot_last_poll_timestamp_seconds Unix time of the last finished poll.",
                  "# TYPE gamebot_last_poll_timestamp_seconds gauge",
                  f"gamebot_last_poll_timestamp_seconds {self.last_poll:.0f}"]
        return "\n".join(lines) + "\n"


async def run_loop(sup: Supervisor, interval: float) -> None:
    while True:
        try:
            await sup.poll_once()
        except Exception:                      # never let one bad pass kill the loop
            log.exception("poll failed")
        await asyncio.sleep(interval)


def make_app(sup: Supervisor, token: str, interval: float) -> web.Application:
    @web.middleware
    async def auth(request: web.Request, handler):
        if request.path.startswith("/servers"):
            given = request.headers.get("Authorization", "")
            if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
                return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    async def healthz(_: web.Request) -> web.Response:
        fresh = sup.clock() - sup.last_poll < 3 * interval + 30
        return web.json_response({"ok": fresh}, status=200 if fresh else 503)

    async def metrics(_: web.Request) -> web.Response:
        return web.Response(text=sup.metrics(), content_type="text/plain")

    async def servers(_: web.Request) -> web.Response:
        return web.json_response(sup.snapshot())

    async def one(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        for s in sup.snapshot():
            if s["name"] == name:
                return web.json_response(s)
        return web.json_response({"error": "unknown game"}, status=404)

    async def start(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        source = request.query.get("source", "api")[:32]
        try:
            result = await sup.start(name, source)
        except KeyError:
            return web.json_response({"error": "unknown game"}, status=404)
        except DockerError as e:
            log.warning("start %s failed: %s", name, e)
            return web.json_response({"error": "docker error, check gamebot logs"}, status=502)
        return web.json_response({"result": result})

    app = web.Application(middlewares=[auth])
    app.add_routes([
        web.get("/healthz", healthz),
        web.get("/metrics", metrics),
        web.get("/servers", servers),
        web.get("/servers/{name}", one),
        web.post("/servers/{name}/start", start),
    ])
    return app
