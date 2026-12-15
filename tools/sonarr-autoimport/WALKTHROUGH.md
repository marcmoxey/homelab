# Walkthrough: how sonarr-autoimport works

Read this top to bottom once with the code open beside it. Each section names the file and the function it's about.

---

## 1. The problem, in Sonarr's terms

Sonarr grabs a release. The download client finishes. Sonarr then **parses the release name** to work out which series and episodes the files are. With anime that often fails: the release says `Clannad After Story - 05` while TheTVDB calls it `S02E05`, or the numbering is absolute.

Sonarr still remembers it *grabbed* the release for Clannad (grab history), so it knows the series. But it refuses to guess the episodes, and parks the download as:

- `trackedDownloadState: importBlocked` (v4; older builds say `importPending`)
- `trackedDownloadStatus: warning`
- message: *"...release was matched to series by ID. Automatic import is not possible."*

By hand you'd open **Manual Import**, Sonarr shows each file with the series and episodes it *would* assign, you check them, and click Import. This tool automates exactly that, using the same API calls the UI makes.

### See it yourself with curl

Explore an API with curl before writing code against it. Run these on the NAS, using your key from Vaultwarden. Pass it in a header, never in the URL:

```bash
K='<your sonarr api key>'
# 1. What's stuck?
curl -s -H "X-Api-Key: $K" 'http://localhost:8989/api/v3/queue?pageSize=200' \
  | jq '.records[] | select(.trackedDownloadState=="importBlocked") | {downloadId, title, seriesId, msgs: [.statusMessages[].messages[]]}'

# 2. What would Manual Import show for one download?
curl -s -H "X-Api-Key: $K" 'http://localhost:8989/api/v3/manualimport?downloadId=<ID>&seriesId=<SID>' \
  | jq '.[] | {path, series: .series.title, eps: [.episodes[].episodeNumber], rejections}'
```

The tool is those two calls, plus a set of rules, plus one `POST /api/v3/command` with `name: ManualImport`.

---

## 2. The layout: why four files

```
sonarr_autoimport/
  client.py   HTTP only. Talks to Sonarr, knows nothing about rules.
  logic.py    Rules only. Dicts in, decisions out. No network, no logging.
  notify.py   ntfy, optional. Failures never stop a run.
  cli.py      Glue: config, the run loop, logging, exit codes.
```

This split (I/O at the edges, pure logic in the middle) is the most useful habit in the project:

- **logic.py is testable with plain dicts.** `tests/test_logic.py` never starts a server.
- **You can change one side without touching the other.** If Sonarr changes an endpoint, only `client.py` changes. If you change a safety rule, only `logic.py` changes.
- **The rules are readable in one place**, which matters for a tool that moves files.

---

## 3. `client.py`: the HTTP layer

**`SonarrClient.__init__`** builds a `requests.Session` with the `X-Api-Key` header set once. A session reuses the TCP connection between calls and keeps the headers in one place.

> Why the header and not `?apikey=` in the URL? Earlier today a Prowlarr URL with `apikey=` in it showed up in Sonarr's logs and then got pasted into a chat. URLs get logged everywhere: proxies, access logs, error messages. Headers usually don't. `tests/test_http_smoke.py::test_key_goes_in_header_never_in_url` keeps it that way.

**`_request`** is the one place every call goes through:
- builds `base_url + /api/v3/ + path`
- always sets a **timeout**. Without one, a hung Sonarr hangs the tool forever. This is the most common bug in scripts that call APIs.
- turns network errors and HTTP 4xx/5xx into **one exception type**, `SonarrError`, with a short message (status code plus the first 300 characters of the body). Callers catch one thing.

**`queue()`** follows **pagination**. Sonarr returns `page`, `pageSize`, `totalRecords`; we keep asking until `page * pageSize >= totalRecords`. Code that reads only page 1 works fine in testing and quietly misses items once the queue grows.

**`manual_import_candidates(download_id, series_id)`** is `GET /api/v3/manualimport`, the same data the Manual Import screen shows. Passing `seriesId` is the API version of you telling Sonarr "it's Clannad".

**`manual_import(files, import_mode)`** is `POST /api/v3/command` with `{"name": "ManualImport", ...}`. Like most Sonarr actions, it's asynchronous: you get back a **command id** with `status: queued`, not the result.

