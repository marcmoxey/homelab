#!/usr/bin/env bash
# Authentik backup: database dump + uploaded files/certs, keeps the newest 14.
#
# Usage:  backup.sh
#
# Each run makes one folder:
#   /tank/backups/authentik/2026-12-26_03-30-00/
#       db.sql.gz       full database dump (users, groups, MFA devices, apps, providers, flows)
#       data.tar.gz     /opt/appdata/authentik/data + certs (icons, custom templates, certificates)
#
# NOT in the backup: AUTHENTIK_SECRET_KEY and PG_PASS (nas/authentik/.env, which restic
# backs up separately). Keep both in Vaultwarden + the off-NAS copy too. Without the secret
# key a restored database can't decrypt MFA secrets or tokens.
#
# The folder is 700: the dump holds password hashes and MFA secrets.
#
# cron (Ansible, user cron):
#   30 3 * * * /opt/stacks/nas/authentik/backup.sh >> /home/mmoxey/authentik-backup.log 2>&1

set -euo pipefail

DB_CONTAINER="authentik-db"
DATA_DIR="/opt/appdata/authentik"
DEST="/tank/backups/authentik"
KEEP=14
TS="$(date +%F_%H-%M-%S)"
WORK="${DEST}/.${TS}.part"          # hidden while in progress
FINAL="${DEST}/${TS}"

log() { echo "$(date '+%F %T') [authentik] $*"; }

# Only one backup at a time.
exec 9>/tmp/authentik-backup.lock
if ! flock -w 600 9; then
  log "another backup is still running after 10 min; skipping"
  exit 1
fi

if ! grep -qx "$DB_CONTAINER" <<<"$(docker ps --format '{{.Names}}')"; then
  log "container ${DB_CONTAINER} is not running; skipping"
  exit 1
fi

# Clean up half-finished runs older than 60 min (e.g. after Ctrl-C or a reboot).
find "$DEST" -maxdepth 1 -name '.*.part' -mmin +60 -exec rm -rf {} + 2>/dev/null || true

trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DEST" "$WORK"
chmod 700 "$DEST"
log "start → ${FINAL}"

# 1. Database. pg_dump gives a consistent snapshot while Authentik keeps running.
#    Runs inside the container as the postgres superuser over the local socket,
#    so no password appears on the host's command line.
docker exec "$DB_CONTAINER" pg_dump -U authentik -d authentik --no-owner --clean --if-exists \
  | gzip > "${WORK}/db.sql.gz"

# Check the dump is complete: gzip is valid and pg_dump wrote its end marker.
gzip -t "${WORK}/db.sql.gz"
if ! grep -q "PostgreSQL database dump complete" <<<"$(zcat "${WORK}/db.sql.gz" | tail -n 5)"; then
  log "database dump looks incomplete; aborting"
  exit 1
fi

# 2. Uploaded files, custom templates, certificates (not the live database folder).
tar -czf "${WORK}/data.tar.gz" -C "$DATA_DIR" data certs

mv "$WORK" "$FINAL"
trap - EXIT

# Keep only the newest $KEEP backups (hidden .part folders are never counted).
ls -1dt "$DEST"/20*/ 2>/dev/null \
  | tail -n +$((KEEP + 1)) \
  | xargs -r rm -rf --

log "ok db $(du -h "${FINAL}/db.sql.gz" | cut -f1), files $(du -h "${FINAL}/data.tar.gz" | cut -f1) — $(ls -1d "$DEST"/20*/ | wc -l)/${KEEP} kept"

# Optional: ping healthchecks.io if ~/.authentik-backup-hc exists (the URL is a secret).
HC_FILE="$HOME/.authentik-backup-hc"
if [[ -f "$HC_FILE" ]]; then
  curl -fsS -m 10 --retry 3 "$(cat "$HC_FILE")" >/dev/null || log "healthchecks ping failed"
fi
