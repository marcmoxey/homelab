"""The three Docker Engine API calls gamebot needs: inspect, start, stop.

It talks to a docker-socket-proxy that only allows reading containers and
starting/stopping them, never the raw Docker socket.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import aiohttp


class DockerError(Exception):
    pass


@dataclass(frozen=True)
class ContainerState:
    exists: bool
    running: bool
    started_at: float | None     # unix time, None if not running


def _parse_time(value: str) -> float | None:
    if not value or value.startswith("0001-"):
        return None
    # Docker gives nanoseconds ("2026-12-21T17:02:03.123456789Z"); Python wants at most microseconds.
    head, _, frac = value.rstrip("Z").partition(".")
    text = head + ("." + frac[:6] if frac else "") + "+00:00"
    return datetime.fromisoformat(text).timestamp()


class DockerAPI:
    def __init__(self, base_url: str, session: aiohttp.ClientSession | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session

    async def _s(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def inspect(self, container: str) -> ContainerState:
        s = await self._s()
        try:
            async with s.get(f"{self.base_url}/containers/{container}/json") as r:
                if r.status == 404:
                    return ContainerState(exists=False, running=False, started_at=None)
                if r.status != 200:
                    raise DockerError(f"inspect {container}: HTTP {r.status} {await r.text()}")
                state = (await r.json())["State"]
        except aiohttp.ClientError as e:
            raise DockerError(f"inspect {container}: {e}") from None
        running = bool(state.get("Running"))
        return ContainerState(True, running, _parse_time(state.get("StartedAt", "")) if running else None)

    async def start(self, container: str) -> bool:
        """True if it was started, False if it was already running."""
        return await self._post(f"/containers/{container}/start", "start", container, timeout=60)

    async def stop(self, container: str, timeout_seconds: int) -> bool:
        """True if it was stopped, False if it was already stopped. Waits for the container to exit."""
        return await self._post(f"/containers/{container}/stop?t={timeout_seconds}", "stop", container,
                                timeout=timeout_seconds + 30)

    async def _post(self, path: str, verb: str, container: str, timeout: float) -> bool:
        s = await self._s()
        try:
            async with s.post(self.base_url + path, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                if r.status == 204:
                    return True
                if r.status == 304:          # already in that state
                    return False
                raise DockerError(f"{verb} {container}: HTTP {r.status} {await r.text()}")
        except aiohttp.ClientError as e:
            raise DockerError(f"{verb} {container}: {e}") from None