**`command(id)`** reads that command's status later (see `wait_for_command`).

---

## 4. `logic.py`: the rules

### `group_blocked(records)`
The queue has **one record per episode**, so a 24-episode season pack is 24 records with the same `downloadId`. The unit of work is the **download**, so we group by `downloadId` and keep only blocked ones (`BLOCKED_STATES`, with status `warning`/`error`).

### `plan_download(download_id, records, match)`
Decides whether we're allowed to touch this download **at all**, before asking Sonarr about files:
1. All records must point at **one series**. If a download somehow spans two, a human decides.
2. At least one status message must match `MATCH_REGEX`. This is an **allow list**: everything not explicitly allowed is left alone. Compare with a deny list ("skip if it says *Not an upgrade*"), which would import every new failure mode Sonarr invents. Allow lists fail safe.

Returns a `DownloadPlan` with `eligible` and a human-readable `skip_reason`.

### `decide_files(plan, candidates, allow_partial)`
For each file Sonarr offers, in this order:

| Check | Why |
|---|---|
| `series.id == plan.series_id` | Sonarr matched it to the series we expect |
| has `episodes` | Sonarr worked out at least one episode |
| no `rejections` | Sonarr's own objections (sample, not an upgrade, already imported…) are respected, never overridden |
| episode not already `claimed` | two files mapping to the same episode means something's wrong (a v2 and a v1 in one pack, say) |

Then the **all-or-nothing rule**: if any file in the download is doubtful, nothing is imported (unless `--allow-partial`). One odd file is often a sign the whole pack was mis-parsed.

**The principle:** the tool never decides an episode itself. **Sonarr's matcher decides; the tool only presses Import when Sonarr is sure.** So the tool can't be "smarter" than Sonarr in a way that goes wrong.

### `build_payload(candidate, plan, episode_ids)`
Builds one entry of the `files` list the ManualImport command expects: path, series, episodes, quality, languages, release group, `downloadId`. `downloadId` matters: it links the import back to the download, so Sonarr clears the queue item and records history properly. Fields that are `None` are dropped instead of sent as `null`.

---

## 5. `cli.py`: the run loop

### Configuration: `build_config`
- Everything comes from **environment variables**, the normal way to configure a container ("12-factor").
- `SONARR_API_KEY_FILE` wins over `SONARR_API_KEY`, so the key can come from a Docker secret or a root-only file later.
- Bad config raises `ConfigError` and `main` returns **exit code 2**. A bad `MATCH_REGEX` is caught at startup, not mid-run.
- `APPLY` defaults to **false**, so a typo can't make it start importing.

### `run_once(client, cfg, notifier, state, sleep)`
One pass: get queue → group → plan → list files → decide → import (or log "DRY RUN would import").

Two details:
- **The client is passed in.** In production it's a `SonarrClient`; in tests it's `FakeSonarr` from `tests/fakes.py`. That's **dependency injection**, and it's why `tests/test_cli.py` can test the whole pass in milliseconds. `sleep` is injected for the same reason, so tests don't wait 2 seconds per poll.
- **One bad download never stops the pass.** Errors for one download are logged and counted in `RunSummary.failed`; the loop moves on.

### `wait_for_command`
Polls `GET /command/{id}` every 2 s until the status is `completed` / `failed` / …, or until `command_timeout`. Without this, the tool would log "imported" when it had only *asked* Sonarr to import. Reporting the real outcome is what makes the ntfy message trustworthy.

### `RunState`: not repeating yourself
In `--loop` mode the same skipped download is seen every 15 minutes. `RunState` remembers which ones were already **logged at INFO** (later passes log at DEBUG) and already **notified**. So you get one ntfy message per problem, not 96 a day. It's in memory only, so a restart re-announces once, which is fine.

### `main`: loop mode and shutdown
- Calls `system_status()` first: a fast connectivity and auth check with a clear error before doing real work.
- In `--loop` mode it waits with `stop.wait(interval)` (a `threading.Event`) rather than `time.sleep`. The **SIGTERM handler** sets the event, so `docker stop` ends the wait immediately and the container exits cleanly instead of being killed after 10 seconds.
- After each successful pass it touches the **heartbeat file**, which the Docker healthcheck reads.

---

