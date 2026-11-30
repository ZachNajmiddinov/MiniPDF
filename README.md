# MiniPDF

Ultra-minimalist native Linux PDF annotator with single-key hotkeys and `F11` Focus Mode.

## Features

- **Editable Text Inserter (`T`)** — Click anywhere to type; placed text stays interactive, movable, resizable, and deletable even after focusing away.
- **Text-Only Highlighter (`H`)** — Snap-selects actual PDF text spans in reading order (no messy freehand highlight blobs).
- **Pen / Painter (`P`)** — Smooth vector ink strokes with a dynamic pen-shaped cursor tinted to your active color.
- **Eraser (`E`)** — Click or sweep to erase strokes, highlights, or text boxes with full undo support.
- **`F11` Focus Mode** — Borderless fullscreen with zero permanent chrome; a 1-second corner badge confirms tool/color switches.
- **Touchpad & Scroll Zoom** — Smooth touchpad pinch-to-zoom (`ZoomNativeGesture` / `QPinchGesture`) and `Ctrl+Scroll`.
- **Persistent Native PDF Saving (`Ctrl+S`)** — Saves highlights, strokes, and text as standard PDF annotations (visible in every PDF viewer) while staying fully editable, movable, resizable, and erasable whenever you reopen the file in MiniPDF. Atomic temp-file replacement + unsaved-changes exit prompt.

## Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `T` | Text Inserter (editable, draggable, resizable) |
| `H` | Text-Selection Highlighter |
| `P` | Pen / Painter (pen cursor) |
| `E` | Eraser |
| `1` / `2` / `3` | Switch color (Red / Yellow / Blue) |
| `[` / `]` | Decrease / increase tool size |
| `F11` | Toggle borderless Focus Mode |
| `Esc` | Deselect active text box |
| `Ctrl+Z` | Undo (additions & erasures) |
| `Ctrl+S` | Save annotations atomically to PDF |
| `Ctrl+O` | Open PDF file |
| `Ctrl+Scroll` / Pinch | Zoom in / out (`Ctrl+0` resets zoom) |

## Quick Install

```bash
git clone https://github.com/ZachNajmiddinov/MiniPDF.git && cd MiniPDF && ./install.sh --set-default
```

Omit `--set-default` if you prefer not to change your default PDF viewer.

### System Dependencies (Optional)

`install.sh` automatically uses system `PySide6` and `PyMuPDF` if available, or creates an isolated virtual environment under `~/.local/share/minipdf/venv` otherwise.

- **Arch Linux**: `sudo pacman -S python pyside6 python-pymupdf`
- **Debian / Ubuntu**: `sudo apt install python3 python3-venv python3-pip`
- **Fedora**: `sudo dnf install python3 python3-pip`

### CLI Usage

```bash
minipdf document.pdf
minipdf --version
minipdf --help
```

### Uninstall

```bash
./uninstall.sh
```

## License

MIT © 2026 Zafarbek Najmiddinov
