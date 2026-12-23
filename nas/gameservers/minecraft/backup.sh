#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-}"                                   # NEW: "hourly" or "daily" from the command line
case "$MODE" in                                 # NEW: pick how many to keep
  hourly) KEEP=24 ;;
  daily)  KEEP=7  ;;
  *) echo "usage: $0 hourly|daily" >&2; exit 2 ;;
esac

SERVER="prominence2"
SRC="/opt/appdata/minecraft/prominence"
DEST="/tank/backups/minecraft/${SERVER}/${MODE}" # CHANGED: separate hourly/ and daily/ folders
TS="$(date +%F_%H-%M-%S)"
FILE="${DEST}/${SERVER}_${MODE}_${TS}.tar.gz"   # NEW: e.g. prominence2_hourly_2026-11-18_10-00-00.tar.gz

log() { echo "$(date '+%F %T') [${MODE}] $*"; } # NEW: every log line gets a timestamp + mode
rcon() { docker exec "$SERVER" rcon-cli "$@"; }

# NEW: only one backup at a time. If another run is still going (e.g. hourly
# and daily overlap), wait up to 10 minutes for it to finish, then give up.
exec 9>/tmp/mc-backup-${SERVER}.lock
if ! flock -w 600 9; then
  log "another backup is still running after 10 min; skipping"
  exit 1
fi

hc_ping() {                                      # tell healthchecks.io this run is fine
  local hc="$HOME/.mc-backup-hc-${MODE}"
  [[ -f "$hc" ]] || return 0
  curl -fsS -m 10 --retry 3 "$(cat "$hc")" >/dev/null || log "healthchecks ping failed"
}

mkdir -p "$DEST"
# Leftovers from interrupted runs (Ctrl-C, reboot) never get rotated, so clear them.
find "$DEST" -name '*.part' -mmin +60 -delete

RUNNING=0
docker ps --format '{{.Names}}' | grep -qx "$SERVER" && RUNNING=1

if (( ! RUNNING )); then
  # Asleep (stopped by gamebot). The world can't change while it's stopped, so if
  # the newest archive is from after it stopped, there is nothing new to save.
  stopped_at="$(docker inspect -f '{{.State.FinishedAt}}' "$SERVER" 2>/dev/null || true)"
  [[ -n "$stopped_at" ]] || { log "container ${SERVER} not found"; exit 1; }
  stopped_epoch="$(date -d "$stopped_at" +%s)"
  newest="$(ls -1t "$DEST"/"${SERVER}_${MODE}_"*.tar.gz 2>/dev/null | head -1 || true)"
  if [[ -n "$newest" ]] && (( $(stat -c %Y "$newest") >= stopped_epoch )); then
    log "asleep since $(date -d "$stopped_at" '+%F %T'); world unchanged since last backup, skipped"
    hc_ping
    exit 0
  fi
  log "asleep; taking one offline backup of the final world state"
else
  # Turn saving back on no matter how the script exits.
  trap 'rcon save-on >/dev/null 2>&1 || true' EXIT
  rcon save-off >/dev/null
  rcon save-all flush >/dev/null
fi

log "start → ${FILE}"

# Whole server folder minus things the image re-downloads or that aren't needed.
tar -czf "${FILE}.part" -C "$SRC" \
    --exclude=./logs \
    --exclude=./libraries \
    --exclude=./versions \
    --exclude='./*.jar' \
    .                                           # CHANGED: whole folder, writes to .part first
mv "${FILE}.part" "$FILE"                       # NEW: only a finished archive gets the real name

(( RUNNING )) && rcon save-on >/dev/null

# Keep only the newest $KEEP archives for this mode.
ls -1t "$DEST"/"${SERVER}_${MODE}_"*.tar.gz 2>/dev/null \
  | tail -n +$((KEEP + 1)) \
  | xargs -r rm --

log "ok $(du -h "$FILE" | cut -f1) — $(ls -1 "$DEST"/*.tar.gz | wc -l)/${KEEP} kept"   # NEW

hc_ping
