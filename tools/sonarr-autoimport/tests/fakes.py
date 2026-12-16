"""Test doubles and sample data shaped like real Sonarr API responses."""

from __future__ import annotations

from sonarr_autoimport.client import SonarrError

BY_ID_MSG = (
    "Found matching series via grab history, but release was matched to series by ID. "
    "Automatic import is not possible. See the FAQ for details."
)


def queue_record(download_id="DL1", series_id=7, state="importBlocked", status="warning",
                 messages=(BY_ID_MSG,), title="[Group] Clannad After Story - 01-24 [1080p]",
                 series_title="Clannad", episode_id=101):
    return {
        "id": hash((download_id, title)) & 0xFFFF,
        "downloadId": download_id,
        "seriesId": series_id,
        "episodeId": episode_id,
        "series": {"id": series_id, "title": series_title},
        "title": title,
        "trackedDownloadState": state,
        "trackedDownloadStatus": status,
        "statusMessages": [{"title": title, "messages": list(messages)}],
    }


def candidate(path, series_id=7, episode_ids=(101,), rejections=()):
    return {
        "path": path,
        "folderName": "Clannad After Story",
        "series": {"id": series_id} if series_id is not None else None,
        "episodes": [{"id": e} for e in episode_ids],
        "quality": {"quality": {"id": 3, "name": "WEBDL-1080p"}},
        "languages": [{"id": 8, "name": "Japanese"}],
        "releaseGroup": "Group",
        "indexerFlags": 0,
        "releaseType": "singleEpisode",
        "rejections": [{"reason": r, "type": "permanent"} for r in rejections],
    }


class FakeSonarr:
    """Stands in for SonarrClient; records the import commands it receives."""

    def __init__(self, queue=None, candidates=None, final_status="completed",
                 fail_candidates=False, statuses=None):
        self._queue = queue or []
        self._candidates = candidates or {}
        self.final_status = final_status
        self.fail_candidates = fail_candidates
        self.statuses = list(statuses) if statuses else None
        self.imports: list[dict] = []

    def system_status(self):
        return {"version": "4.0.20.3014"}

    def queue(self):
        return self._queue

    def manual_import_candidates(self, download_id, series_id):
        if self.fail_candidates:
            raise SonarrError("GET /api/v3/manualimport: HTTP 500: boom")
        return self._candidates.get(download_id, [])

    def manual_import(self, files, import_mode="auto"):
        self.imports.append({"files": files, "importMode": import_mode})
        return {"id": 42, "status": "queued"}

    def command(self, command_id):
        if self.statuses:
            return {"id": command_id, "status": self.statuses.pop(0)}
        return {"id": command_id, "status": self.final_status}


class RecordingNotifier:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, title, message, priority="default", tags=""):
        self.sent.append((title, message))
