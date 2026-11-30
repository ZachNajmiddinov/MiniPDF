"""PDF rendering, text-selection extraction, annotation models, and atomic saving."""

from __future__ import annotations

import json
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

    ANNOT_TITLE = "MiniPDF"
    SUBJECT_PREFIX = "minipdf:"

    def __init__(self) -> None:
        self._doc: Optional[fitz.Document] = None
        self._path: Optional[Path] = None
        self._words_cache: Dict[int, List[tuple]] = {}
        self.loaded_annotations: Dict[int, List[object]] = {}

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
        self.loaded_annotations = self._extract_and_strip_minipdf_annots()

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None
        self._words_cache.clear()
        self.loaded_annotations.clear()

    def _extract_and_strip_minipdf_annots(self) -> Dict[int, List[object]]:
        """Load saved MiniPDF annotations and remove them in-memory to avoid double rendering."""
        result: Dict[int, List[object]] = {}
        if self._doc is None:
            return result

        for page_idx in range(len(self._doc)):
            page = self._doc[page_idx]
            to_delete = []
            page_anns: List[object] = []

            for annot in page.annots() or []:
                info = annot.info or {}
                if info.get("title") != self.ANNOT_TITLE:
                    continue
                subject = info.get("subject", "")
                if not subject.startswith(self.SUBJECT_PREFIX):
                    continue
                try:
                    data = json.loads(subject[len(self.SUBJECT_PREFIX):])
                except Exception:
                    continue

                kind = data.get("type")
                if kind == "highlight":
                    rects = [tuple(float(v) for v in r) for r in data.get("rects", [])]
                    if rects:
                        page_anns.append(
                            HighlightAnnotation(
                                page_index=page_idx,
                                color_hex=str(data.get("color", "#facc15")),
                                rects=rects,  # type: ignore[arg-type]
                            )
                        )
                        to_delete.append(annot)
                elif kind == "stroke":
                    pts = [(float(p[0]), float(p[1])) for p in data.get("points", [])]
                    if pts:
                        page_anns.append(
                            StrokeAnnotation(
                                page_index=page_idx,
                                color_hex=str(data.get("color", "#ef4444")),
                                width=float(data.get("width", 2.5)),
                                points=pts,
                            )
                        )
                        to_delete.append(annot)
                elif kind == "text":
                    text = str(data.get("text", ""))
                    if text.strip():
                        page_anns.append(
                            TextAnnotation(
                                page_index=page_idx,
                                x=float(data.get("x", 0.0)),
                                y=float(data.get("y", 0.0)),
                                text=text,
                                color_hex=str(data.get("color", "#3b82f6")),
                                font_size=float(data.get("font_size", 14.0)),
                                width=float(data.get("width", 160.0)),
                            )
                        )
                        to_delete.append(annot)

            for annot in to_delete:
                page.delete_annot(annot)
            if page_anns:
                result[page_idx] = page_anns

        return result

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

    # -- Atomic Zero-Rotation Persistent Annotation Save -------------------

    def save_atomic(
        self,
        annotations_by_page: Sequence[Sequence[object]],
    ) -> None:
        """Persist annotations as native PDF annotations and atomically replace the file."""
        if self._doc is None or self._path is None:
            return

        for page_idx, anns in enumerate(annotations_by_page):
            page = self._doc[page_idx]
            # Remove any existing MiniPDF annotations on this page before rewriting
            for existing in list(page.annots() or []):
                if (existing.info or {}).get("title") == self.ANNOT_TITLE:
                    page.delete_annot(existing)

            if not anns:
                continue

            derot = page.derotation_matrix
            text_rot = page.rotation % 360

            for ann in anns:
                if isinstance(ann, HighlightAnnotation):
                    if not ann.rects:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    quads = []
                    for rx0, ry0, rx1, ry1 in ann.rects:
                        r = fitz.Rect(rx0, ry0, rx1, ry1) * derot
                        r.normalize()
                        quads.append(r.quad)
                    annot = page.add_highlight_annot(quads)
                    annot.set_colors(stroke=rgb)
                    annot.set_opacity(0.36)
                    payload = {
                        "type": "highlight",
                        "color": ann.color_hex,
                        "rects": [[round(v, 2) for v in r] for r in ann.rects],
                    }
                    annot.set_info(
                        title=self.ANNOT_TITLE,
                        subject=self.SUBJECT_PREFIX + json.dumps(payload, separators=(",", ":")),
                    )
                    annot.update()

                elif isinstance(ann, StrokeAnnotation):
                    if not ann.points:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    derot_pts = [fitz.Point(x, y) * derot for x, y in ann.points]
                    ink_pts = [(float(p.x), float(p.y)) for p in derot_pts]
                    if len(ink_pts) == 1:
                        x0, y0 = ink_pts[0]
                        ink_pts.append((x0 + 0.5, y0 + 0.5))
                    annot = page.add_ink_annot([ink_pts])
                    annot.set_colors(stroke=rgb)
                    annot.set_border(width=max(0.5, float(ann.width)))
                    annot.set_opacity(0.96)
                    payload = {
                        "type": "stroke",
                        "color": ann.color_hex,
                        "width": round(float(ann.width), 2),
                        "points": [[round(x, 2), round(y, 2)] for x, y in ann.points],
                    }
                    annot.set_info(
                        title=self.ANNOT_TITLE,
                        subject=self.SUBJECT_PREFIX + json.dumps(payload, separators=(",", ":")),
                    )
                    annot.update()

                elif isinstance(ann, TextAnnotation):
                    text = ann.text.strip()
                    if not text:
                        continue
                    rgb = self._hex_to_rgb_float(ann.color_hex)
                    lines = text.splitlines() or [text]
                    box_w = max(float(ann.width), max(len(l) for l in lines) * ann.font_size * 0.65 + 16.0)
                    box_h = max(ann.font_size * 1.6, len(lines) * ann.font_size * 1.35 + 8.0)
                    vis_rect = fitz.Rect(ann.x, ann.y, ann.x + box_w, ann.y + box_h)
                    pdf_rect = vis_rect * derot
                    pdf_rect.normalize()
                    annot = page.add_freetext_annot(
                        pdf_rect,
                        text,
                        fontsize=float(ann.font_size),
                        fontname="helv",
                        text_color=rgb,
                        fill_color=None,
                        border_color=None,
                        rotate=text_rot,
                    )
                    payload = {
                        "type": "text",
                        "x": round(float(ann.x), 2),
                        "y": round(float(ann.y), 2),
                        "text": text,
                        "color": ann.color_hex,
                        "font_size": round(float(ann.font_size), 2),
                        "width": round(float(ann.width), 2),
                    }
                    annot.set_info(
                        title=self.ANNOT_TITLE,
                        subject=self.SUBJECT_PREFIX + json.dumps(payload, separators=(",", ":")),
                    )
                    annot.update()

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
            # Keep in-memory base PDF clean so live editable overlays remain interactive
            self.loaded_annotations = self._extract_and_strip_minipdf_annots()
        except Exception:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
            if self._doc is None and self._path.exists():
                self._doc = fitz.open(str(self._path))
                self.loaded_annotations = self._extract_and_strip_minipdf_annots()
            raise

    @staticmethod
    def _hex_to_rgb_float(hex_color: str) -> Tuple[float, float, float]:
        c = QColor(hex_color)
        return (c.redF(), c.greenF(), c.blueF())
