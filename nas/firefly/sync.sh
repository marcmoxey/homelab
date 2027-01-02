#!/usr/bin/env bash
# Nightly bank sync: SimpleFIN → Firefly III, then Firefly's own daily jobs (recurring transactions, bills).
# Runs as root from cron (Ansible: firefly-sync, 02:30). Setup: docs/firefly.md
#
# Writes /var/lib/node_exporter/textfile/firefly.prom so Prometheus can alert when the sync fails
# or stops running (FireflySyncStale → docs/runbooks/firefly-sync-stale.md).
#
# Usage:  sync.sh            normal run
#         sync.sh --dry-run  check containers and config only, import nothing
set -uo pipefail

CONFIG=/import/simplefin.json                  # path inside firefly-importer (= /opt/appdata/firefly/importer)
HOST_CONFIG=/opt/appdata/firefly/importer/simplefin.json
DIR=/var/lib/node_exporter/textfile
OUT="$DIR/firefly.prom"
LOG=/var/log/firefly-sync.log

touch "$LOG" && chmod 600 "$LOG"
exec >>"$LOG" 2>&1
log() { echo "$(date '+%F %T') [firefly-sync] $*"; }

# Keep the last success time across runs (so a failure doesn't reset it).
last_ok=$(awk '/^firefly_sync_last_success_timestamp_seconds/ {print $2}' "$OUT" 2>/dev/null)
last_ok=${last_ok:-0}

write_metrics() {   # $1 = exit code of this run
  local rc=$1 now tmp
  now=$(date +%s)
  (( rc == 0 )) && last_ok=$now
  mkdir -p "$DIR"
  tmp=$(mktemp "$DIR/.firefly.prom.XXXXXX")
  {
    echo '# HELP firefly_sync_last_run_timestamp_seconds When sync.sh last ran.'
    echo '# TYPE firefly_sync_last_run_timestamp_seconds gauge'
    echo "firefly_sync_last_run_timestamp_seconds $now"
    echo '# HELP firefly_sync_last_success_timestamp_seconds When the SimpleFIN import last succeeded.'
    echo '# TYPE firefly_sync_last_success_timestamp_seconds gauge'
    echo "firefly_sync_last_success_timestamp_seconds $last_ok"
    echo '# HELP firefly_sync_last_exit_code Exit code of the last run (0 = ok).'
    echo '# TYPE firefly_sync_last_exit_code gauge'
    echo "firefly_sync_last_exit_code $rc"
  } > "$tmp"
  chmod 0644 "$tmp"
  mv -f "$tmp" "$OUT"
}

fail() { log "FAILED: $1"; write_metrics "${2:-1}"; exit "${2:-1}"; }

# Only one run at a time.
exec 9>/tmp/firefly-sync.lock
flock -w 600 9 || fail "another sync is still running after 10 min"

log "start"

for c in firefly firefly-db firefly-importer; do
  docker ps --format '{{.Names}}' | grep -qx "$c" || fail "container $c is not running"
done
[[ -s "$HOST_CONFIG" ]] || fail "$HOST_CONFIG is missing (docs/firefly.md, step 6)"

if [[ "${1:-}" == "--dry-run" ]]; then
  log "dry run ok: containers up, config present"
  exit 0
fi

# 1. Import. The importer skips transactions it already imported (duplicate detection).
#    Exit codes that are NOT failures on a normal night:
#      1  (GENERAL_ERROR) when it only skipped duplicates
#      73 (NOTHING_WAS_IMPORTED) when there was nothing new
#    Zero-amount lines (e.g. annual-fee notices) log "ERROR: Filter out empty transaction": also harmless.
#    The importer prints part of the access token: keep that out of the log.
out=$(docker exec firefly-importer php artisan importer:import "$CONFIG" 2>&1)
rc=$?
out=$(grep -v 'chars of the access token' <<<"$out")
echo "$out"
new=$(grep -c 'Created ' <<<"$out")
dups=$(grep -c 'There is already a' <<<"$out")
real_errors=$(grep -E 'production\.(ERROR|CRITICAL|EMERGENCY)|Failed to|Exception|Could not|Unauthenticated' <<<"$out" \
              | grep -v -E 'Exit code is (GENERAL_ERROR|NOTHING_WAS_IMPORTED)|Filter out empty transaction')
if (( rc != 0 )); then
  if [[ -z "$real_errors" ]] && grep -q 'Done!' <<<"$out"; then
    log "importer exit $rc, but nothing failed (duplicates or nothing new): treating as ok"
  else
    log "real errors:"; echo "$real_errors" | head -20
    fail "importer exit code $rc" "$rc"
  fi
fi
log "imported ${new} new, skipped ${dups} already in Firefly"

# 2. Firefly's daily jobs (recurring transactions, bill warnings, exchange rates). Not fatal.
docker exec firefly php artisan firefly-iii:cron || log "warning: firefly-iii:cron failed"

write_metrics 0
log "ok"
