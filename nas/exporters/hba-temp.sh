#!/usr/bin/env bash
# LSI 9400-16i chip (ROC) temperature -> node_exporter textfile collector.
# Runs every minute from root's crontab (Ansible: hba-temp). storcli needs root.
# Output: /var/lib/node_exporter/textfile/hba.prom (written atomically, so a half-written file is never scraped)
set -uo pipefail

DIR=/var/lib/node_exporter/textfile
OUT="$DIR/hba.prom"
STORCLI=${STORCLI:-/usr/local/bin/storcli64}   # wrapper: sets LD_LIBRARY_PATH for libncurses.so.5

mkdir -p "$DIR"
temp=$(timeout 30 "$STORCLI" /c0 show temperature 2>/dev/null | awk '/ROC temperature/ {print $NF; exit}')

ok=0
[[ "$temp" =~ ^[0-9]+$ ]] && ok=1

tmp=$(mktemp "$DIR/.hba.prom.XXXXXX")
{
  echo '# HELP hba_roc_temperature_celsius LSI HBA controller chip (ROC) temperature, from storcli.'
  echo '# TYPE hba_roc_temperature_celsius gauge'
  (( ok )) && echo "hba_roc_temperature_celsius{controller=\"0\",model=\"9400-16i\"} $temp"
  echo '# HELP hba_storcli_success 1 if the last storcli run returned a temperature.'
  echo '# TYPE hba_storcli_success gauge'
  echo "hba_storcli_success $ok"
} > "$tmp"
chmod 0644 "$tmp"
mv -f "$tmp" "$OUT"
