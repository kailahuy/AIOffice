#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${1:-$ROOT_DIR/backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET="$BACKUP_DIR/avco-$TIMESTAMP"

mkdir -p "$TARGET"

if [[ -f "$ROOT_DIR/backend/avco.db" ]]; then
  cp "$ROOT_DIR/backend/avco.db" "$TARGET/avco.db"
fi

for path in data videos workspaces uploads; do
  source_path="$ROOT_DIR/backend/data/$path"
  if [[ "$path" == "data" ]]; then
    source_path="$ROOT_DIR/backend/data"
  fi
  if [[ -d "$source_path" ]]; then
    mkdir -p "$TARGET/data"
    cp -R "$source_path/" "$TARGET/data/"
    break
  fi
done

tar -czf "$TARGET.tar.gz" -C "$BACKUP_DIR" "avco-$TIMESTAMP"
rm -rf "$TARGET"
printf 'Created %s\n' "$TARGET.tar.gz"
