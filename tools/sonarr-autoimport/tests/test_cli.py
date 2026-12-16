import argparse
import re

import pytest

from sonarr_autoimport import cli
from sonarr_autoimport.cli import (
    Config,
    ConfigError,
    RunState,
    build_config,
    run_once,
    wait_for_command,
)
from sonarr_autoimport.logic import DEFAULT_MATCH_REGEX

from .fakes import FakeSonarr, RecordingNotifier, candidate, queue_record


def cfg(apply=False, allow_partial=False):
    return Config(sonarr_url="http://sonarr:8989", api_key="x", apply=apply,
                  allow_partial=allow_partial, match=re.compile(DEFAULT_MATCH_REGEX, re.IGNORECASE))


def no_sleep(_):
    return None


def clean_setup():
    return FakeSonarr(
        queue=[queue_record("A", title="ep1", episode_id=101), queue_record("A", title="ep2", episode_id=102)],
        candidates={"A": [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/e02.mkv", episode_ids=[102])]},
    )


def test_dry_run_never_imports():
    fake, note = clean_setup(), RecordingNotifier()
    s = run_once(fake, cfg(apply=False), note, sleep=no_sleep)
    assert fake.imports == []
    assert s.eligible == 1 and s.imported_files == 0


def test_apply_imports_all_files_in_one_command_and_notifies():
    fake, note = clean_setup(), RecordingNotifier()
    s = run_once(fake, cfg(apply=True), note, sleep=no_sleep)
    assert len(fake.imports) == 1
    assert [f["episodeIds"] for f in fake.imports[0]["files"]] == [[101], [102]]
    assert fake.imports[0]["importMode"] == "auto"
    assert s.imported_files == 2 and s.failed == 0
    assert note.sent and note.sent[0][0] == "Sonarr auto-import"


def test_failed_import_command_is_reported():
    fake = clean_setup()
    fake.final_status = "failed"
    note = RecordingNotifier()
    s = run_once(fake, cfg(apply=True), note, sleep=no_sleep)
    assert s.failed == 1 and s.imported_files == 0
    assert "failed" in note.sent[0][0]


def test_not_allow_listed_block_is_left_alone_silently():
    fake = FakeSonarr(queue=[queue_record("A", messages=("Not an upgrade for existing episode file(s)",))])
    note = RecordingNotifier()
    s = run_once(fake, cfg(apply=True), note, sleep=no_sleep)
    assert fake.imports == [] and s.skipped == 1
    assert note.sent == []


def test_doubtful_files_notify_once_across_passes():
    fake = FakeSonarr(queue=[queue_record("A")], candidates={"A": [candidate("/d/x.mkv", episode_ids=[])]})
    note, state = RecordingNotifier(), RunState()
    run_once(fake, cfg(apply=True), note, state=state, sleep=no_sleep)
    run_once(fake, cfg(apply=True), note, state=state, sleep=no_sleep)
    assert fake.imports == []
    assert len(note.sent) == 1


def test_error_listing_files_counts_as_failed_not_crash():
    fake = FakeSonarr(queue=[queue_record("A")], fail_candidates=True)
    s = run_once(fake, cfg(apply=True), RecordingNotifier(), sleep=no_sleep)
    assert s.failed == 1


def test_empty_queue():
    s = run_once(FakeSonarr(queue=[]), cfg(), RecordingNotifier(), sleep=no_sleep)
    assert s.blocked == 0


def test_wait_for_command_polls_until_done():
    fake = FakeSonarr(statuses=["queued", "started", "completed"])
    assert wait_for_command(fake, 1, timeout=60, sleep=no_sleep) == "completed"


def test_wait_for_command_times_out():
    fake = FakeSonarr(final_status="started")
    assert wait_for_command(fake, 1, timeout=4, sleep=no_sleep, poll=2).startswith("still started")


def args(**kw):
    base = {"apply": False, "import_mode": None, "allow_partial": False}
    base.update(kw)
    return argparse.Namespace(**base)


def test_config_requires_url_and_key(monkeypatch):
    monkeypatch.delenv("SONARR_URL", raising=False)
    monkeypatch.delenv("SONARR_API_KEY", raising=False)
    monkeypatch.delenv("SONARR_API_KEY_FILE", raising=False)
    with pytest.raises(ConfigError):
        build_config(args())


def test_config_reads_key_file_and_env_apply(monkeypatch, tmp_path):
    key = tmp_path / "key"
    key.write_text("abc123\n")
    monkeypatch.setenv("SONARR_URL", "http://sonarr:8989")
    monkeypatch.setenv("SONARR_API_KEY_FILE", str(key))
    monkeypatch.setenv("APPLY", "true")
    c = build_config(args())
    assert c.api_key == "abc123" and c.apply is True and c.import_mode == "auto"


def test_config_rejects_bad_regex(monkeypatch):
    monkeypatch.setenv("SONARR_URL", "http://sonarr:8989")
    monkeypatch.setenv("SONARR_API_KEY", "k")
    monkeypatch.setenv("MATCH_REGEX", "([")
    with pytest.raises(ConfigError):
        build_config(args())


def test_main_returns_2_on_config_error(monkeypatch):
    monkeypatch.delenv("SONARR_URL", raising=False)
    assert cli.main([]) == 2
