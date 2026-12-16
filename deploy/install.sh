#!/usr/bin/env bash
# Run in a fresh /opt/sway/<run> directory, with secrets outside the checkout.
set -euo pipefail
public=/srv/sway/releases
mkdir -p "$public/launcher"
launcher=$(python3 deploy/verify.py packages "$1" "$public")
ln -s /opt/sway/.env deploy/.env
cd deploy
docker compose config -q
docker compose build sway
if [[ -n $(docker compose ps -q sway) ]]; then
    curl -fsS http://127.0.0.1:8123/health |
        python3 -c 'import json,sys; sys.exit(json.load(sys.stdin)["rooms"] != 0)'
fi
docker compose up -d --wait sway-db
BACKUP_DIR=/opt/sway/backups sh backup.sh
docker compose up -d --no-build --wait --wait-timeout 120
curl -fsS http://127.0.0.1:8123/health
cd ../packages

publish() {
    install -m 644 "$1" "$2.tmp"
    mv -f "$2.tmp" "$2"
}
game="SWAY-Remastered-${1#v}-win64.zip"
publish "$game" "$public/$game"
publish latest.json "$public/latest.json"
if [[ -n "$launcher" ]]; then
    publish "$launcher" "$public/launcher/$launcher"
    publish "$launcher" "$public/SWAY-Launcher.exe"
    publish launcher-latest.json "$public/launcher/latest.json"
fi
