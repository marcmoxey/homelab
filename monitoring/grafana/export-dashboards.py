#!/usr/bin/env python3
"""Export every Grafana dashboard into grafana/dashboards/ as provisioning-ready JSON.

Grafana loads that folder at startup (provisioning/dashboards/homelab.yml), so Git is the
source of truth. Workflow: change a dashboard in the UI -> Save is blocked (provisioned) ->
"Export -> Save to file" or run this script -> commit. Or edit the JSON and push.

What it changes on the way out, so the files load without an import dialog:
  - "${DS_PROMETHEUS}" placeholders -> the pinned data source UID
  - drops __inputs/__requires/__elements (import-only) and id/version (Grafana sets them)

Run on the Beelink from /opt/stacks/monitoring:  python3 grafana/export-dashboards.py
Reads GRAFANA_ADMIN_USER / GRAFANA_ADMIN_PASSWORD from ./.env (never printed).
"""
import base64, json, os, re, sys, urllib.request
from pathlib import Path

GRAFANA = os.environ.get("GRAFANA_URL", "http://100.66.160.124:3000")
DS_UID = "PBFA97CFB590B2093"        # pinned in provisioning/datasources/prometheus.yml
HERE = Path(__file__).resolve().parent
OUT = HERE / "dashboards"
ENV = HERE.parent / ".env"


def creds():
    env = {}
    if ENV.exists():
        for line in ENV.read_text().splitlines():
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)", line)
            if m:
                env[m[1]] = m[2].strip().strip('"').strip("'")
    user = os.environ.get("GRAFANA_ADMIN_USER") or env.get("GRAFANA_ADMIN_USER")
    pw = os.environ.get("GRAFANA_ADMIN_PASSWORD") or env.get("GRAFANA_ADMIN_PASSWORD")
    if not user or not pw:
        sys.exit("GRAFANA_ADMIN_USER / GRAFANA_ADMIN_PASSWORD not found in .env")
    return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()


def get(path, auth):
    req = urllib.request.Request(GRAFANA + path, headers={"Authorization": auth})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def clean(dash):
    for k in ("__inputs", "__requires", "__elements", "id", "version", "iteration"):
        dash.pop(k, None)
    text = json.dumps(dash, indent=2, ensure_ascii=False)
    text = re.sub(r"\$\{DS_PROMETHEUS[^}]*\}", DS_UID, text)
    return text + "\n"


def main():
    auth = creds()
    OUT.mkdir(exist_ok=True)
    found = get("/api/search?type=dash-db", auth)
    wanted = set()
    for item in found:
        dash = get(f"/api/dashboards/uid/{item['uid']}", auth)["dashboard"]
        name = slug(dash["title"]) + ".json"
        wanted.add(name)
        path = OUT / name
        new = clean(dash)
        old = path.read_text() if path.exists() else None
        if new != old:
            path.write_text(new)
            print(("updated " if old else "added   ") + name)
        else:
            print("same    " + name)
    for path in sorted(OUT.glob("*.json")):
        if path.name not in wanted:
            print(f"NOT IN GRAFANA: {path.name} (still provisioned; delete it in Git if that's intended)")


if __name__ == "__main__":
    main()
