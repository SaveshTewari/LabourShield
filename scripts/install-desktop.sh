#!/usr/bin/env bash
# Install the optional Linux Mint / freedesktop launcher for THIS checkout.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$DEST"
sed "s|__PROJECT_DIR__|$ROOT|g" "$ROOT/packaging/labour-shield.desktop" > "$DEST/labour-shield.desktop"
echo "Installed: $DEST/labour-shield.desktop (project: $ROOT)"
echo "Start it from your application menu, or run: $ROOT/scripts/run.sh"
