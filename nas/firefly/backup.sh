#!/usr/bin/env bash
# Firefly III backup: database dump + uploads + importer config, keeps the newest 14.
#
# Usage:  backup.sh
#
# Each run makes one folder (the parent folder is mode 700: this is financial data):
#   /tank/backups/firefly/2027-01-03_03-20-00/
#       db.sql.gz       full database dump (accounts, transactions, budgets, rules, users)
#       files.tar.gz    uploads (attachments) + importer folder (simplefin.json account mapping)
#
# NOT in the backup: APP_KEY and the tokens (they live in nas/firefly/.env). Keep them in
# Vaultwarden and the off-NAS copy: without APP_KEY a restore can't decrypt 2FA secrets.
#
# cron: Ansible (firefly-backup, 03:20 daily, root). Not in crontab -e.

set -euo pipefail

DB_CONTAINER="firefly-db"
DB_NAME="firefly"
SRC_DIR="/opt/appdata/firefly"
DEST="/tank/backups/firefly"
KEEP=14
TS="$(date +%F_%H-%M-%S)"
WORK="${DEST}/.${TS}.part"          # hidden while in progress
FINAL="${DEST}/${TS}"

log() { echo "$(date '+%F %T') [firefly] $*"; }

# Only one backup at a time.
exec 9>/tmp/firefly-backup.lock
if ! flock -w 600 9; then
  log "another backup is still running after 10 min; skipping"
  exit 1
fi

# Database must be running.
if ! docker ps --format '{{.Names}}' | grep -qx "$DB_CONTAINER"; then
  log "container ${DB_CONTAINER} is not running; skipping"
  exit 1
fi

# If anything fails, remove the half-finished folder.
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$DEST" && chmod 700 "$DEST"
mkdir -p "$WORK"
log "start → ${FINAL}"

# 1. Database. --single-transaction = a consistent snapshot without locking
#    the site. The password comes from the container's own environment, so it
#    never appears on the host's command line.
docker exec "$DB_CONTAINER" sh -c \
  'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb-dump -uroot \
     --single-transaction --routines --triggers --databases '"$DB_NAME" \
  | gzip > "${WORK}/db.sql.gz"

# Check the dump is complete: gzip is valid and the dump's last line says so.
gzip -t "${WORK}/db.sql.gz"
if ! zcat "${WORK}/db.sql.gz" | tail -n 1 | grep -q "Dump completed"; then
  log "database dump looks incomplete; aborting"
  exit 1
fi

# 2. Uploads + importer config (not the live database folder: the dump above is the real copy).
tar -czf "${WORK}/files.tar.gz" -C "$SRC_DIR" upload importer

# Only a finished backup gets its real name.
mv "$WORK" "$FINAL"
trap - EXIT

# Keep only the newest $KEEP backups (hidden .part folders are never counted).
ls -1dt "$DEST"/20*/ 2>/dev/null \
  | tail -n +$((KEEP + 1)) \
  | xargs -r rm -rf --

log "ok db $(du -h "${FINAL}/db.sql.gz" | cut -f1), files $(du -h "${FINAL}/files.tar.gz" | cut -f1) — $(ls -1d "$DEST"/20*/ | wc -l)/${KEEP} kept"

# Optional: ping healthchecks.io if ~/.firefly-backup-hc exists (the URL is a secret).
HC_FILE="$HOME/.firefly-backup-hc"
if [[ -f "$HC_FILE" ]]; then
  curl -fsS -m 10 --retry 3 "$(cat "$HC_FILE")" >/dev/null || log "healthchecks ping failed"
fi
