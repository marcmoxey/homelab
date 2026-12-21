"""Test doubles: a fake Docker API, a fake player query, and a fake clock."""

from __future__ import annotations

from gamebot.config import Game
from gamebot.docker_api import ContainerState, DockerError
from gamebot.queries import QueryError


def game(name="valheim", managed=True, idle=30, grace=10, **kw) -> Game:
    return Game(name=name, title=kw.pop("title", name.title()), container=kw.pop("container", name),
                query=kw.pop("query", "a2s"), host="host", port=2457, managed=managed, idle_minutes=idle,
                startup_grace_minutes=grace, stop_timeout_seconds=120, join=kw.pop("join", ""), **kw)


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, minutes: float) -> None:
        self.t += minutes * 60


class FakeDocker:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.containers: dict[str, ContainerState] = {}
        self.calls: list[tuple] = []
        self.fail = False

    def set(self, name: str, running: bool, started_minutes_ago: float = 60) -> None:
        started = self.clock() - started_minutes_ago * 60 if running else None
        self.containers[name] = ContainerState(True, running, started)

    async def inspect(self, name: str) -> ContainerState:
        if self.fail:
            raise DockerError("proxy down")
        return self.containers.get(name, ContainerState(False, False, None))

    async def start(self, name: str) -> bool:
        self.calls.append(("start", name))
        was = self.containers.get(name)
        if was and was.running:
            return False
        self.set(name, True, started_minutes_ago=0)
        return True

    async def stop(self, name: str, timeout_seconds: int) -> bool:
        self.calls.append(("stop", name, timeout_seconds))
        self.set(name, False)
        return True


class FakeQuery:
    """players[name] = int, or a QueryError to raise."""

    def __init__(self) -> None:
        self.players: dict[str, int | Exception] = {}

    async def __call__(self, g: Game) -> int:
        v = self.players.get(g.name, QueryError("no answer"))
        if isinstance(v, Exception):
            raise v
        return v
