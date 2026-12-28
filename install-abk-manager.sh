#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="/home/test/Documents/Program/personal/apps/abk-manager"
DEST_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"

mkdir -p "$DEST_DIR" "$ICON_DIR"
cp "$SRC_DIR/abk-manager.desktop" "$DEST_DIR/abk-manager.desktop"
cp "$SRC_DIR/abk-manager.svg" "$ICON_DIR/abk-manager.svg"
chmod +x "$SRC_DIR/run-abk-manager.sh"
chmod +x "$DEST_DIR/abk-manager.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$DEST_DIR" >/dev/null 2>&1 || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "Installed ABK Manager to the applications menu."
