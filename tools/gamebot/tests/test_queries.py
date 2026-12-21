import asyncio
import json
import struct

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from gamebot.queries import (
    A2S_INFO,
    STATUS_REQUEST,
    QueryError,
    handshake,
    mc_string,
    packet,
    parse_a2s_info,
    query_a2s,
    query_minecraft,
    query_palworld,
    varint,
)


def a2s_reply(players: int) -> bytes:
    body = b"\x11" + b"My Server\x00" + b"map\x00" + b"valheim\x00" + b"Valheim\x00" + struct.pack("<H", 0)
    return b"\xff\xff\xff\xffI" + body + bytes([players, 10])


def test_varint_matches_wiki_examples():
    assert varint(0) == b'\x00'
    assert varint(127) == b'\x7f'
    assert varint(128) == b'\x80\x01'
    assert varint(300) == b'\xac\x02'
    assert varint(25565) == b'\xdd\xc7\x01'
    assert varint(-1) == b'\xff\xff\xff\xff\x0f'


def test_mc_string_counts_bytes_not_characters():
    assert mc_string("localhost").hex(" ") == "09 6c 6f 63 61 6c 68 6f 73 74"
    assert mc_string("café")[0] == 5               # 4 characters, 5 UTF-8 bytes


def test_packet_and_status_request():
    assert packet(0x00, b"") == b"\x01\x00"
    assert STATUS_REQUEST == b"\x01\x00"


def test_handshake_bytes():
    h = handshake("localhost", 25565).hex(" ")
    assert h.startswith("10 00 fd 05 09")          # length 16, id 0, protocol 765, "localhost" is 9 bytes
    assert h.endswith("63 dd 01")                  # port big-endian, next state 1 (status)


def test_parse_a2s_info():
    assert parse_a2s_info(a2s_reply(3)) == 3
    with pytest.raises(QueryError):
        parse_a2s_info(b"\xff\xff\xff\xffX")


async def _mc_server(online: int | None):
    async def handle(reader, writer):
        await reader.read(1024)                      # handshake + status request
        if online is None:
            writer.close()
            return
        payload = json.dumps({"players": {"online": online, "max": 20}}).encode()
        body = varint(0) + varint(len(payload)) + payload
        writer.write(varint(len(body)) + body)
        await writer.drain()
        writer.close()
    return await asyncio.start_server(handle, "127.0.0.1", 0)


def test_minecraft_players():
    async def go():
        srv = await _mc_server(4)
        port = srv.sockets[0].getsockname()[1]
        async with srv:
            return await query_minecraft("127.0.0.1", port, timeout=2)
    assert asyncio.run(go()) == 4


def test_minecraft_closed_connection_is_query_error():
    async def go():
        srv = await _mc_server(None)
        port = srv.sockets[0].getsockname()[1]
        async with srv:
            await query_minecraft("127.0.0.1", port, timeout=2)
    with pytest.raises(QueryError):
        asyncio.run(go())


def test_minecraft_nothing_listening():
    with pytest.raises(QueryError):
        asyncio.run(query_minecraft("127.0.0.1", 1, timeout=1))


class _A2S(asyncio.DatagramProtocol):
    """Asks for a challenge first, like current Steam servers do."""

    def connection_made(self, transport):
        self.t = transport

    def datagram_received(self, data, addr):
        if data == A2S_INFO:
            self.t.sendto(b"\xff\xff\xff\xffA" + b"\x01\x02\x03\x04", addr)
        elif data == A2S_INFO + b"\x01\x02\x03\x04":
            self.t.sendto(a2s_reply(2), addr)


def test_a2s_with_challenge():
    async def go():
        loop = asyncio.get_running_loop()
        t, _ = await loop.create_datagram_endpoint(_A2S, local_addr=("127.0.0.1", 0))
        try:
            return await query_a2s("127.0.0.1", t.get_extra_info("sockname")[1], timeout=2)
        finally:
            t.close()
    assert asyncio.run(go()) == 2


def test_a2s_timeout():
    async def go():
        loop = asyncio.get_running_loop()
        t, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0))
        try:
            await query_a2s("127.0.0.1", t.get_extra_info("sockname")[1], timeout=0.3)
        finally:
            t.close()
    with pytest.raises(QueryError):
        asyncio.run(go())


def test_palworld_rest():
    async def players(request):
        assert request.headers["Authorization"].startswith("Basic ")
        return web.json_response({"players": [{"name": "a"}, {"name": "b"}]})

    async def go():
        app = web.Application()
        app.router.add_get("/v1/api/players", players)
        async with TestServer(app, host="127.0.0.1") as srv:
            return await query_palworld("127.0.0.1", srv.port, "pw", timeout=2)
    assert asyncio.run(go()) == 2


def test_palworld_bad_password():
    async def go():
        app = web.Application()
        async def deny(request):
            return web.Response(status=401)
        app.router.add_get("/v1/api/players", deny)
        async with TestServer(app, host="127.0.0.1") as srv:
            await query_palworld("127.0.0.1", srv.port, "wrong", timeout=2)
    with pytest.raises(QueryError, match="401"):
        asyncio.run(go())
