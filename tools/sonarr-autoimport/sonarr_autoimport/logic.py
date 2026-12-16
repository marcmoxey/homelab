"""Decide what is safe to import. Pure functions: dicts in, plans out, no I/O.

Keeping the rules here (and the HTTP calls in client.py) means every rule
can be unit-tested with plain dicts, without a running Sonarr.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

# Queue states that mean "downloaded, but Sonarr won't import it on its own".
# Sonarr v4 uses importBlocked; older builds report importPending + a warning.
BLOCKED_STATES = {"importBlocked", "importPending"}

# Only blocks whose message matches this are touched. The default is the
# "Clannad" case: the release was grabbed for this series, but its name parses
# to different episode numbers, so Sonarr refuses to guess.
DEFAULT_MATCH_REGEX = r"matched to series by ID"


@dataclass
class FileDecision:
    path: str
    importable: bool
    reason: str
    payload: dict | None = None


@dataclass
class DownloadPlan:
    download_id: str
    title: str
    series_id: int | None
    series_title: str
    messages: list[str]
    eligible: bool = False
    skip_reason: str = ""
    files: list[FileDecision] = field(default_factory=list)
    # Episodes the queue says this download is for. Sonarr's manualimport can
    # return every file in the download's folder; only these episodes count.
    expected_episode_ids: set[int] = field(default_factory=set)
    outside_files: int = 0  # files Sonarr offered for other episodes, ignored

    @property
    def importable_files(self) -> list[FileDecision]:
        return [f for f in self.files if f.importable]


def flatten_messages(record: dict) -> list[str]:
    """Queue statusMessages look like [{title, messages: [...]}]; flatten them."""
    out: list[str] = []
    for block in record.get("statusMessages") or []:
        title = (block.get("title") or "").strip()
        if title:
            out.append(title)
        out.extend(m.strip() for m in block.get("messages") or [] if m and m.strip())
    return out


def group_blocked(records: list[dict]) -> dict[str, list[dict]]:
    """Group blocked queue records by download.

    A season pack is one download but one queue record per episode, so the
    unit of work is the downloadId, not the queue record.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        if r.get("trackedDownloadState") not in BLOCKED_STATES:
            continue
        if r.get("trackedDownloadStatus") not in ("warning", "error"):
            continue
        if not r.get("downloadId"):
            continue
        groups[r["downloadId"]].append(r)
    return dict(groups)


def plan_download(download_id: str, records: list[dict], match: re.Pattern[str]) -> DownloadPlan:
    """Decide whether a blocked download is one we're allowed to touch at all."""
    first = records[0]
    series_ids = {r.get("seriesId") for r in records}
    messages: list[str] = []
    for r in records:
        for m in flatten_messages(r):
            if m not in messages:
                messages.append(m)

    series = first.get("series") or {}
    plan = DownloadPlan(
        download_id=download_id,
        title=first.get("title", "?"),
        series_id=first.get("seriesId"),
        series_title=series.get("title", "unknown series"),
        messages=messages,
        expected_episode_ids={r["episodeId"] for r in records if r.get("episodeId")},
    )

    if len(series_ids) != 1 or plan.series_id is None:
        plan.skip_reason = "queue doesn't name exactly one series for this download"
    elif not plan.expected_episode_ids:
        plan.skip_reason = "queue doesn't say which episodes this download is for"
    elif not any(match.search(m) for m in messages):
        plan.skip_reason = "block reason not on the allow list: " + ("; ".join(messages) or "(none)")
    else:
        plan.eligible = True
    return plan


def decide_files(plan: DownloadPlan, candidates: list[dict], allow_partial: bool = False) -> DownloadPlan:
    """Check every file Sonarr offers for this download, then decide.

    A file is importable only if Sonarr itself matched it to the expected
    series and at least one episode, and raised no rejection. By default the
    whole download is all-or-nothing: if any video file is doubtful, nothing
    is imported and a human looks at it.

    Sonarr may also offer files for *other* episodes (when the download sits in
    a shared folder, it returns the whole folder). A file whose episodes aren't
    all ones the queue lists for this download is not ours: it is ignored, not
    imported, and doesn't count against the all-or-nothing rule.
    """
    claimed: set[int] = set()
    for c in candidates:
        path = c.get("path", "?")
        series = c.get("series") or {}
        episodes = c.get("episodes") or []
        rejections = [r.get("reason", "?") for r in c.get("rejections") or []]
        episode_ids = [e["id"] for e in episodes if "id" in e]

        if episode_ids and not set(episode_ids) <= plan.expected_episode_ids:
            plan.outside_files += 1
            continue
        if series.get("id") != plan.series_id:
            plan.files.append(FileDecision(path, False, "not matched to the expected series"))
        elif not episode_ids:
            plan.files.append(FileDecision(path, False, "no episode matched"))
        elif rejections:
            plan.files.append(FileDecision(path, False, "rejected by Sonarr: " + "; ".join(rejections)))
        elif claimed.intersection(episode_ids):
            plan.files.append(FileDecision(path, False, "episode already claimed by another file in this download"))
        else:
            claimed.update(episode_ids)
            plan.files.append(FileDecision(path, True, "ok", build_payload(c, plan, episode_ids)))

    if not plan.files:
        plan.eligible = False
        plan.skip_reason = "Sonarr found no importable files for this download"
        if plan.outside_files:
            plan.skip_reason += f" ({plan.outside_files} file(s) in its folder are for other episodes)"
    elif not plan.importable_files:
        plan.eligible = False
        plan.skip_reason = "no file matched cleanly"
    elif claimed != plan.expected_episode_ids and not allow_partial:
        missing = len(plan.expected_episode_ids - claimed)
        plan.eligible = False
        plan.skip_reason = f"{missing} of {len(plan.expected_episode_ids)} expected episode(s) have no clean file (use --allow-partial to import the rest)"
    elif len(plan.importable_files) < len(plan.files) and not allow_partial:
        bad = len(plan.files) - len(plan.importable_files)
        plan.eligible = False
        plan.skip_reason = f"{bad} of {len(plan.files)} files didn't match cleanly (use --allow-partial to import the rest)"
    return plan


def build_payload(candidate: dict, plan: DownloadPlan, episode_ids: list[int]) -> dict:
    """One entry of the ManualImport command's "files" list."""
    payload = {
        "path": candidate.get("path"),
        "folderName": candidate.get("folderName"),
        "seriesId": plan.series_id,
        "episodeIds": episode_ids,
        "quality": candidate.get("quality"),
        "languages": candidate.get("languages"),
        "releaseGroup": candidate.get("releaseGroup"),
        "indexerFlags": candidate.get("indexerFlags", 0),
        "releaseType": candidate.get("releaseType"),
        "downloadId": plan.download_id,
    }
    return {k: v for k, v in payload.items() if v is not None}
