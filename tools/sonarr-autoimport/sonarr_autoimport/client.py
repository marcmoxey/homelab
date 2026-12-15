"""Thin client for the Sonarr API (the /api/v3 routes serve both Sonarr v3 and v4).

The API key is sent in the X-Api-Key header, never in the URL, so it can't
end up in access logs, error messages or shell history.
"""

from __future__ import annotations

from typing import Any

import requests


class SonarrError(RuntimeError):
    """Sonarr could not be reached, or answered with an error."""


class SonarrClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: float = 30.0,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers.update({"X-Api-Key": api_key, "Accept": "application/json"})

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"{self.base_url}/api/v3/{path.lstrip('/')}"
        try:
            resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise SonarrError(f"{method} /api/v3/{path}: {exc.__class__.__name__}: {exc}") from exc
        if resp.status_code >= 400:
            body = resp.text[:300].replace("\n", " ")
            raise SonarrError(f"{method} /api/v3/{path}: HTTP {resp.status_code}: {body}")
        if not resp.content:
            return None
        return resp.json()

    # --- read ---------------------------------------------------------------

    def system_status(self) -> dict:
        """Cheap call used as a connectivity and auth check."""
        return self._request("GET", "system/status")

    def queue(self, page_size: int = 200) -> list[dict]:
        """Every record in the activity queue, following pagination."""
        records: list[dict] = []
        page = 1
        while True:
            data = self._request(
                "GET",
                "queue",
                params={"page": page, "pageSize": page_size, "includeSeries": "true"},
            )
            records.extend(data.get("records", []))
            if page * page_size >= data.get("totalRecords", 0):
                return records
            page += 1

    def manual_import_candidates(self, download_id: str, series_id: int | None) -> list[dict]:
        """What Sonarr's Interactive Import screen would show for one download.

        Passing seriesId tells Sonarr which series to match against, the same
        thing you do by hand when an import is blocked.
        """
        params: dict[str, Any] = {"downloadId": download_id, "filterExistingFiles": "true"}
        if series_id is not None:
            params["seriesId"] = series_id
        return self._request("GET", "manualimport", params=params) or []

    def command(self, command_id: int) -> dict:
        return self._request("GET", f"command/{command_id}")

    # --- write --------------------------------------------------------------

    def manual_import(self, files: list[dict], import_mode: str = "auto") -> dict:
        """Queue a ManualImport command, the same call the UI makes on 'Import'.

        import_mode "auto" follows the download client's setting
        (hardlink/copy for torrents so they keep seeding, move for Usenet).
        """
        return self._request(
            "POST",
            "command",
            json={"name": "ManualImport", "files": files, "importMode": import_mode},
        )
