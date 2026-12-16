"""End-to-end: the real HTTP client and CLI against a tiny fake Sonarr server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

import pytest

from sonarr_autoimport import cli
from sonarr_autoimport.client import SonarrClient, SonarrError

from .fakes import candidate, queue_record

KEY = "test-key-123"


class FakeSonarrHTTP(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []
    commands: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        self.seen.append((self.command, self.path, self.headers.get("X-Api-Key")))
        if self.headers.get("X-Api-Key") != KEY:
            self._send(401, {"message": "Unauthorized"})
            return False
        return True

    def do_GET(self):
        if not self._authed():
            return
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path == "/api/v3/system/status":
            return self._send(200, {"version": "4.0.20.3014"})
        if url.path == "/api/v3/queue":
            page = int(q["page"][0])
            # 3 records, 2 per page: exercises pagination.
            recs = [queue_record("A", title="ep1", episode_id=101), queue_record("A", title="ep2", episode_id=102),
                    queue_record("B", state="downloading")]
            size = int(q["pageSize"][0])
            return self._send(200, {"page": page, "totalRecords": len(recs),
                                    "records": recs[(page - 1) * size: page * size]})
        if url.path == "/api/v3/manualimport":
            assert q["downloadId"] == ["A"] and q["seriesId"] == ["7"]
            return self._send(200, [candidate("/data/torrents/tv/e01.mkv", episode_ids=[101]),
                                    candidate("/data/torrents/tv/e02.mkv", episode_ids=[102])])
        if url.path.startswith("/api/v3/command/"):
            return self._send(200, {"id": 9, "status": "completed"})
        self._send(404, {})

    def do_POST(self):
        if not self._authed():
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if urlparse(self.path).path == "/api/v3/command":
            self.commands.append(body)
            return self._send(201, {"id": 9, "status": "queued"})
        self._send(404, {})


@pytest.fixture
def server():
    FakeSonarrHTTP.seen, FakeSonarrHTTP.commands = [], []
    srv = HTTPServer(("127.0.0.1", 0), FakeSonarrHTTP)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_key_goes_in_header_never_in_url(server):
    SonarrClient(server, KEY).system_status()
    _method, path, header = FakeSonarrHTTP.seen[0]
    assert header == KEY and KEY not in path


def test_queue_follows_pagination(server):
    recs = SonarrClient(server, KEY).queue(page_size=2)
    assert len(recs) == 3


def test_bad_key_raises_clean_error(server):
    with pytest.raises(SonarrError, match="HTTP 401"):
        SonarrClient(server, "wrong").system_status()


def test_unreachable_sonarr_raises_clean_error():
    with pytest.raises(SonarrError):
        SonarrClient("http://127.0.0.1:9", KEY, timeout=2).system_status()


def test_cli_dry_run_end_to_end(server, monkeypatch):
    monkeypatch.setenv("SONARR_URL", server)
    monkeypatch.setenv("SONARR_API_KEY", KEY)
    monkeypatch.delenv("APPLY", raising=False)
    assert cli.main([]) == 0
    assert FakeSonarrHTTP.commands == []


def test_cli_apply_end_to_end(server, monkeypatch):
    monkeypatch.setenv("SONARR_URL", server)
    monkeypatch.setenv("SONARR_API_KEY", KEY)
    assert cli.main(["--apply"]) == 0
    assert len(FakeSonarrHTTP.commands) == 1
    cmd = FakeSonarrHTTP.commands[0]
    assert cmd["name"] == "ManualImport" and cmd["importMode"] == "auto"
    assert [f["episodeIds"] for f in cmd["files"]] == [[101], [102]]
    assert all(f["seriesId"] == 7 and f["downloadId"] == "A" for f in cmd["files"])
