"""Interactive PDF page canvas, editable text boxes, custom cursors, and eraser."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QLineEdit, QWidget

from .pdf_engine import (
    HighlightAnnotation,
    PdfEngine,
    RectTuple,
    StrokeAnnotation,
    TOOL_ERASER,
    TOOL_HIGHLIGHTER,
    TOOL_PAINTER,
    TOOL_TEXT,
    TextAnnotation,
)

if TYPE_CHECKING:
    from .main import MiniPDFWindow


# ---------------------------------------------------------------------------
# Custom Tool Cursors
# ---------------------------------------------------------------------------

def make_pen_cursor(color_hex: str) -> QCursor:
    """Create a crisp angled pen cursor whose hotspot is at the pen tip."""
    dpr = 2.0
    size = 24
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    tip_color = QColor(color_hex)

    # Dark outline for visibility on light PDF pages
    body = QPainterPath()
    body.moveTo(16.8, 3.0)
    body.lineTo(21.0, 7.2)
    body.lineTo(8.8, 19.4)
    body.lineTo(2.4, 21.6)
    body.lineTo(4.6, 15.2)
    body.closeSubpath()

    p.setPen(QPen(QColor("#111116"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(QColor("#f8fafc"))
    p.drawPath(body)

    # Colored pen tip
    tip = QPainterPath()
    tip.moveTo(4.6, 15.2)
    tip.lineTo(8.8, 19.4)
    tip.lineTo(2.4, 21.6)
    tip.closeSubpath()
    p.setPen(QPen(QColor("#111116"), 1.1))
    p.setBrush(tip_color)
    p.drawPath(tip)

    # Collar stripe
    p.setPen(QPen(tip_color, 2.0))
    p.drawLine(QPointF(14.0, 5.8), QPointF(18.2, 10.0))

    p.end()
    return QCursor(pm, 2, 22)


def make_eraser_cursor(diameter_px: float) -> QCursor:
    """Create a crisp circular eraser ring cursor centered on the hotspot."""
    d = max(12, min(56, int(round(diameter_px))))
    canvas_size = d + 6
    dpr = 2.0
    pm = QPixmap(int(canvas_size * dpr), int(canvas_size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    center = canvas_size / 2.0
    radius = d / 2.0

    # Soft translucent fill + high-contrast dual ring
    p.setBrush(QColor(255, 255, 255, 45))
    p.setPen(QPen(QColor("#111116"), 2.0))
    p.drawEllipse(QPointF(center, center), radius, radius)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#ef4444"), 1.2, Qt.PenStyle.DashLine))
    p.drawEllipse(QPointF(center, center), max(1.0, radius - 1.0), max(1.0, radius - 1.0))

    p.end()
    hot = canvas_size // 2
    return QCursor(pm, hot, hot)


# ---------------------------------------------------------------------------
# Editable Text Box Widget (stays editable, movable, resizable after blur)
# ---------------------------------------------------------------------------

class EditableTextBox(QWidget):
    """Floating editable text annotation with dashed frame, delete (×) & resize handles."""

    selected_changed = Signal(object, bool)
    delete_requested = Signal(object)
    content_changed = Signal(object)

    HANDLE_RADIUS = 7.5
    PAD = 9  # Outer margin to fit the corner circular handles cleanly

    def __init__(self, annotation: TextAnnotation, zoom: float, parent: QWidget) -> None:
        super().__init__(parent)
        self.annotation = annotation
        self._zoom = zoom
        self._selected = False
        self._hovered = False
        self._dragging = False
        self._resizing = False
        self._drag_origin_global = QPoint()
        self._orig_pdf_pos = (annotation.x, annotation.y)
        self._orig_font_size = annotation.font_size
        self._orig_width = annotation.width

        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.editor = QLineEdit(annotation.text, self)
        self.editor.setFrame(False)
        self.editor.setPlaceholderText("Type text...")
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.returnPressed.connect(self.finish_editing)
        self.editor.installEventFilter(self)

        self._apply_editor_style()
        self.sync_geometry()

    def _apply_editor_style(self) -> None:
        px = max(8, int(round(self.annotation.font_size * self._zoom)))
        self.editor.setStyleSheet(
            f"QLineEdit {{"
            f"  background: transparent;"
            f"  color: {self.annotation.color_hex};"
            f"  border: none;"
            f"  padding: 2px 4px;"
            f"  font-family: 'Sans Serif';"
            f"  font-size: {px}px;"
            f"}}"
        )
        font = QFont("Sans Serif")
        font.setPixelSize(px)
        self.editor.setFont(font)

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self._apply_editor_style()
        self.sync_geometry()

    def sync_geometry(self) -> None:
        z = self._zoom
        px = max(8, int(round(self.annotation.font_size * z)))
        fm = QFontMetrics(self.editor.font())
        text_w = fm.horizontalAdvance(self.annotation.text or "Type text...") + 20
        box_w = max(int(round(self.annotation.width * z)), text_w, 64)
        box_h = max(px + 14, fm.height() + 10)

        total_w = box_w + self.PAD * 2
        total_h = box_h + self.PAD * 2
        x = int(round(self.annotation.x * z)) - self.PAD
        y = int(round(self.annotation.y * z)) - self.PAD

        self.setGeometry(x, y, total_w, total_h)
        self.editor.setGeometry(self.PAD + 2, self.PAD + 2, box_w - 4, box_h - 4)
        self.update()

    def set_selected(self, selected: bool, focus_editor: bool = False) -> None:
        if self._selected != selected:
            self._selected = selected
            self.selected_changed.emit(self, selected)
        if selected and focus_editor:
            self.editor.setFocus()
            self.editor.deselect()
            self.editor.setCursorPosition(len(self.editor.text()))
        elif not selected and self.editor.hasFocus():
            self.editor.clearFocus()
        self.update()

    def finish_editing(self) -> None:
        self.set_selected(False)

    def _on_text_changed(self, text: str) -> None:
        self.annotation.text = text
        self.sync_geometry()
        self.content_changed.emit(self)

    def _frame_rect(self) -> QRectF:
        return QRectF(
            self.PAD,
            self.PAD,
            self.width() - self.PAD * 2,
            self.height() - self.PAD * 2,
        )

    def _delete_btn_center(self) -> QPointF:
        r = self._frame_rect()
        return QPointF(r.right(), r.top())

    def _resize_handle_center(self) -> QPointF:
        r = self._frame_rect()
        return QPointF(r.right(), r.bottom())

    def _hit_circle(self, pos: QPointF, center: QPointF) -> bool:
        return math.hypot(pos.x() - center.x(), pos.y() - center.y()) <= self.HANDLE_RADIUS + 3.0

    # -- Painting (matches dashed box + red × + red resize handle) ---------

    def paintEvent(self, _event) -> None:
        if not self._selected and not self._hovered:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self._frame_rect()

        if self._selected:
            # Dashed red bounding box
            dash_pen = QPen(QColor("#ef4444"), 1.3, Qt.PenStyle.DashLine)
            p.setPen(dash_pen)
            p.setBrush(QColor(255, 255, 255, 20))
            p.drawRoundedRect(rect, 3.0, 3.0)

            # Top-right circular red delete (×) button
            dc = self._delete_btn_center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#dc2626"))
            p.drawEllipse(dc, self.HANDLE_RADIUS, self.HANDLE_RADIUS)
            p.setPen(QPen(QColor("#ffffff"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(dc.x() - 2.8, dc.y() - 2.8), QPointF(dc.x() + 2.8, dc.y() + 2.8))
            p.drawLine(QPointF(dc.x() + 2.8, dc.y() - 2.8), QPointF(dc.x() - 2.8, dc.y() + 2.8))

            # Bottom-right circular red resize handle (⤢)
            rc = self._resize_handle_center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#dc2626"))
            p.drawEllipse(rc, self.HANDLE_RADIUS, self.HANDLE_RADIUS)
            p.setPen(QPen(QColor("#ffffff"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(rc.x() - 2.8, rc.y() - 2.8), QPointF(rc.x() + 2.8, rc.y() + 2.8))
            p.drawLine(QPointF(rc.x() + 0.6, rc.y() + 2.8), QPointF(rc.x() + 2.8, rc.y() + 2.8))
            p.drawLine(QPointF(rc.x() + 2.8, rc.y() + 0.6), QPointF(rc.x() + 2.8, rc.y() + 2.8))
        else:
            # Subtle hover hint when unfocused so user knows it remains editable
            p.setPen(QPen(QColor(239, 68, 68, 125), 1.0, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, 3.0, 3.0)

    # -- Events ------------------------------------------------------------

    def enterEvent(self, event: QEvent) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def eventFilter(self, obj, event: QEvent) -> bool:
        if obj is self.editor:
            if event.type() == QEvent.Type.FocusIn:
                self.set_selected(True, focus_editor=False)
            elif event.type() == QEvent.Type.KeyPress:
                if event.key() == Qt.Key.Key_Escape:  # type: ignore[attr-defined]
                    self.finish_editing()
                    return True
            elif event.type() == QEvent.Type.MouseButtonPress:
                # Clicking text while Eraser tool is active should erase it
                parent = self.parentWidget()
                if isinstance(parent, PdfPageWidget) and parent.viewer.active_tool == TOOL_ERASER:
                    self.delete_requested.emit(self)
                    return True
                self.set_selected(True, focus_editor=False)
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        parent = self.parentWidget()
        if isinstance(parent, PdfPageWidget) and parent.viewer.active_tool == TOOL_ERASER:
            self.delete_requested.emit(self)
            event.accept()
            return

        pos = event.position()
        if self._selected and self._hit_circle(pos, self._delete_btn_center()):
            self.delete_requested.emit(self)
            event.accept()
            return

        if self._selected and self._hit_circle(pos, self._resize_handle_center()):
            self._resizing = True
            self._drag_origin_global = event.globalPosition().toPoint()
            self._orig_font_size = self.annotation.font_size
            self._orig_width = self.annotation.width
            event.accept()
            return

        # Select & begin dragging box
        self.set_selected(True, focus_editor=False)
        self._dragging = True
        self._drag_origin_global = event.globalPosition().toPoint()
        self._orig_pdf_pos = (self.annotation.x, self.annotation.y)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._resizing:
            delta = event.globalPosition().toPoint() - self._drag_origin_global
            dx_pdf = delta.x() / self._zoom
            dy_pdf = delta.y() / self._zoom
            self.annotation.width = max(50.0, self._orig_width + dx_pdf)
            self.annotation.font_size = max(8.0, min(72.0, self._orig_font_size + dy_pdf * 0.45))
            self._apply_editor_style()
            self.sync_geometry()
            self.content_changed.emit(self)
            event.accept()
            return

        if self._dragging:
            delta = event.globalPosition().toPoint() - self._drag_origin_global
            self.annotation.x = max(0.0, self._orig_pdf_pos[0] + delta.x() / self._zoom)
            self.annotation.y = max(0.0, self._orig_pdf_pos[1] + delta.y() / self._zoom)
            self.sync_geometry()
            self.content_changed.emit(self)
            event.accept()
            return

        # Dynamic cursor on handles / border
        if self._selected and self._hit_circle(pos, self._delete_btn_center()):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._selected and self._hit_circle(pos, self._resize_handle_center()):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._dragging = False
        self._resizing = False
        super().mouseReleaseEvent(event)


# ---------------------------------------------------------------------------
# PDF Page Widget
# ---------------------------------------------------------------------------

class PdfPageWidget(QWidget):
    """Renders a single PDF page with text-selection highlighting, pen, eraser, and editable text."""

    annotation_added = Signal(int, object)
    annotation_removed = Signal(int, object)
    dirty_changed = Signal()

    def __init__(
        self,
        engine: PdfEngine,
        page_index: int,
        viewer: "MiniPDFWindow",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self.page_index = page_index
        self.viewer = viewer

        self._pdf_width, self._pdf_height = engine.page_size(page_index)
        self._zoom = viewer.zoom
        self._rendered_zoom: Optional[float] = None
        self._rendered_dpr: Optional[float] = None
        self._pixmap: Optional[QPixmap] = None

        self.annotations: List[object] = []
        self._text_boxes: Dict[int, EditableTextBox] = {}  # id(TextAnnotation) -> widget

        # In-progress interaction states
        self._active_stroke: Optional[StrokeAnnotation] = None
        self._highlight_start: Optional[Tuple[float, float]] = None
        self._highlight_preview_rects: List[RectTuple] = []
        self._erasing = False

        self.setMouseTracking(True)
        self._update_fixed_size()

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self._update_fixed_size()
        for box in self._text_boxes.values():
            box.set_zoom(zoom)
        self.update()

    def _update_fixed_size(self) -> None:
        w = max(1, int(round(self._pdf_width * self._zoom)))
        h = max(1, int(round(self._pdf_height * self._zoom)))
        self.setFixedSize(w, h)

    def invalidate_render(self) -> None:
        self._pixmap = None
        self._rendered_zoom = None
        self.update()

    def needs_rerender(self) -> bool:
        dpr = float(self.devicePixelRatioF())
        if self._pixmap is None or self._rendered_zoom is None or self._rendered_dpr != dpr:
            return True
        return abs(self._rendered_zoom - self._zoom) > 1e-3

    def ensure_rendered(self) -> None:
        if not self.needs_rerender():
            return
        dpr = float(self.devicePixelRatioF())
        self._pixmap = self._engine.render_page(self.page_index, self._zoom, dpr)
        self._rendered_zoom = self._zoom
        self._rendered_dpr = dpr

    def release_render_cache(self) -> None:
        self._pixmap = None
        self._rendered_zoom = None

    def update_cursor(self, tool: str, color_hex: str, size: float) -> None:
        if tool == TOOL_PAINTER:
            self.setCursor(make_pen_cursor(color_hex))
        elif tool == TOOL_ERASER:
            self.setCursor(make_eraser_cursor(size * self._zoom))
        elif tool in (TOOL_TEXT, TOOL_HIGHLIGHTER):
            self.setCursor(Qt.CursorShape.IBeamCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    # -- Annotation Management (for Undo / Redo / Save) --------------------

    def add_annotation_programmatic(self, ann: object) -> None:
        if ann not in self.annotations:
            self.annotations.append(ann)
        if isinstance(ann, TextAnnotation) and id(ann) not in self._text_boxes:
            self._create_text_box_widget(ann, focus=False)
        self.update()

    def remove_annotation_programmatic(self, ann: object) -> None:
        if ann in self.annotations:
            self.annotations.remove(ann)
        if isinstance(ann, TextAnnotation):
            box = self._text_boxes.pop(id(ann), None)
            if box is not None:
                box.deleteLater()
        self.update()

    def clear_all_annotations(self) -> None:
        self.annotations.clear()
        for box in self._text_boxes.values():
            box.deleteLater()
        self._text_boxes.clear()
        self.update()

    def deselect_all_text_boxes(self, prune_empty: bool = True) -> None:
        for ann_id, box in list(self._text_boxes.items()):
            box.set_selected(False)
            if prune_empty and not box.annotation.text.strip():
                self._remove_text_box(box, record_undo=False)

    def _create_text_box_widget(self, ann: TextAnnotation, focus: bool) -> EditableTextBox:
        box = EditableTextBox(ann, self._zoom, self)
        box.selected_changed.connect(self._on_text_box_selected)
        box.delete_requested.connect(lambda b: self._remove_text_box(b, record_undo=True))
        box.content_changed.connect(lambda _b: self.dirty_changed.emit())
        self._text_boxes[id(ann)] = box
        box.show()
        box.raise_()
        if focus:
            box.set_selected(True, focus_editor=True)
        return box

    def _on_text_box_selected(self, active_box: EditableTextBox, selected: bool) -> None:
        if selected:
            for box in list(self._text_boxes.values()):
                if box is not active_box:
                    box.set_selected(False)
                    if not box.annotation.text.strip():
                        self._remove_text_box(box, record_undo=False)

    def _remove_text_box(self, box: EditableTextBox, record_undo: bool) -> None:
        ann = box.annotation
        if ann in self.annotations:
            self.annotations.remove(ann)
        self._text_boxes.pop(id(ann), None)
        box.deleteLater()
        if record_undo and ann.text.strip():
            self.annotation_removed.emit(self.page_index, ann)
        self.update()

    # -- Painting ----------------------------------------------------------

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._pixmap is None:
            self.ensure_rendered()

        if self._pixmap is not None:
            painter.drawPixmap(self.rect(), self._pixmap)
        else:
            painter.fillRect(self.rect(), QColor("#ffffff"))

        # Committed highlights & strokes (TextAnnotations render via EditableTextBox)
        for ann in self.annotations:
            if isinstance(ann, HighlightAnnotation):
                self._draw_highlight(painter, ann.rects, ann.color_hex)
            elif isinstance(ann, StrokeAnnotation):
                self._draw_stroke(painter, ann)

        # Live text-selection highlight preview
        if self._highlight_preview_rects:
            self._draw_highlight(painter, self._highlight_preview_rects, self.viewer.active_color_hex)

        # Live pen stroke
        if self._active_stroke is not None:
            self._draw_stroke(painter, self._active_stroke)

        # Subtle crisp page border
        painter.setPen(QPen(QColor(255, 255, 255, 18), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

    def _draw_highlight(self, painter: QPainter, rects: List[RectTuple], color_hex: str) -> None:
        z = self._zoom
        color = QColor(color_hex)
        color.setAlpha(96)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for rx0, ry0, rx1, ry1 in rects:
            painter.drawRoundedRect(
                QRectF(rx0 * z, ry0 * z, (rx1 - rx0) * z, (ry1 - ry0) * z),
                2.0,
                2.0,
            )

    def _draw_stroke(self, painter: QPainter, ann: StrokeAnnotation) -> None:
        if not ann.points:
            return
        z = self._zoom
        color = QColor(ann.color_hex)
        color.setAlpha(245)
        pen = QPen(
            color,
            max(1.0, ann.width * z),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if len(ann.points) == 1:
            px, py = ann.points[0]
            painter.drawPoint(QPointF(px * z, py * z))
        else:
            path = QPainterPath()
            x0, y0 = ann.points[0]
            path.moveTo(x0 * z, y0 * z)
            for px, py in ann.points[1:]:
                path.lineTo(px * z, py * z)
            painter.drawPath(path)

    # -- Mouse Interaction -------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        # Clicking canvas deselects any active text box (leaving non-empty text editable!)
        self.viewer.deselect_all_text_boxes()

        pos = event.position()
        pdf_x = max(0.0, min(self._pdf_width, pos.x() / self._zoom))
        pdf_y = max(0.0, min(self._pdf_height, pos.y() / self._zoom))

        tool = self.viewer.active_tool
        color_hex = self.viewer.active_color_hex
        size = self.viewer.active_size

        if tool == TOOL_TEXT:
            ann = TextAnnotation(
                page_index=self.page_index,
                x=pdf_x,
                y=max(0.0, pdf_y - size * 0.6),
                text="",
                color_hex=color_hex,
                font_size=size,
                width=120.0,
            )
            self.annotations.append(ann)
            self._create_text_box_widget(ann, focus=True)
            self.annotation_added.emit(self.page_index, ann)

        elif tool == TOOL_HIGHLIGHTER:
            self._highlight_start = (pdf_x, pdf_y)
            self._highlight_preview_rects = self._engine.select_text_rects(
                self.page_index,
                self._highlight_start,
                (pdf_x, pdf_y),
            )
            self.update()

        elif tool == TOOL_PAINTER:
            self._active_stroke = StrokeAnnotation(
                page_index=self.page_index,
                color_hex=color_hex,
                width=size,
                points=[(pdf_x, pdf_y)],
            )
            self.update()

        elif tool == TOOL_ERASER:
            self._erasing = True
            self._erase_at(pdf_x, pdf_y, size / 2.0)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return

        pos = event.position()
        pdf_x = max(0.0, min(self._pdf_width, pos.x() / self._zoom))
        pdf_y = max(0.0, min(self._pdf_height, pos.y() / self._zoom))

        if self._active_stroke is not None:
            last_x, last_y = self._active_stroke.points[-1]
            if (pdf_x - last_x) ** 2 + (pdf_y - last_y) ** 2 >= 0.5:
                self._active_stroke.points.append((pdf_x, pdf_y))
                self.update()

        elif self._highlight_start is not None:
            self._highlight_preview_rects = self._engine.select_text_rects(
                self.page_index,
                self._highlight_start,
                (pdf_x, pdf_y),
            )
            self.update()

        elif self._erasing:
            self._erase_at(pdf_x, pdf_y, self.viewer.active_size / 2.0)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return

        if self._active_stroke is not None:
            stroke = self._active_stroke
            self._active_stroke = None
            self.annotations.append(stroke)
            self.annotation_added.emit(self.page_index, stroke)
            self.update()

        elif self._highlight_start is not None:
            rects = self._highlight_preview_rects
            self._highlight_start = None
            self._highlight_preview_rects = []
            if rects:
                ann = HighlightAnnotation(
                    page_index=self.page_index,
                    color_hex=self.viewer.active_color_hex,
                    rects=rects,
                )
                self.annotations.append(ann)
                self.annotation_added.emit(self.page_index, ann)
            self.update()

        elif self._erasing:
            self._erasing = False

    # -- Eraser Hit Testing ------------------------------------------------

    def _erase_at(self, px: float, py: float, radius: float) -> None:
        removed: List[object] = []

        for ann in list(self.annotations):
            if isinstance(ann, StrokeAnnotation):
                if self._hit_stroke(ann, px, py, radius + ann.width / 2.0):
                    removed.append(ann)
            elif isinstance(ann, HighlightAnnotation):
                if self._hit_highlight(ann, px, py, radius):
                    removed.append(ann)
            elif isinstance(ann, TextAnnotation):
                box = self._text_boxes.get(id(ann))
                if box is not None:
                    r = QRectF(
                        ann.x - radius,
                        ann.y - radius,
                        ann.width + radius * 2,
                        ann.font_size * 1.6 + radius * 2,
                    )
                    if r.contains(QPointF(px, py)):
                        removed.append(ann)

        for ann in removed:
            self.remove_annotation_programmatic(ann)
            self.annotation_removed.emit(self.page_index, ann)

    @staticmethod
    def _hit_highlight(ann: HighlightAnnotation, px: float, py: float, radius: float) -> bool:
        for rx0, ry0, rx1, ry1 in ann.rects:
            if (rx0 - radius) <= px <= (rx1 + radius) and (ry0 - radius) <= py <= (ry1 + radius):
                return True
        return False

    @staticmethod
    def _hit_stroke(ann: StrokeAnnotation, px: float, py: float, tol: float) -> bool:
        pts = ann.points
        if not pts:
            return False
        tol_sq = tol * tol
        if len(pts) == 1:
            dx = px - pts[0][0]
            dy = py - pts[0][1]
            return dx * dx + dy * dy <= tol_sq

        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            if _point_segment_dist_sq(px, py, x1, y1, x2, y2) <= tol_sq:
                return True
        return False


def _point_segment_dist_sq(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    vx = x2 - x1
    vy = y2 - y1
    wx = px - x1
    wy = py - y1
    c1 = vx * wx + vy * wy
    if c1 <= 0.0:
        return wx * wx + wy * wy
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        dx = px - x2
        dy = py - y2
        return dx * dx + dy * dy
    t = c1 / c2
    proj_x = x1 + t * vx
    proj_y = y1 + t * vy
    dx = px - proj_x
    dy = py - proj_y
    return dx * dx + dy * dy
