import re

from sonarr_autoimport.logic import (
    DEFAULT_MATCH_REGEX,
    decide_files,
    flatten_messages,
    group_blocked,
    plan_download,
)

from .fakes import candidate, queue_record

MATCH = re.compile(DEFAULT_MATCH_REGEX, re.IGNORECASE)


def test_flatten_messages_includes_titles_and_messages():
    rec = {"statusMessages": [{"title": "file.mkv", "messages": ["one", "", "two"]}]}
    assert flatten_messages(rec) == ["file.mkv", "one", "two"]


def test_group_blocked_groups_season_pack_records_by_download():
    recs = [queue_record("A", title="ep1"), queue_record("A", title="ep2"), queue_record("B")]
    groups = group_blocked(recs)
    assert set(groups) == {"A", "B"}
    assert len(groups["A"]) == 2


def test_group_blocked_ignores_downloading_and_healthy_items():
    recs = [
        queue_record("A", state="downloading"),
        queue_record("B", status="ok"),
        queue_record("C", state="imported"),
        queue_record("D"),
    ]
    assert set(group_blocked(recs)) == {"D"}


def test_plan_eligible_only_for_allow_listed_reason():
    ok = plan_download("A", [queue_record("A")], MATCH)
    assert ok.eligible

    other = plan_download("B", [queue_record("B", messages=("Not an upgrade for existing episode file(s)",))], MATCH)
    assert not other.eligible
    assert "allow list" in other.skip_reason


def test_plan_rejects_download_spanning_two_series():
    recs = [queue_record("A", series_id=1), queue_record("A", series_id=2)]
    plan = plan_download("A", recs, MATCH)
    assert not plan.eligible
    assert "exactly one series" in plan.skip_reason


def pack(download_id="A", episodes=(101, 102)):
    """A season pack: one queue record per episode, as Sonarr reports it."""
    return [queue_record(download_id, title=f"ep{e}", episode_id=e) for e in episodes]


def test_all_clean_files_are_importable():
    plan = plan_download("A", pack(), MATCH)
    decide_files(plan, [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/e02.mkv", episode_ids=[102])])
    assert plan.eligible
    assert [f.payload["episodeIds"] for f in plan.importable_files] == [[101], [102]]
    assert plan.importable_files[0].payload["downloadId"] == "A"
    assert plan.importable_files[0].payload["seriesId"] == 7


def test_wrong_series_unmatched_or_rejected_files_are_not_importable():
    plan = plan_download("A", [queue_record("A")], MATCH)
    decide_files(plan, [
        candidate("/d/wrong.mkv", series_id=99),
        candidate("/d/nomatch.mkv", episode_ids=[]),
        candidate("/d/sample.mkv", rejections=["Sample"]),
    ])
    assert not plan.eligible
    reasons = [f.reason for f in plan.files]
    assert reasons[0] == "not matched to the expected series"
    assert reasons[1] == "no episode matched"
    assert reasons[2].startswith("rejected by Sonarr: Sample")


def test_one_doubtful_file_blocks_the_whole_download_by_default():
    plan = plan_download("A", [queue_record("A")], MATCH)
    decide_files(plan, [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/x.mkv", episode_ids=[])])
    assert not plan.eligible
    assert "1 of 2 files" in plan.skip_reason


def test_allow_partial_imports_the_clean_files():
    plan = plan_download("A", [queue_record("A")], MATCH)
    decide_files(plan, [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/x.mkv", episode_ids=[])],
                 allow_partial=True)
    assert plan.eligible
    assert len(plan.importable_files) == 1


def test_two_files_for_the_same_episode_are_not_both_imported():
    plan = plan_download("A", [queue_record("A")], MATCH)
    decide_files(plan, [candidate("/d/a.mkv", episode_ids=[101]), candidate("/d/b.mkv", episode_ids=[101])])
    assert not plan.eligible
    assert plan.files[1].reason.startswith("episode already claimed")


def test_no_candidates_means_skip():
    plan = plan_download("A", [queue_record("A")], MATCH)
    decide_files(plan, [])
    assert not plan.eligible
    assert "no importable files" in plan.skip_reason


def test_payload_drops_missing_fields():
    plan = plan_download("A", [queue_record("A")], MATCH)
    c = candidate("/d/e01.mkv")
    c["releaseGroup"] = None
    decide_files(plan, [c])
    assert "releaseGroup" not in plan.importable_files[0].payload


# --- files Sonarr offers that belong to other downloads (shared folder) ---

def test_files_for_other_episodes_are_ignored_not_imported():
    """Dec 16: one-episode downloads in a shared folder came back with all 52
    files of the series. Only the queued episode may be imported."""
    plan = plan_download("A", [queue_record("A", episode_id=109)], MATCH)
    others = [candidate(f"/dl/S07E{n:02d}.mkv", episode_ids=[100 + n]) for n in range(1, 53) if n != 9]
    decide_files(plan, others + [candidate("/dl/S07E09.mkv", episode_ids=[109])])
    assert plan.eligible
    assert [f.path for f in plan.importable_files] == ["/dl/S07E09.mkv"]
    assert plan.outside_files == 51


def test_only_other_episodes_in_folder_skips():
    plan = plan_download("A", [queue_record("A", episode_id=109)], MATCH)
    decide_files(plan, [candidate("/dl/S07E01.mkv", episode_ids=[101])])
    assert not plan.eligible
    assert "for other episodes" in plan.skip_reason


def test_file_spanning_into_another_episode_is_not_ours():
    plan = plan_download("A", [queue_record("A", episode_id=101)], MATCH)
    decide_files(plan, [candidate("/dl/S01E01-E02.mkv", episode_ids=[101, 102])])
    assert not plan.eligible and plan.outside_files == 1


def test_pack_missing_an_episode_is_all_or_nothing():
    plan = plan_download("A", pack(episodes=(101, 102, 103)), MATCH)
    decide_files(plan, [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/e02.mkv", episode_ids=[102])])
    assert not plan.eligible and "1 of 3 expected" in plan.skip_reason
    plan = plan_download("A", pack(episodes=(101, 102, 103)), MATCH)
    decide_files(plan, [candidate("/d/e01.mkv", episode_ids=[101]), candidate("/d/e02.mkv", episode_ids=[102])], allow_partial=True)
    assert plan.eligible and len(plan.importable_files) == 2


def test_queue_without_episode_ids_is_skipped():
    rec = queue_record("A")
    rec.pop("episodeId")
    plan = plan_download("A", [rec], MATCH)
    assert not plan.eligible and "which episodes" in plan.skip_reason
