import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from gamebot.docker_api import _parse_time
from gamebot.manager import Supervisor, make_app
from gamebot.queries import QueryError

from .fakes import Clock, FakeDocker, FakeQuery, game


def setup(*games):
    clock = Clock()
    docker = FakeDocker(clock)
    query = FakeQuery()
    sup = Supervisor(list(games), docker, query, clock=clock)
    return sup, docker, query, clock


def run(coro):
    return asyncio.run(coro)


def test_stopped_container_is_asleep():
    sup, docker, _, _ = setup(game())
    docker.set("valheim", running=False)
    run(sup.poll_once())
    assert sup.state["valheim"].status == "asleep"


def test_missing_container():
    sup, _, _, _ = setup(game())
    run(sup.poll_once())
    assert sup.state["valheim"].status == "missing"


def test_idle_stop_after_idle_minutes():
    sup, docker, query, clock = setup(game(idle=30))
    docker.set("valheim", running=True)
    query.players["valheim"] = 0
    run(sup.poll_once())
    assert sup.state["valheim"].empty_since is not None
    clock.advance(29)
    run(sup.poll_once())
    assert ("stop", "valheim", 120) not in docker.calls
    clock.advance(1)
    run(sup.poll_once())
    assert ("stop", "valheim", 120) in docker.calls
    assert sup.state["valheim"].status == "asleep"
    assert sup.idle_stops["valheim"] == 1


def test_a_player_resets_the_idle_clock():
    sup, docker, query, clock = setup(game(idle=30))
    docker.set("valheim", running=True)
    query.players["valheim"] = 0
    run(sup.poll_once())
    clock.advance(25)
    query.players["valheim"] = 2
    run(sup.poll_once())
    assert sup.state["valheim"].empty_since is None
    query.players["valheim"] = 0
    clock.advance(25)
    run(sup.poll_once())
    clock.advance(25)
    run(sup.poll_once())
    assert not [c for c in docker.calls if c[0] == "stop"]      # only 25 min empty since the player left


def test_unmanaged_game_is_never_stopped():
    sup, docker, query, clock = setup(game("prominence", managed=False, query="minecraft"))
    docker.set("prominence", running=True)
    query.players["prominence"] = 0
    run(sup.poll_once())
    clock.advance(600)
    run(sup.poll_once())
    assert not [c for c in docker.calls if c[0] == "stop"]


def test_booting_server_is_starting_not_idle():
    sup, docker, query, clock = setup(game(idle=5, grace=10))
    docker.set("valheim", running=True, started_minutes_ago=1)
    query.players["valheim"] = QueryError("booting")
    run(sup.poll_once())
    assert sup.state["valheim"].status == "starting"
    assert sup.state["valheim"].empty_since is None
    clock.advance(6)                                   # still inside the 10 min grace
    run(sup.poll_once())
    assert not docker.calls


def test_silent_after_grace_counts_as_idle():
    sup, docker, query, clock = setup(game(idle=5, grace=10))
    docker.set("valheim", running=True, started_minutes_ago=11)
    query.players["valheim"] = QueryError("hung")
    run(sup.poll_once())
    assert sup.state["valheim"].status == "unknown"
    clock.advance(5)
    run(sup.poll_once())
    assert ("stop", "valheim", 120) in docker.calls


def test_start():
    sup, docker, _, _ = setup(game())
    docker.set("valheim", running=False)
    assert run(sup.start("valheim", "discord")) == "started"
    assert sup.state["valheim"].status == "starting"
    assert sup.starts[("valheim", "discord")] == 1
    assert run(sup.start("valheim", "discord")) == "already-running"


def test_start_unknown_game_only_allowlist():
    sup, docker, _, _ = setup(game())
    with pytest.raises(KeyError):
        run(sup.start("not-a-game", "discord"))
    assert not docker.calls


def test_docker_errors_are_counted_not_fatal():
    sup, docker, _, _ = setup(game())
    docker.fail = True
    run(sup.poll_once())
    assert sup.errors["valheim"] == 1
    assert "proxy down" in sup.state["valheim"].error


def test_metrics_text():
    sup, docker, query, _ = setup(game())
    docker.set("valheim", running=True)
    query.players["valheim"] = 3
    run(sup.poll_once())
    text = sup.metrics()
    assert 'gamebot_status{game="valheim",status="online"} 1' in text
    assert 'gamebot_status{game="valheim",status="asleep"} 0' in text
    assert 'gamebot_players{game="valheim"} 3' in text
    assert "gamebot_last_poll_timestamp_seconds" in text


def test_parse_docker_time():
    assert _parse_time("0001-01-01T00:00:00Z") is None
    from datetime import datetime, timezone
    expected = datetime(2026, 12, 21, 17, 0, 0, 123456, tzinfo=timezone.utc).timestamp()
    assert _parse_time("2026-12-21T17:00:00.123456789Z") == pytest.approx(expected)
    assert _parse_time("2026-12-21T17:00:00Z") == pytest.approx(expected - 0.123456)


# ---------- HTTP API ----------

TOKEN = "t" * 32


def api(sup):
    return TestClient(TestServer(make_app(sup, TOKEN, interval=60)))


def test_api_requires_token():
    sup, docker, _, _ = setup(game())

    async def go():
        async with api(sup) as c:
            r = await c.get("/servers")
            assert r.status == 401
            r = await c.post("/servers/valheim/start", headers={"Authorization": "Bearer nope"})
            assert r.status == 401
            assert not docker.calls
            r = await c.get("/metrics")                       # metrics stay open (Tailscale-only port)
            assert r.status == 200
    run(go())


def test_api_servers_and_start():
    sup, docker, _, _ = setup(game(join="valheim.example.org"))
    docker.set("valheim", running=False)
    auth = {"Authorization": f"Bearer {TOKEN}"}

    async def go():
        async with api(sup) as c:
            await sup.poll_once()
            r = await c.get("/servers", headers=auth)
            body = await r.json()
            assert body[0]["status"] == "asleep" and body[0]["join"] == "valheim.example.org"
            r = await c.post("/servers/valheim/start?source=discord", headers=auth)
            assert (await r.json())["result"] == "started"
            r = await c.post("/servers/nope/start", headers=auth)
            assert r.status == 404
            r = await c.get("/servers/valheim", headers=auth)
            assert (await r.json())["status"] == "starting"
    run(go())


def test_healthz_goes_stale():
    sup, _, _, clock = setup(game())

    async def go():
        async with api(sup) as c:
            await sup.poll_once()
            assert (await c.get("/healthz")).status == 200
            clock.advance(10)
            assert (await c.get("/healthz")).status == 503
    run(go())
