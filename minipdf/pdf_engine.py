"""PDF rendering, text-selection extraction, annotation models, and atomic saving."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import pymupdf as fitz
from PySide6.QtGui import QColor, QImage, QPixmap


# ---------------------------------------------------------------------------
# Tool & Palette Constants
# ---------------------------------------------------------------------------

TOOL_TEXT = "text"
TOOL_HIGHLIGHTER = "highlighter"
TOOL_PAINTER = "painter"
TOOL_ERASER = "eraser"

TOOL_DISPLAY_NAMES: Dict[str, str] = {
    TOOL_TEXT: "Text",
    TOOL_HIGHLIGHTER: "Highlighter",
    TOOL_PAINTER: "Pen",
    TOOL_ERASER: "Eraser",
}

COLORS: List[Tuple[str, str]] = [
    ("Red", "#ef4444"),
    ("Yellow", "#facc15"),
    ("Blue", "#3b82f6"),
]

TOOL_SIZES: Dict[str, List[float]] = {
    TOOL_PAINTER: [1.5, 2.5, 4.0, 6.0, 9.0, 14.0],
    TOOL_HIGHLIGHTER: [10.0, 14.0, 18.0, 24.0, 32.0, 42.0],
    TOOL_TEXT: [10.0, 12.0, 14.0, 18.0, 22.0, 28.0],
    TOOL_ERASER: [8.0, 12.0, 18.0, 26.0, 36.0, 48.0],
}

DEFAULT_SIZE_INDEX: Dict[str, int] = {
    TOOL_PAINTER: 1,       # 2.5px
    TOOL_HIGHLIGHTER: 2,   # 18px
    TOOL_TEXT: 2,          # 14pt
    TOOL_ERASER: 2,        # 18px
}


# ---------------------------------------------------------------------------
# Annotation & Undo Models (stored in visual PDF coordinates, 72 DPI)
# ---------------------------------------------------------------------------

RectTuple = Tuple[float, float, float, float]


@dataclass
class StrokeAnnotation:
    page_index: int
    color_hex: str
    width: float
    points: List[Tuple[float, float]] = field(default_factory=list)


@dataclass
class HighlightAnnotation:
    page_index: int
    color_hex: str
    rects: List[RectTuple] = field(default_factory=list)


@dataclass
class TextAnnotation:
    page_index: int
    x: float
    y: float
    text: str
    color_hex: str
    font_size: float
    width: float = 160.0


@dataclass
class UndoAction:
    kind: str  # "add" | "remove"
    page_index: int
    annotation: object


# ---------------------------------------------------------------------------
# PyMuPDF Engine
# ---------------------------------------------------------------------------

class PdfEngine:
    """Encapsulates PyMuPDF document I/O, HiDPI rendering, and text selection."""

    def __init__(self) -> None:
        self._doc: Optional[fitz.Document] = None
        self._path: Optional[Path] = None
        self._words_cache: Dict[int, List[tuple]] = {}

    @property
    def is_open(self) -> bool:
        return self._doc is not None

    @property
    def path(self) -> Optional[Path]:
        return self._path

    @property
    def page_count(self) -> int:
        return len(self._doc) if self._doc is not None else 0

    def open(self, path: str | Path) -> None:
        resolved = Path(path).expanduser().resolve()
        doc = fitz.open(str(resolved))
        self.close()
        self._doc = doc
        self._path = resolved
        self._words_cache.clear()

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None
        self._words_cache.clear()

    def page_size(self, page_index: int) -> Tuple[float, float]:
        assert self._doc is not None
        rect = self._doc[page_index].rect
        return float(rect.width), float(rect.height)

    def render_page(self, page_index: int, zoom: float, dpr: float) -> QPixmap:
        assert self._doc is not None
        page = self._doc[page_index]
        scale = zoom * dpr
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)

        img = QImage(
            pix.samples,
            pix.width,
            pix.height,
            pix.stride,
            QImage.Format.Format_RGB888,
        ).copy()
        qpix = QPixmap.fromImage(img)
        qpix.setDevicePixelRatio(dpr)
        return qpix

    # -- Text-Only Highlighting Selection ----------------------------------

    def _get_words(self, page_index: int) -> List[tuple]:
        if page_index not in self._words_cache:
            assert self._doc is not None
            page = self._doc[page_index]
            raw_words = page.get_text("words")
            rot = page.rotation % 360
            if rot != 0:
                rmat = page.rotation_matrix
                words: List[tuple] = []
                for w in raw_words:
                    r = fitz.Rect(w[0], w[1], w[2], w[3]) * rmat
                    r.normalize()
                    words.append((r.x0, r.y0, r.x1, r.y1, w[4], w[5], w[6], w[7]))
            else:
                words = list(raw_words)
            # Sort in reading order: block_no, line_no, word_no
            words.sort(key=lambda w: (w[5], w[6], w[7]))
            self._words_cache[page_index] = words
        return self._words_cache[page_index]

    def _find_word_near(
        self,
        words: List[tuple],
        x: float,
        y: float,
        max_dx: float = 18.0,
        max_dy: float = 8.0,
    ) -> Optional[int]:
        best_idx: Optional[int] = None
        best_dist = float("inf")

        for idx, w in enumerate(words):
            x0, y0, x1, y1 = w[0], w[1], w[2], w[3]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return idx
            dx = 0.0 if x0 <= x <= x1 else min(abs(x - x0), abs(x - x1))
            dy = 0.0 if y0 <= y <= y1 else min(abs(y - y0), abs(y - y1))
            if dx <= max_dx and dy <= max_dy:
                dist = dx * dx + (dy * 2.5) ** 2
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
        return best_idx

    def select_text_rects(
        self,
        page_index: int,
        start_pt: Tuple[float, float],
        end_pt: Tuple[float, float],
    ) -> List[RectTuple]:
        """Return merged highlight rectangles strictly covering PDF text between two points."""
        if self._doc is None:
            return []

        words = self._get_words(page_index)
        if not words:
            return []

        sx, sy = start_pt
        ex, ey = end_pt

        start_idx = self._find_word_near(words, sx, sy)
        end_idx = self._find_word_near(words, ex, ey)

        selected: List[tuple] = []
        if start_idx is not None and end_idx is not None:
            lo, hi = min(start_idx, end_idx), max(start_idx, end_idx)
            selected = words[lo : hi + 1]
        else:
            # Fallback: words intersecting the drag bounding rectangle
            rx0, rx1 = min(sx, ex), max(sx, ex)
            ry0, ry1 = min(sy, ey), max(sy, ey)
            for w in words:
                x0, y0, x1, y1 = w[0], w[1], w[2], w[3]
                if x1 >= rx0 and x0 <= rx1 and y1 >= ry0 and y0 <= ry1:
                    selected.append(w)

        if not selected:
            return []

        # Merge words on the same visual line into clean continuous highlight boxes
        merged: List[List[float]] = []
        last_line_key: Optional[Tuple[int, int]] = None

        for w in selected:
            x0, y0, x1, y1 = float(w[0]), float(w[1]), float(w[2]), float(w[3])
            line_key = (int(w[5]), int(w[6]))
            if merged and last_line_key == line_key:
                cur = merged[-1]
                cur_h = max(1.0, cur[3] - cur[1])
                w_h = max(1.0, y1 - y0)
                same_y = abs(((cur[1] + cur[3]) * 0.5) - ((y0 + y1) * 0.5)) <= max(cur_h, w_h) * 0.65
                close_x = x0 <= cur[2] + 28.0 and x1 >= cur[0] - 28.0
                if same_y and close_x:
                    cur[0] = min(cur[0], x0)
                    cur[1] = min(cur[1], y0)
                    cur[2] = max(cur[2], x1)
                    cur[3] = max(cur[3], y1)
                    continue
            merged.append([x0, y0, x1, y1])
            last_line_key = line_key

        # Slight vertical padding for crisp visual highlight
        return [(r[0] - 1.0, r[1] - 0.5, r[2] + 1.0, r[3] + 0.5) for r in merged]

    # -- Atomic Zero-Rotation Flattened Save -------------------------------

    def save_atomic(
        self,
        annotations_by_page: Sequence[Sequence[object]],
    ) -> None:
        """Flatten all annotations into the PDF and atomically replace the file."""
        if self._doc is None or self._path is None:
            return

        for page_idx, anns in enumerate(annotations_by_page):
            if not anns:
                continue
            page = self._doc[page_idx]
            page.wrap_contents()
            derot = page.derotation_matrix
            text_rot = page.rotation % 360

            for ann in anns:
                if isinstance(ann, HighlightAnnotation):
                    if not ann.rects:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    shape = page.new_shape()
                    for rx0, ry0, rx1, ry1 in ann.rects:
                        r = fitz.Rect(rx0, ry0, rx1, ry1) * derot
                        r.normalize()
                        shape.draw_rect(r)
                    shape.finish(
                        color=None,
                        fill=rgb,
                        fill_opacity=0.36,
                    )
                    shape.commit(overlay=True)

                elif isinstance(ann, StrokeAnnotation):
                    if not ann.points:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    shape = page.new_shape()
                    pts = [fitz.Point(x, y) * derot for x, y in ann.points]
                    if len(pts) == 1:
                        shape.draw_circle(pts[0], max(0.5, ann.width / 2.0))
                        shape.finish(color=rgb, fill=rgb)
                    else:
                        shape.draw_polyline(pts)
                        shape.finish(
                            color=rgb,
                            width=ann.width,
                            lineCap=1,
                            lineJoin=1,
                        )
                    shape.commit(overlay=True)

                elif isinstance(ann, TextAnnotation):
                    text = ann.text.strip()
                    if not text:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    lines = text.splitlines()
                    line_height = ann.font_size * 1.25
                    for i, line in enumerate(lines):
                        baseline_y = ann.y + ann.font_size * 0.9 + i * line_height
                        pt = fitz.Point(ann.x + 2.0, baseline_y) * derot
                        page.insert_text(
                            pt,
                            line,
                            fontsize=ann.font_size,
                            fontname="helv",
                            color=rgb,
                            rotate=text_rot,
                            overlay=True,
                        )

        tmp_fd, tmp_name = tempfile.mkstemp(
            suffix=".pdf",
            dir=str(self._path.parent),
        )
        os.close(tmp_fd)
        try:
            self._doc.save(tmp_name, garbage=3, deflate=True)
            self._doc.close()
            self._doc = None
            os.replace(tmp_name, self._path)
            self._doc = fitz.open(str(self._path))
            self._words_cache.clear()
        except Exception:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
            if self._doc is None and self._path.exists():
                self._doc = fitz.open(str(self._path))
            raise

    @staticmethod
    def _hex_to_rgb_float(hex_color: str) -> Tuple[float, float, float]:
        c = QColor(hex_color)
        return (c.redF(), c.greenF(), c.blueF())
