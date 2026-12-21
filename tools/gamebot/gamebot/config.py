"""games.toml: which game servers gamebot knows about, and how to ask each one for its player count."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import tomllib

QUERY_TYPES = {"minecraft", "a2s", "palworld"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
_VAR = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")

DEFAULTS = {
    "idle_minutes": 30,
    "startup_grace_minutes": 10,
    "stop_timeout_seconds": 120,
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Game:
    name: str                    # what friends type: /start <name>
    title: str                   # shown in Discord
    container: str               # Docker container gamebot may start/stop (and nothing else)
    query: str                   # minecraft | a2s | palworld
    host: str                    # where to ask for the player count
    port: int
    managed: bool                # True: gamebot stops it when idle. False: something else does (mc-router)
    idle_minutes: int
    startup_grace_minutes: int   # a fresh boot may not answer queries yet; don't call that idle
    stop_timeout_seconds: int    # passed to docker stop; give the game time to save
    join: str = ""               # address shown to friends once it's up
    password: str = ""           # palworld REST admin password (read from the environment)


def expand(value: str, env: Mapping[str, str], where: str) -> str:
    """Replace ${VAR} from the environment. A missing variable is an error, never an empty string."""

    def sub(m: re.Match[str]) -> str:
        var = m.group(1)
        if not env.get(var):
            raise ConfigError(f"{where}: ${{{var}}} is not set in the environment")
        return env[var]

    return _VAR.sub(sub, value)


def _int(raw: dict, key: str, where: str, minimum: int) -> int:
    value = raw[key]
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ConfigError(f"{where}: {key} must be a whole number >= {minimum}, got {value!r}")
    return value


def parse(data: dict, env: Mapping[str, str] = os.environ) -> list[Game]:
    defaults = {**DEFAULTS, **data.get("defaults", {})}
    unknown = set(defaults) - set(DEFAULTS)
    if unknown:
        raise ConfigError(f"[defaults]: unknown keys {sorted(unknown)}")

    games: list[Game] = []
    raw_games = data.get("game", [])
    if not raw_games:
        raise ConfigError("no [[game]] entries")

    allowed = {"name", "title", "container", "query", "host", "port", "managed", "join", "password_env", *DEFAULTS}
    for i, raw in enumerate(raw_games):
        where = f"[[game]] #{i + 1}"
        extra = set(raw) - allowed
        if extra:
            raise ConfigError(f"{where}: unknown keys {sorted(extra)}")
        for key in ("name", "container", "query", "host", "port"):
            if key not in raw:
                raise ConfigError(f"{where}: missing {key}")
        merged = {**defaults, **raw}
        name = raw["name"]
        where = f"game {name!r}"
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ConfigError(f"{where}: name must be lowercase letters, digits and dashes")
        if raw["query"] not in QUERY_TYPES:
            raise ConfigError(f"{where}: query must be one of {sorted(QUERY_TYPES)}")
        port = raw["port"]
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ConfigError(f"{where}: port must be 1-65535")
        password = ""
        if raw["query"] == "palworld":
            var = raw.get("password_env", "")
            if not var or not env.get(var):
                raise ConfigError(f"{where}: palworld needs password_env naming a set environment variable")
            password = env[var]
        games.append(Game(
            name=name,
            title=raw.get("title", name),
            container=raw["container"],
            query=raw["query"],
            host=expand(raw["host"], env, where),
            port=port,
            managed=bool(raw.get("managed", True)),
            idle_minutes=_int(merged, "idle_minutes", where, 5),
            startup_grace_minutes=_int(merged, "startup_grace_minutes", where, 1),
            stop_timeout_seconds=_int(merged, "stop_timeout_seconds", where, 10),
            join=expand(raw.get("join", ""), env, where),
            password=password,
        ))

    for attr in ("name", "container"):
        values = [getattr(g, attr) for g in games]
        dupes = sorted({v for v in values if values.count(v) > 1})
        if dupes:
            raise ConfigError(f"duplicate {attr}: {dupes}")
    return games


def load(path: str | Path, env: Mapping[str, str] = os.environ) -> list[Game]:
    try:
        data = tomllib.loads(Path(path).read_text())
    except FileNotFoundError:
        raise ConfigError(f"{path}: not found") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None
    return parse(data, env)
