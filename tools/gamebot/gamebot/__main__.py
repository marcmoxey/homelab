"""python -m gamebot [bot | manager | check]  (no argument = bot)"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

from . import __version__
from .config import ConfigError, load

try:                                    # local dev: read .env; in Docker the variables come from compose
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

log = logging.getLogger("gamebot")


def need(name: str, min_len: int = 1) -> str:
    """Read a required setting; a missing or empty one stops with a clear message."""
    value = os.getenv(name)
    if not value or len(value) < min_len:
        sys.exit(f"gamebot: {name} is not set (add it to .env)")
    return value


def cmd_check(args) -> int:
    games = load(args.config)
    for g in games:
        mode = f"stops after {g.idle_minutes} min idle" if g.managed else "status/start only (stopped elsewhere)"
        print(f"{g.name:14} {g.container:16} {g.query:9} {g.host}:{g.port:<6} {mode}")
    return 0


def cmd_manager(args) -> int:
    from aiohttp import web

    from .docker_api import DockerAPI
    from .manager import Supervisor, make_app, run_loop
    from .queries import players

    games = load(args.config)
    token = need("GAMEBOT_TOKEN", 24)
    interval = float(os.environ.get("INTERVAL", "60"))
    docker = DockerAPI(os.environ.get("DOCKER_URL", "http://socket-proxy:2375"))
    sup = Supervisor(games, docker, players)
    app = make_app(sup, token, interval)

    async def background(app_):
        task = asyncio.create_task(run_loop(sup, interval))
        yield
        task.cancel()
        await docker.close()

    app.cleanup_ctx.append(background)
    log.info("gamebot %s managing %s", __version__, ", ".join(g.name for g in games))
    web.run_app(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), print=None)
    return 0


def cmd_bot(args) -> int:
    from .bot import BotConfig, run_bot

    cfg = BotConfig(
        token=need("DISCORD_TOKEN", 50),
        guild_id=int(need("DISCORD_GUILD_ID")),
        allowed_role_id=int(need("DISCORD_ROLE_ID")),
        manager_url=os.environ.get("MANAGER_URL", "http://manager:8080"),
        manager_token=need("GAMEBOT_TOKEN", 24),
        cooldown_seconds=float(os.environ.get("COOLDOWN_SECONDS", "60")),
        ready_mention=os.environ.get("READY_MENTION", "everyone").strip().lower(),
    )
    from .bot import ready_ping
    try:
        ready_ping(cfg.ready_mention, cfg.allowed_role_id)
    except ValueError as e:
        sys.exit(f"gamebot: {e}")
    run_bot(cfg)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gamebot", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", default=os.environ.get("GAMEBOT_CONFIG", "/config/games.toml"))
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("check", help="validate games.toml and print what gamebot will manage")
    sub.add_parser("manager", help="idle stopper + HTTP API")
    sub.add_parser("bot", help="Discord bot")
    args = p.parse_args(argv)
    args.cmd = args.cmd or "bot"

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        return {"check": cmd_check, "manager": cmd_manager, "bot": cmd_bot}[args.cmd](args)
    except (ConfigError, ValueError) as e:
        print(f"gamebot: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
