#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
: "${BACKUP_DIR:?Set an absolute backup directory}"
case "$BACKUP_DIR" in /*) ;; *) exit 2 ;; esac
mkdir -p "$BACKUP_DIR"
name="$BACKUP_DIR/sway-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose exec -T sway-db pg_dump -U sway -d sway -Fc > "$name.partial"
docker compose exec -T sway-db pg_restore -l < "$name.partial" >/dev/null
mv "$name.partial" "$name"
