# sonarr-autoimport

Imports Sonarr downloads that finished but got stuck with:

> Found matching series via grab history, but release was matched to series by ID. Automatic import is not possible.

This mostly happens with anime, where release names use numbering that doesn't line up with TheTVDB. A human fixes it in **Wanted → Manual Import** by confirming the series. This tool does the same thing through the API, but only when Sonarr itself matched every file cleanly.

**Dry run by default.** It logs what it would import and changes nothing until you set `APPLY=true`.

For how it works, see [WALKTHROUGH.md](WALKTHROUGH.md).

## What it will and won't touch

It imports a download only when all of these are true:

- the queue item is `importBlocked` / `importPending` with a warning
- the block message matches `MATCH_REGEX` (default: `matched to series by ID`)
- the download belongs to exactly one series
- every video file Sonarr offers is matched to that series and at least one episode, with **no rejections** (sample, not an upgrade, etc.) and no two files claiming the same episode
- **every episode the queue lists for the download has exactly one clean file**, and only those files are sent

Sonarr's file list for a download can include **other downloads' files**: when a download sits directly in a shared folder, Sonarr returns everything in that folder. A file for an episode this download isn't queued for is ignored (`ignored N other file(s) in its folder`), never imported. Found in dry run on 2026-12-16: one Full-Time Magister episode came back as `would import 52 file(s)`.

If anything is off, it skips the download, logs why, and (with ntfy set) sends one notification. Blocks for other reasons ("Not an upgrade", "No files found", …) are left alone.

## Configuration

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `SONARR_URL` | yes | | e.g. `http://sonarr:8989` |
| `SONARR_API_KEY` / `SONARR_API_KEY_FILE` | yes | | Sonarr → Settings → General → API Key. The file variant wins |
| `APPLY` | | `false` | `true` = actually import |
| `INTERVAL` | | `900` | seconds between passes in `--loop` mode |
| `IMPORT_MODE` | | `auto` | `auto` follows the download client (hardlink for torrents, so they keep seeding); or `copy` / `move` |
| `ALLOW_PARTIAL` | | `false` | import the clean files even if others in the same download aren't clean |
| `MATCH_REGEX` | | `matched to series by ID` | which block messages count as safe |
| `NTFY_URL`, `NTFY_TOKEN` | | | optional ntfy topic URL and token |
| `LOG_LEVEL` | | `INFO` | `DEBUG` shows repeat skips |

CLI flags `--apply`, `--allow-partial`, `--import-mode`, `--interval` and `--loop` override the environment.

## Deploy (NAS)

The service is defined in `nas/media/compose.yml` as `sonarr-autoimport`.

```bash
cd /opt/stacks && git pull
# add SONARR_AUTOIMPORT_KEY to nas/media/.env (see .env.example)
cd nas/media
docker compose up -d --build sonarr-autoimport
docker logs -f sonarr-autoimport
```

Leave it in dry-run for a few days. When the `DRY RUN would import` lines look right, set `AUTOIMPORT_APPLY=true` in `.env` and run `docker compose up -d sonarr-autoimport`.

One-off run without the loop:

```bash
docker compose run --rm sonarr-autoimport            # dry run, one pass
docker compose run --rm sonarr-autoimport --apply    # import now, one pass
```

Exit codes for one-off runs: `0` OK, `1` Sonarr unreachable or an import failed, `2` bad config.

## Develop

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
SONARR_URL=https://sonarr.<your-domain> SONARR_API_KEY=... python -m sonarr_autoimport
```

## Troubleshooting

| Symptom | Check |
|---|---|
| `config: SONARR_URL is not set` | `.env` missing the key, or the compose variable name is wrong |
| `can't reach Sonarr: ... HTTP 401` | wrong API key |
| `can't reach Sonarr: ... ConnectionError` | the container isn't on the media compose network, or Sonarr is down |
| Container `unhealthy` | no pass finished in 2 × `INTERVAL`, so Sonarr has been unreachable; check `docker logs` |
| `SKIP ...: block reason not on the allow list` | working as intended; fix by hand, or widen `MATCH_REGEX` if it's a case you trust |
| `SKIP ...: 1 of 12 files didn't match cleanly` | open Manual Import for that download; the log lines below it name the file and reason |
