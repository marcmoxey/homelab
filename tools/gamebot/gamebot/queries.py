
class QueryError(Exception):
  """a game server didn't asnwer properly"""
  
def varint(n: int) -> bytes:
    "Encode an int as Minecraft VarInt"
    n &= 0xFFFFFFFF                    # 32-bit unsigned pattern, so the loop ends for negatives (Python has no >>>)
    out = bytearray()
    while n & ~0x7F:                   # still more than 7 bits left?
        out.append((n & 0x7F) | 0x80)  # lowest 7 bits + "more bytes follow"
        n >>= 7                        # drop the 7 bits just written
    out.append(n)                      # last byte: continuation bit clear
    return bytes(out)
  
async def read_varint(reader) -> int:
    """Read a Minecraft VarInt from an asyncio StreamReader."""
    value = 0
    for position in range(0, 35, 7):           # at most 5 bytes
        byte = (await reader.readexactly(1))[0]
        value |= (byte & 0x7F) << position
        if not byte & 0x80:                    # continuation bit clear: done
            return value
    raise QueryError("VarInt too big")
  