## 6. `notify.py`
A tiny interface, `Notifier.send(...)`, with two implementations: `NullNotifier` (does nothing) and `NtfyNotifier` (an HTTP POST to your topic, with an optional bearer token). `cli.py` picks one based on whether `NTFY_URL` is set, so the run loop never checks "is ntfy configured?". ntfy failures are logged as warnings and **never** stop an import pass. Notifications are a side channel.

---

## 7. Docker

`Dockerfile` line by line:
- `python:3.13-slim`: small official base.
- `PYTHONUNBUFFERED=1`: logs appear in `docker logs` immediately instead of in buffered chunks.
- `pip install -r requirements.txt` **before** copying the code: Docker caches that layer, so code changes rebuild in seconds.
- `USER app` (uid 10001): runs as non-root. The tool only makes HTTP calls; it never touches your files, so it doesn't need to be root, and it has **no volumes** at all. Sonarr does the file moves with its own permissions.
- `HEALTHCHECK`: healthy if a pass finished within 2 × `INTERVAL`. If Sonarr is unreachable for half an hour, `docker ps` shows `unhealthy`, and your existing monitoring can alert on it.
- `ENTRYPOINT` + `CMD ["--loop"]`: the container loops by default, and `docker compose run --rm sonarr-autoimport --apply` overrides it for a one-off pass.

In `nas/media/compose.yml`:
- On the same compose network as Sonarr, so `http://sonarr:8989` resolves by name. **No ports published.**
- `${SONARR_AUTOIMPORT_KEY:?...}` makes compose **refuse to start** if the key is missing, instead of starting with an empty key (your "variable is not set = error" rule).

---

## 8. Tests

```bash
pytest -q        # 31 tests, ~3 s
```

| File | What it proves |
|---|---|
| `tests/test_logic.py` | each rule: grouping, allow list, series and episode checks, rejections, duplicates, all-or-nothing, `--allow-partial` |
| `tests/test_cli.py` | dry run never imports; apply sends one command with the right files; failed commands are reported; notifications aren't repeated; config errors |
| `tests/test_http_smoke.py` | the real `requests` client against a real (tiny) HTTP server: header auth, pagination, 401 handling, unreachable host, full CLI dry run and apply |

`tests/fakes.py` holds sample data shaped like real Sonarr responses. When you see a new kind of blocked download on the NAS, copy its JSON (from the curl commands in section 1) into a new test **before** changing a rule. That's how a tool like this stays trustworthy.

---

## 9. Rolling it out (do it like a change at work)

1. **Deploy in dry run** (`AUTOIMPORT_APPLY=false`). Watch `docker logs sonarr-autoimport` for a few days.
2. For each `DRY RUN would import` line, open Manual Import in Sonarr for that download and confirm you'd have chosen the same episodes.
3. Flip to `AUTOIMPORT_APPLY=true` and `docker compose up -d sonarr-autoimport`.
4. **Rollback** is to set it back to `false`, or `docker compose stop sonarr-autoimport`. The tool holds no state, so stopping it is always safe.

---

## 10. Ideas for v2 (good practice)

1. **Radarr support.** Radarr has the same `queue` / `manualimport` / `ManualImport` endpoints. Make the client take an `app` parameter.
2. **Prometheus metrics.** Expose `autoimport_files_imported_total` and `autoimport_skips_total{reason=...}` with `prometheus_client`, scrape it from the Beelink, and graph it in Grafana. A good SRE story.
3. **Publish the image** to GHCR with a GitHub Actions workflow (test → build → push on tag), then point compose at `ghcr.io/marcmoxey/sonarr-autoimport:0.1.0`, so Renovate can bump it.
4. **Lint and type-check in CI:** `ruff` and `mypy`. The code already has type hints.
5. **Allow more block reasons, carefully.** Collect real messages from your queue for a month, then decide which are safe, each with a test.

## 11. Interview version (30 seconds)

> "Anime downloads kept getting stuck in Sonarr because release numbering didn't match TheTVDB, so I was importing them by hand. I wrote a small Python service that reads Sonarr's queue API, and imports a download only when it's blocked for that specific reason and Sonarr itself matched every file cleanly. It uses an allow list rather than a deny list, so unknown cases fail safe. It's dry-run by default, runs in Docker as non-root with a heartbeat-based healthcheck, sends ntfy alerts when a human needs to look, and has 31 tests, including end-to-end tests against a fake HTTP server."
