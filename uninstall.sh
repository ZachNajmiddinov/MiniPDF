#!/usr/bin/env bash
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
BIN_DIR="$HOME/.local/bin"
INSTALL_DIR="$DATA_HOME/minipdf"
ICON_PATH="$DATA_HOME/icons/hicolor/scalable/apps/minipdf.svg"
DESKTOP_PATH="$DATA_HOME/applications/minipdf.desktop"
MIMEAPPS="$CONFIG_HOME/mimeapps.list"

echo "==> Removing MiniPDF..."
rm -f "$BIN_DIR/minipdf"
rm -rf "$INSTALL_DIR"
rm -f "$ICON_PATH"
rm -f "$DESKTOP_PATH"

if [[ -f "$MIMEAPPS" ]]; then
  sed -i '/application\/pdf=minipdf\.desktop/d' "$MIMEAPPS"
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "==> MiniPDF uninstalled cleanly."
