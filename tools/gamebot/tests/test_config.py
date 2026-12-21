import pytest

from gamebot.config import ConfigError, load, parse

GOOD = {
    "defaults": {"idle_minutes": 20},
    "game": [
        {"name": "prominence", "title": "Prominence II", "container": "prominence2", "query": "minecraft",
         "host": "host.docker.internal", "port": 25565, "managed": False, "join": "${MC_JOIN}"},
        {"name": "palworld", "container": "palworld", "query": "palworld", "host": "palworld", "port": 8212,
         "password_env": "PALWORLD_ADMIN_PASSWORD", "idle_minutes": 45},
    ],
}
ENV = {"MC_JOIN": "mc.example.org", "PALWORLD_ADMIN_PASSWORD": "pw"}


def test_parse_good():
    mc, pal = parse(GOOD, ENV)
    assert mc.join == "mc.example.org" and not mc.managed and mc.idle_minutes == 20
    assert pal.managed and pal.idle_minutes == 45 and pal.password == "pw" and pal.title == "palworld"
    assert pal.stop_timeout_seconds == 120


def test_missing_env_var_is_an_error_not_empty():
    with pytest.raises(ConfigError, match=r"\$\{MC_JOIN\} is not set"):
        parse(GOOD, {"PALWORLD_ADMIN_PASSWORD": "pw"})


def test_palworld_needs_password():
    with pytest.raises(ConfigError, match="password_env"):
        parse(GOOD, {"MC_JOIN": "x"})


@pytest.mark.parametrize("change,msg", [
    ({"query": "rcon"}, "query must be"),
    ({"port": 70000}, "port"),
    ({"name": "Bad Name"}, "name must be"),
    ({"idle_minutes": 1}, "idle_minutes"),
    ({"surprise": 1}, "unknown keys"),
])
def test_bad_values(change, msg):
    data = {"game": [{**GOOD["game"][0], **change}]}
    with pytest.raises(ConfigError, match=msg):
        parse(data, ENV)


def test_duplicates_rejected():
    g = GOOD["game"][0]
    with pytest.raises(ConfigError, match="duplicate name"):
        parse({"game": [g, {**g, "container": "other"}]}, ENV)
    with pytest.raises(ConfigError, match="duplicate container"):
        parse({"game": [g, {**g, "name": "other"}]}, ENV)


def test_no_games():
    with pytest.raises(ConfigError, match="no"):
        parse({}, ENV)


def test_load_real_example(tmp_path):
    import pathlib
    example = pathlib.Path(__file__).parents[3] / "nas/gameservers/gamebot/games.toml"
    games = load(example, {"MC_JOIN": "mc.example.org"})
    assert [g.name for g in games] == ["prominence"]


def test_load_errors(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load(tmp_path / "nope.toml", ENV)
    bad = tmp_path / "bad.toml"
    bad.write_text("[[game]\n")
    with pytest.raises(ConfigError):
        load(bad, ENV)
