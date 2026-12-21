"""Ask a game server how many players are online.

Each function returns the player count, or raises QueryError if the server
didn't answer properly (still booting, crashed, wrong port).
"""

from __future__ import annotations

import asyncio
import base64
import json
import struct

import aiohttp

from .config import Game


class QueryError(Exception):
    pass


# ---------- Minecraft: Server List Ping (what the in-game server list does) ----------
# Packets: https://minecraft.wiki/w/Java_Edition_protocol/Data_types (VarInt, String, Unsigned Short)

def varint(n: int) -> bytes:
    """Encode an int as a Minecraft VarInt."""
    n &= 0xFFFFFFFF                    # 32-bit unsigned pattern, so the loop ends for negatives (Python has no >>>)
    out = bytearray()
    while n & ~0x7F:                   # still more than 7 bits left?
        out.append((n & 0x7F) | 0x80)  # lowest 7 bits + "more bytes follow"
        n >>= 7                        # drop the 7 bits just written
    out.append(n)                      # last byte: continuation bit clear
    return bytes(out)


async def read_varint(reader: asyncio.StreamReader) -> int:
    """Read a Minecraft VarInt from an asyncio StreamReader."""
    value = 0
    for position in range(0, 35, 7):           # at most 5 bytes
        byte = (await reader.readexactly(1))[0]
        value |= (byte & 0x7F) << position
        if not byte & 0x80:                    # continuation bit clear: done
            return value
    raise QueryError("VarInt too big")


def mc_string(text: str) -> bytes:
    """A Minecraft String: VarInt byte length, then the UTF-8 bytes."""
    data = text.encode("utf-8")
    return varint(len(data)) + data            # length in BYTES, not characters


def packet(packet_id: int, data: bytes) -> bytes:
    """Frame a packet: VarInt length of (id + data), then the id, then the data."""
    body = varint(packet_id) + data
    return varint(len(body)) + body


PROTOCOL_VERSION = 765


def handshake(host: str, port: int) -> bytes:
    """Handshake packet asking for the status state (next state 1)."""
    return packet(0x00, varint(PROTOCOL_VERSION) + mc_string(host) + struct.pack(">H", port) + varint(1))


STATUS_REQUEST = packet(0x00, b"")


async def query_minecraft(host: str, port: int, timeout: float = 5.0) -> int:
    """Players online, or QueryError if the server doesn't answer properly."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError) as e:
        raise QueryError(f"no answer from {host}:{port} ({e or 'timeout'})") from None
    try:
        writer.write(handshake(host, port) + STATUS_REQUEST)
        await writer.drain()

        async def read_status() -> dict:
            await read_varint(reader)                  # packet length
            if await read_varint(reader) != 0x00:      # packet id
                raise QueryError("unexpected packet id")
            size = await read_varint(reader)           # JSON string length
            return json.loads(await reader.readexactly(size))

        status = await asyncio.wait_for(read_status(), timeout)
        return int(status["players"]["online"])
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError) as e:
        raise QueryError(f"no status from {host}:{port} ({e or 'timeout'})") from None
    except (ValueError, KeyError, TypeError) as e:
        raise QueryError(f"bad status from {host}:{port} ({e})") from None
    finally:
        writer.close()


# ---------- Steam A2S_INFO (Valheim, Satisfactory, Zomboid, ...) over UDP ----------

A2S_INFO = b"\xff\xff\xff\xffTSource Engine Query\x00"


class _OneReply(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.reply: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, addr) -> None:
        if not self.reply.done():
            self.reply.set_result(data)

    def error_received(self, exc: Exception) -> None:
        if not self.reply.done():
            self.reply.set_exception(exc)


async def _udp_ask(host: str, port: int, payload: bytes, timeout: float) -> bytes:
    loop = asyncio.get_running_loop()
    transport, proto = await loop.create_datagram_endpoint(_OneReply, remote_addr=(host, port))
    try:
        transport.sendto(payload)
        return await asyncio.wait_for(proto.reply, timeout)
    finally:
        transport.close()


def parse_a2s_info(data: bytes) -> int:
    if len(data) < 6 or data[:4] != b"\xff\xff\xff\xff" or data[4] != 0x49:
        raise QueryError("not an A2S_INFO reply")
    pos = 6                                   # header (4) + 'I' (1) + protocol (1)
    for _ in range(4):                        # name, map, folder, game: NUL-terminated strings
        end = data.index(b"\x00", pos)
        pos = end + 1
    pos += 2                                  # app id (short)
    return data[pos]                          # players (byte)


async def query_a2s(host: str, port: int, timeout: float = 5.0) -> int:
    try:
        reply = await _udp_ask(host, port, A2S_INFO, timeout)
        if len(reply) >= 9 and reply[:5] == b"\xff\xff\xff\xffA":   # challenge: ask again with it
            reply = await _udp_ask(host, port, A2S_INFO + reply[5:9], timeout)
        return parse_a2s_info(reply)
    except (OSError, asyncio.TimeoutError) as e:
        raise QueryError(f"a2s {host}:{port}: {e or 'timeout'}") from None
    except (ValueError, IndexError) as e:
        raise QueryError(f"a2s {host}:{port}: bad reply ({e})") from None


# ---------- Palworld REST API ----------

def _basic_auth(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


async def query_palworld(host: str, port: int, password: str, timeout: float = 5.0) -> int:
    url = f"http://{host}:{port}/v1/api/players"
    try:
        async with (aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s,
                    s.get(url, headers={"Authorization": _basic_auth("admin", password)}) as r):
            if r.status != 200:
                raise QueryError(f"palworld {host}:{port}: HTTP {r.status}")
            return len((await r.json())["players"])
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        raise QueryError(f"palworld {host}:{port}: {e or 'timeout'}") from None
    except (KeyError, TypeError, ValueError) as e:
        raise QueryError(f"palworld {host}:{port}: bad reply ({e})") from None


async def players(game: Game, timeout: float = 5.0) -> int:
    if game.query == "minecraft":
        return await query_minecraft(game.host, game.port, timeout)
    if game.query == "a2s":
        return await query_a2s(game.host, game.port, timeout)
    if game.query == "palworld":
        return await query_palworld(game.host, game.port, game.password, timeout)
    raise QueryError(f"unknown query type {game.query!r}")
