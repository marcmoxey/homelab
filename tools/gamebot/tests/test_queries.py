from gamebot.queries import varint


def test_varint_matches_wiki_examples():
    assert varint(0) == b'\x00'
    assert varint(127) == b'\x7f'
    assert varint(128) == b'\x80\x01'
    assert varint(300) == b'\xac\x02'
    assert varint(25565) == b'\xdd\xc7\x01'
    assert varint(-1) == b'\xff\xff\xff\xff\x0f'