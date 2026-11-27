#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
BIN_DIR="$HOME/.local/bin"
INSTALL_DIR="$DATA_HOME/minipdf"
ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"
APP_DIR="$DATA_HOME/applications"
SET_DEFAULT=false

for arg in "$@"; do
  case "$arg" in
    --set-default)
      SET_DEFAULT=true
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--set-default]"
      echo "  --set-default   Set MiniPDF as the default handler for application/pdf"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

echo "==> Installing MiniPDF into $INSTALL_DIR"
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$ICON_DIR" "$APP_DIR"

# Copy package cleanly (remove stale package files without touching existing venv)
rm -rf "$INSTALL_DIR/minipdf" "$INSTALL_DIR/minipdf.py"
cp -r "$SCRIPT_DIR/minipdf" "$INSTALL_DIR/minipdf"
cp "$SCRIPT_DIR/requirements.txt" "$INSTALL_DIR/requirements.txt"

# Determine Python runtime: prefer system python3 if PySide6 + PyMuPDF are present
PYTHON_BIN=""
if python3 -c "import PySide6, pymupdf" >/dev/null 2>&1; then
  PYTHON_BIN="$(command -v python3)"
  echo "==> Using system Python ($PYTHON_BIN)"
elif [[ -x "$INSTALL_DIR/venv/bin/python" ]] && "$INSTALL_DIR/venv/bin/python" -c "import PySide6, pymupdf" >/dev/null 2>&1; then
  PYTHON_BIN="$INSTALL_DIR/venv/bin/python"
  echo "==> Using existing virtual environment ($PYTHON_BIN)"
else
  echo "==> Creating virtual environment at $INSTALL_DIR/venv and installing dependencies..."
  python3 -m venv --system-site-packages "$INSTALL_DIR/venv"
  "$INSTALL_DIR/venv/bin/pip" install --upgrade -r "$INSTALL_DIR/requirements.txt"
  PYTHON_BIN="$INSTALL_DIR/venv/bin/python"
fi

# Install executable launcher wrapper
cat > "$BIN_DIR/minipdf" <<EOF
#!/usr/bin/env bash
set -euo pipefail
PYTHONPATH="$INSTALL_DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec "$PYTHON_BIN" -m minipdf.main "\$@"
EOF
chmod +x "$BIN_DIR/minipdf"

# Install scalable SVG icon
cp "$SCRIPT_DIR/minipdf/assets/minipdf.svg" "$ICON_DIR/minipdf.svg"
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
fi

# Generate desktop entry
cat > "$APP_DIR/minipdf.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=MiniPDF
Comment=Ultra-minimalist native Linux PDF annotator with Focus Mode
Exec=$BIN_DIR/minipdf %f
Icon=minipdf
Terminal=false
Categories=Office;Viewer;
MimeType=application/pdf;
StartupWMClass=minipdf
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

if [[ "$SET_DEFAULT" == "true" ]]; then
  echo "==> Setting MiniPDF as default PDF viewer..."
  if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default minipdf.desktop application/pdf
  fi
  if command -v gio >/dev/null 2>&1; then
    gio mime application/pdf minipdf.desktop >/dev/null 2>&1 || true
  fi
  # Ensure ~/.config/mimeapps.list records the default cleanly
  mkdir -p "$CONFIG_HOME"
  MIMEAPPS="$CONFIG_HOME/mimeapps.list"
  if [[ ! -f "$MIMEAPPS" ]]; then
    printf "[Default Applications]\napplication/pdf=minipdf.desktop\n" > "$MIMEAPPS"
  elif ! grep -q "^application/pdf=minipdf.desktop$" "$MIMEAPPS"; then
    if grep -q "^\[Default Applications\]" "$MIMEAPPS"; then
      sed -i '/^application\/pdf=/d' "$MIMEAPPS"
      sed -i '/^\[Default Applications\]/a application/pdf=minipdf.desktop' "$MIMEAPPS"
    else
      printf "\n[Default Applications]\napplication/pdf=minipdf.desktop\n" >> "$MIMEAPPS"
    fi
  fi
fi

echo "==> MiniPDF installed successfully! Run 'minipdf --help' to get started."
