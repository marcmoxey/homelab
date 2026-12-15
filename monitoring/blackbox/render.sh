#!/usr/bin/env bash
# Renders blackbox.yml from blackbox.yml.tmpl using DOMAIN from monitoring/.env.
# The rendered file holds the real domain, so git ignores it.
set -euo pipefail
cd "$(dirname "$0")"
DOMAIN="$(grep -E '^DOMAIN=' ../.env | cut -d= -f2-)"
[[ -n "$DOMAIN" ]] || { echo "DOMAIN is not set in monitoring/.env" >&2; exit 1; }
sed "s/__DOMAIN__/${DOMAIN}/g" blackbox.yml.tmpl > blackbox.yml
echo "rendered blackbox.yml for ${DOMAIN}"
