import asyncio

from aiohttp import web
from aiohttp.test_utils import TestServer

from gamebot.bot import Cooldown, ManagerClient, ManagerError, format_status, is_allowed

from .fakes import Clock


def server(status, players=None, **kw):
    return {"name": kw.get("name", "valheim"), "title": kw.get("title", "Valheim"), "status": status,
            "players": players, "join": "", "managed": kw.get("managed", True), "idle_minutes": 30,
            "idle_seconds": kw.get("idle_seconds")}


def test_format_status():
    text = format_status([
        server("online", 1, name="prominence", title="Prominence II"),
        server("online", 0, idle_seconds=600),
        server("asleep", name="palworld", title="Palworld"),
    ])
    assert "🟢 **Prominence II** — online · 1 player" in text
    assert "sleeps in ~20 min" in text
    assert "💤 **Palworld** — asleep · `/start palworld`" in text


def test_format_status_empty():
    assert "No game servers" in format_status([])


def test_is_allowed():
    assert is_allowed([1, 2, 3], 2)
    assert not is_allowed([1, 3], 2)


def test_cooldown_per_user():
    clock = Clock(0)
    cd = Cooldown(60, clock=clock)
    assert cd.remaining(1) == 0
    assert cd.remaining(1) == 60
    assert cd.remaining(2) == 0                     # someone else isn't blocked
    clock.t = 61
    assert cd.remaining(1) == 0


def _manager_app(statuses):
    seen = iter(statuses)

    async def one(request):
        if request.headers.get("Authorization") != "Bearer tok":
            return web.json_response({"error": "unauthorized"}, status=401)
        return web.json_response(server(next(seen)))

    async def start(request):
        return web.json_response({"result": "started"})

    app = web.Application()
    app.router.add_get("/servers/{name}", one)
    app.router.add_post("/servers/{name}/start", start)
    return app


def test_manager_client_waits_until_online():
    async def go():
        async with TestServer(_manager_app(["starting", "starting", "online"]), host="127.0.0.1") as srv:
            m = ManagerClient(f"http://127.0.0.1:{srv.port}", "tok")
            try:
                assert await m.start("valheim") == "started"
                async def no_sleep(_):
                    return None
                s = await m.wait_online("valheim", timeout=5, every=0, sleep=no_sleep)
                return s["status"]
            finally:
                await m.close()
    assert asyncio.run(go()) == "online"


def test_manager_client_bad_token():
    async def go():
        async with TestServer(_manager_app(["online"]), host="127.0.0.1") as srv:
            m = ManagerClient(f"http://127.0.0.1:{srv.port}", "wrong")
            try:
                await m.server("valheim")
            finally:
                await m.close()
    try:
        asyncio.run(go())
    except ManagerError as e:
        assert "unauthorized" in str(e)
    else:
        raise AssertionError("expected ManagerError")


def test_manager_unreachable():
    async def go():
        m = ManagerClient("http://127.0.0.1:1", "tok")
        try:
            await m.servers()
        finally:
            await m.close()
    try:
        asyncio.run(go())
    except ManagerError as e:
        assert "unreachable" in str(e)
    else:
        raise AssertionError("expected ManagerError")


def test_ready_ping_modes():
    from gamebot.bot import ready_ping
    assert ready_ping("everyone", 42) == "@everyone "
    assert ready_ping("role", 42) == "<@&42> "
    assert ready_ping("none", 42) == ""
    import pytest
    with pytest.raises(ValueError):
        ready_ping("here", 42)


def test_ready_text():
    from gamebot.bot import ready_text
    assert ready_text({"title": "Minecraft", "join": "mc.example:25565"}, "@everyone ") == \
        "@everyone ✅ **Minecraft** is up! Join: `mc.example:25565`"
    assert ready_text({"title": "Palworld"}, "") == "✅ **Palworld** is up!"
