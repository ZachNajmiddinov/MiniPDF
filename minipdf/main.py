"""Main MiniPDF application window, CLI entrypoint, Focus Mode, and touchpad zoom."""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import (
    QEvent,
    QEasingCurve,
    QPropertyAnimation,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QKeyEvent,
    QNativeGestureEvent,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGestureEvent,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPinchGesture,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .canvas import PdfPageWidget
from .pdf_engine import (
    COLORS,
    DEFAULT_SIZE_INDEX,
    PdfEngine,
    TOOL_DISPLAY_NAMES,
    TOOL_ERASER,
    TOOL_HIGHLIGHTER,
    TOOL_PAINTER,
    TOOL_SIZES,
    TOOL_TEXT,
    TextAnnotation,
    UndoAction,
)
from .toolbar import FloatingPillToolbar


# ---------------------------------------------------------------------------
# Focus Mode 1-Second Corner Badge
# ---------------------------------------------------------------------------

class FocusBadge(QFrame):
    """Tiny, non-intrusive 1-second corner badge shown inside Focus Mode."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("FocusBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 11, 5)
        layout.setSpacing(7)

        self._dot = QLabel(self)
        self._dot.setFixedSize(8, 8)
        layout.addWidget(self._dot)

        self._text = QLabel("", self)
        self._text.setObjectName("BadgeText")
        layout.addWidget(self._text)

        self.setStyleSheet("""
            QFrame#FocusBadge {
                background-color: rgba(20, 20, 24, 218);
                border: 1px solid rgba(255, 255, 255, 26);
                border-radius: 11px;
            }
            QLabel#BadgeText {
                color: rgba(242, 242, 247, 235);
                font-family: "Inter", "Cantarell", "Sans Serif";
                font-size: 11px;
                font-weight: 500;
            }
        """)

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(180)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(1000)
        self._hide_timer.timeout.connect(self._start_fade_out)

        self.hide()

    def show_message(self, message: str, dot_color: Optional[str] = None) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()

        if dot_color:
            self._dot.setStyleSheet(
                f"background-color: {dot_color}; border-radius: 4px;"
            )
            self._dot.show()
        else:
            self._dot.hide()

        self._text.setText(message)
        self.adjustSize()
        self.reposition()

        self._opacity_effect.setOpacity(0.95)
        self.show()
        self.raise_()
        self._hide_timer.start()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 18
        x = parent.width() - self.width() - margin
        y = parent.height() - self.height() - margin
        self.move(max(margin, x), max(margin, y))

    def hide_immediately(self) -> None:
        self._hide_timer.stop()
        self._fade_anim.stop()
        self.hide()

    def _start_fade_out(self) -> None:
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self._opacity_effect.opacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        if self._opacity_effect.opacity() <= 0.01:
            self.hide()


# ---------------------------------------------------------------------------
# Main MiniPDF Window
# ---------------------------------------------------------------------------

class MiniPDFWindow(QMainWindow):
    """Minimalist dark-canvas PDF annotator with Floating Pill & F11 Focus Mode."""

    NORMAL_TOP_PADDING = 62
    FOCUS_TOP_PADDING = 24
    MIN_ZOOM = 0.4
    MAX_ZOOM = 4.5

    def __init__(self, pdf_path: Optional[str] = None) -> None:
        super().__init__()
        self.setWindowTitle(__app_name__)
        self.resize(1120, 840)
        self.setAcceptDrops(True)

        icon_path = Path(__file__).parent / "assets" / "minipdf.svg"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._engine = PdfEngine()
        self._page_widgets: List[PdfPageWidget] = []
        self._undo_stack: List[UndoAction] = []
        self._dirty = False

        self.zoom = 1.25
        self.active_tool = TOOL_PAINTER
        self.active_color_index = 0  # Red
        self._size_indices = dict(DEFAULT_SIZE_INDEX)
        self.focus_mode = False
        self._current_page = 1

        self._zoom_render_timer = QTimer(self)
        self._zoom_render_timer.setSingleShot(True)
        self._zoom_render_timer.setInterval(130)
        self._zoom_render_timer.timeout.connect(self._on_zoom_settled)

        self._build_ui()
        self._sync_toolbar_state()

        if pdf_path:
            self.open_pdf(pdf_path)

    # -- Properties --------------------------------------------------------

    @property
    def active_color_name(self) -> str:
        return COLORS[self.active_color_index][0]

    @property
    def active_color_hex(self) -> str:
        return COLORS[self.active_color_index][1]

    @property
    def active_size(self) -> float:
        sizes = TOOL_SIZES[self.active_tool]
        idx = self._size_indices[self.active_tool]
        return sizes[idx]

    @property
    def active_size_label(self) -> str:
        val = self.active_size
        unit = "pt" if self.active_tool == TOOL_TEXT else "px"
        if float(val).is_integer():
            return f"{int(val)}{unit}"
        return f"{val:.1f}{unit}"

    # -- UI Setup ----------------------------------------------------------

    def _build_ui(self) -> None:
        self.setStyleSheet("""
            QMainWindow {
                background-color: #121215;
            }
            QScrollArea {
                background-color: #121215;
                border: none;
            }
            QWidget#PagesContainer {
                background-color: #121215;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 8px;
                margin: 2px;
            }
            QScrollBar::handle:vertical {
                background: rgba(255, 255, 255, 38);
                min-height: 36px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(255, 255, 255, 72);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar:horizontal {
                background: transparent;
                height: 8px;
                margin: 2px;
            }
            QScrollBar::handle:horizontal {
                background: rgba(255, 255, 255, 38);
                min-width: 36px;
                border-radius: 4px;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
            }
        """)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_area.viewport().grabGesture(Qt.GestureType.PinchGesture)
        self.scroll_area.viewport().installEventFilter(self)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.setCentralWidget(self.scroll_area)

        self.grabGesture(Qt.GestureType.PinchGesture)

        self.pages_container = QWidget()
        self.pages_container.setObjectName("PagesContainer")
        self.pages_layout = QVBoxLayout(self.pages_container)
        self.pages_layout.setContentsMargins(24, self.NORMAL_TOP_PADDING, 24, 48)
        self.pages_layout.setSpacing(18)
        self.pages_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_area.setWidget(self.pages_container)

        self.empty_label = QLabel(
            "MiniPDF\n\nDrop a PDF here or press Ctrl+O to open",
            self.pages_container,
        )
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setStyleSheet(
            "color: rgba(170, 170, 185, 170); font-size: 14px; padding-top: 140px;"
        )
        self.pages_layout.addWidget(self.empty_label)

        # Top-center floating pill toolbar
        self.pill = FloatingPillToolbar(self)
        self.pill.tool_selected.connect(self.select_tool)
        self.pill.color_selected.connect(self.select_color)
        self.pill.focus_toggled.connect(self.toggle_focus_mode)
        self.pill.show()

        # 1-second corner badge for Focus Mode
        self.badge = FocusBadge(self)

        self._position_overlays()

    def _position_overlays(self) -> None:
        self.pill.adjustSize()
        px = (self.width() - self.pill.width()) // 2
        self.pill.move(max(8, px), 14)
        self.pill.raise_()
        self.badge.reposition()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._position_overlays()

    # -- Dirty State & Window Title ----------------------------------------

    def has_unsaved_changes(self) -> bool:
        if not self._dirty:
            return False
        for pw in self._page_widgets:
            for ann in pw.annotations:
                if isinstance(ann, TextAnnotation):
                    if ann.text.strip():
                        return True
                else:
                    return True
        return False

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty
        self._update_window_title()

    def _update_window_title(self) -> None:
        if self._engine.path is None:
            self.setWindowTitle(__app_name__)
            return
        prefix = "• " if self.has_unsaved_changes() else ""
        self.setWindowTitle(f"{prefix}{self._engine.path.name} — {__app_name__}")

    def _refresh_all_cursors(self) -> None:
        for pw in self._page_widgets:
            pw.update_cursor(self.active_tool, self.active_color_hex, self.active_size)

    def deselect_all_text_boxes(self, prune_empty: bool = True) -> None:
        for pw in self._page_widgets:
            pw.deselect_all_text_boxes(prune_empty=prune_empty)
        self._update_window_title()

    # -- Document Loading & Saving -----------------------------------------

    def open_pdf_dialog(self) -> None:
        start_dir = str(self._engine.path.parent) if self._engine.path else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open PDF",
            start_dir,
            "PDF Files (*.pdf)",
        )
        if path:
            self.open_pdf(path)

    def open_pdf(self, path: str) -> None:
        resolved = Path(path).expanduser().resolve()
        if not resolved.exists():
            self._show_status_badge(f"File not found: {resolved.name}")
            return

        try:
            self._engine.open(resolved)
        except Exception as exc:
            self._show_status_badge(f"Failed to open PDF: {exc}")
            return

        self._clear_pages()
        self._undo_stack.clear()
        self._set_dirty(False)
        self.empty_label.hide()

        if self._engine.page_count > 0:
            first_w, _ = self._engine.page_size(0)
            if first_w > 0:
                target_w = max(520.0, self.width() - 120.0)
                self.zoom = max(self.MIN_ZOOM, min(2.0, target_w / first_w))

        for i in range(self._engine.page_count):
            pw = PdfPageWidget(self._engine, i, self, self.pages_container)
            pw.update_cursor(self.active_tool, self.active_color_hex, self.active_size)
            pw.annotation_added.connect(self._on_annotation_added)
            pw.annotation_removed.connect(self._on_annotation_removed)
            pw.dirty_changed.connect(self._on_dirty_changed)
            self.pages_layout.addWidget(pw, 0, Qt.AlignmentFlag.AlignHCenter)
            self._page_widgets.append(pw)

        self._current_page = 1
        self.scroll_area.verticalScrollBar().setValue(0)
        self._update_window_title()
        self._update_page_counter()
        self._render_visible_pages()

    def _clear_pages(self) -> None:
        for pw in self._page_widgets:
            self.pages_layout.removeWidget(pw)
            pw.deleteLater()
        self._page_widgets.clear()

    def save_pdf(self) -> bool:
        if not self._engine.is_open:
            return False

        self.deselect_all_text_boxes(prune_empty=True)

        if not self.has_unsaved_changes():
            self._show_status_badge("No changes to save")
            return True

        annotations_by_page = [pw.annotations for pw in self._page_widgets]
        try:
            self._engine.save_atomic(annotations_by_page)
        except Exception as exc:
            self._show_status_badge(f"Save error: {exc}")
            return False

        self._undo_stack.clear()
        for pw in self._page_widgets:
            pw.clear_all_annotations()
            pw.invalidate_render()
        self._set_dirty(False)
        self._render_visible_pages()
        self._show_status_badge("Saved")
        return True

    # -- Tool / Color / Size / Undo / Focus Actions ------------------------

    def select_tool(self, tool_id: str) -> None:
        if tool_id not in TOOL_DISPLAY_NAMES:
            return
        self.active_tool = tool_id
        self._refresh_all_cursors()
        self._sync_toolbar_state()
        if self.focus_mode:
            self._show_tool_badge()

    def select_color(self, index: int) -> None:
        if not (0 <= index < len(COLORS)):
            return
        self.active_color_index = index
        self._refresh_all_cursors()
        self._sync_toolbar_state()
        if self.focus_mode:
            self._show_tool_badge()

    def change_size(self, delta: int) -> None:
        sizes = TOOL_SIZES[self.active_tool]
        cur = self._size_indices[self.active_tool]
        nxt = max(0, min(len(sizes) - 1, cur + delta))
        if nxt != cur:
            self._size_indices[self.active_tool] = nxt
            self._refresh_all_cursors()
            self._sync_toolbar_state()
        if self.focus_mode:
            self._show_tool_badge(include_size=True)

    def undo(self) -> None:
        if not self._undo_stack:
            return
        action = self._undo_stack.pop()
        if 0 <= action.page_index < len(self._page_widgets):
            pw = self._page_widgets[action.page_index]
            if action.kind == "add":
                pw.remove_annotation_programmatic(action.annotation)
            elif action.kind == "remove":
                pw.add_annotation_programmatic(action.annotation)
        self._update_window_title()
        if self.focus_mode:
            self._show_status_badge("Undo")

    def toggle_focus_mode(self) -> None:
        self.focus_mode = not self.focus_mode
        if self.focus_mode:
            self.pill.hide()
            self.pages_layout.setContentsMargins(24, self.FOCUS_TOP_PADDING, 24, 48)
            self.showFullScreen()
            self._show_tool_badge()
        else:
            self.badge.hide_immediately()
            self.pages_layout.setContentsMargins(24, self.NORMAL_TOP_PADDING, 24, 48)
            self.showNormal()
            self.pill.show()
            self._position_overlays()

    def _sync_toolbar_state(self) -> None:
        self.pill.set_active_tool(self.active_tool)
        self.pill.set_active_color(self.active_color_index)
        self.pill.set_size_text(self.active_size_label)
        self._position_overlays()

    def _show_tool_badge(self, include_size: bool = False) -> None:
        tool_name = TOOL_DISPLAY_NAMES[self.active_tool]
        if self.active_tool == TOOL_ERASER:
            msg = f"{tool_name} • {self.active_size_label}" if include_size else tool_name
            self.badge.show_message(msg, dot_color=None)
            return

        msg = f"{tool_name} • {self.active_color_name}"
        if include_size:
            msg += f" • {self.active_size_label}"
        self.badge.show_message(msg, dot_color=self.active_color_hex)

    def _show_status_badge(self, message: str) -> None:
        self.badge.show_message(message, dot_color=None)

    def _on_annotation_added(self, page_index: int, ann: object) -> None:
        self._undo_stack.append(UndoAction("add", page_index, ann))
        self._set_dirty(True)

    def _on_annotation_removed(self, page_index: int, ann: object) -> None:
        self._undo_stack.append(UndoAction("remove", page_index, ann))
        self._set_dirty(True)

    def _on_dirty_changed(self) -> None:
        self._set_dirty(True)

    # -- Zoom & Scroll Management ------------------------------------------

    def adjust_zoom(
        self,
        factor: float,
        anchor_vp: Optional[tuple[float, float]] = None,
    ) -> None:
        if not self._page_widgets or factor <= 0:
            return
        old_zoom = self.zoom
        new_zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, old_zoom * factor))
        if abs(new_zoom - old_zoom) < 1e-4:
            return

        vp = self.scroll_area.viewport()
        vbar = self.scroll_area.verticalScrollBar()
        hbar = self.scroll_area.horizontalScrollBar()

        if anchor_vp is None:
            ax, ay = vp.width() * 0.5, vp.height() * 0.5
        else:
            ax, ay = anchor_vp

        # Preserve exact content point under the cursor/viewport anchor
        content_x = hbar.value() + ax
        content_y = vbar.value() + ay
        top_pad = self.pages_layout.contentsMargins().top()
        scale_ratio = new_zoom / old_zoom

        self.zoom = new_zoom

        # Resize all pages smoothly using their cached pixmap (zero PyMuPDF lag)
        self.pages_container.setUpdatesEnabled(False)
        for pw in self._page_widgets:
            pw.set_zoom(self.zoom)
        self.pages_layout.activate()
        self.pages_container.adjustSize()
        self.pages_container.setUpdatesEnabled(True)

        # Immediately update scrollbars in the same frame (no 1-frame jump)
        new_content_x = content_x * scale_ratio
        new_content_y = top_pad + (content_y - top_pad) * scale_ratio

        vbar.blockSignals(True)
        hbar.blockSignals(True)
        hbar.setValue(int(round(new_content_x - ax)))
        vbar.setValue(int(round(new_content_y - ay)))
        vbar.blockSignals(False)
        hbar.blockSignals(False)

        self._update_page_counter()
        self.pages_container.update()

        # Debounce crisp HiDPI re-rendering until gesture settles
        self._zoom_render_timer.start()

    def _on_zoom_settled(self) -> None:
        if self.active_tool == TOOL_ERASER:
            self._refresh_all_cursors()
        self._render_visible_pages()

    def _on_scroll(self, _value: int) -> None:
        self._update_page_counter()
        if not self._zoom_render_timer.isActive():
            self._render_visible_pages()

    def _update_page_counter(self) -> None:
        total = len(self._page_widgets)
        if total == 0:
            self.pill.set_page_info(0, 0)
            self._position_overlays()
            return

        scroll_y = self.scroll_area.verticalScrollBar().value()
        viewport_mid = scroll_y + self.scroll_area.viewport().height() * 0.35

        current = 1
        for idx, pw in enumerate(self._page_widgets):
            top = pw.y()
            bottom = top + pw.height()
            if top <= viewport_mid <= bottom:
                current = idx + 1
                break
            if top > viewport_mid:
                current = max(1, idx)
                break
            current = idx + 1

        if current != self._current_page or self.pill.page_label.text() == "— / —":
            self._current_page = current
            self.pill.set_page_info(current, total)
            self._position_overlays()

    def _render_visible_pages(self) -> None:
        if not self._page_widgets:
            return
        scroll_y = self.scroll_area.verticalScrollBar().value()
        vh = self.scroll_area.viewport().height()
        vis_top = scroll_y - vh
        vis_bottom = scroll_y + vh * 2

        for pw in self._page_widgets:
            top = pw.y()
            bottom = top + pw.height()
            if bottom >= vis_top and top <= vis_bottom:
                if pw.needs_rerender():
                    pw.ensure_rendered()
                    pw.update()
            elif len(self._page_widgets) > 15:
                pw.release_render_cache()

    # -- Events: Touchpad Pinch, Ctrl+Scroll, Hotkeys, Close Prompt --------

    def event(self, ev: QEvent) -> bool:
        if ev.type() == QEvent.Type.NativeGesture:
            if self._handle_native_gesture(ev):  # type: ignore[arg-type]
                return True
        elif ev.type() == QEvent.Type.Gesture:
            if self._handle_pinch_gesture(ev):  # type: ignore[arg-type]
                return True
        return super().event(ev)

    def eventFilter(self, obj, event: QEvent) -> bool:
        if obj is self.scroll_area.viewport():
            etype = event.type()
            if etype == QEvent.Type.Wheel:
                wheel_event: QWheelEvent = event  # type: ignore[assignment]
                if wheel_event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    pixel_y = wheel_event.pixelDelta().y()
                    angle_y = wheel_event.angleDelta().y()
                    if pixel_y != 0:
                        factor = math.exp(pixel_y * 0.0045)
                    elif angle_y != 0:
                        factor = math.exp(angle_y * 0.0012)
                    else:
                        factor = 1.0
                    if abs(factor - 1.0) > 1e-4:
                        pos = wheel_event.position()
                        self.adjust_zoom(factor, (pos.x(), pos.y()))
                    return True
            elif etype == QEvent.Type.NativeGesture:
                if self._handle_native_gesture(event):  # type: ignore[arg-type]
                    return True
            elif etype == QEvent.Type.Gesture:
                if self._handle_pinch_gesture(event):  # type: ignore[arg-type]
                    return True
        return super().eventFilter(obj, event)

    def _handle_native_gesture(self, event: QNativeGestureEvent) -> bool:
        if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            val = float(event.value())
            factor = max(0.7, min(1.4, math.exp(val)))
            vp_pos = self.scroll_area.viewport().mapFromGlobal(event.globalPosition().toPoint())
            self.adjust_zoom(factor, (float(vp_pos.x()), float(vp_pos.y())))
            event.accept()
            return True
        return False

    def _handle_pinch_gesture(self, event: QGestureEvent) -> bool:
        gesture = event.gesture(Qt.GestureType.PinchGesture)
        if isinstance(gesture, QPinchGesture):
            sf = float(gesture.scaleFactor())
            if sf > 0 and abs(sf - 1.0) > 1e-4:
                self.adjust_zoom(sf)
            event.accept()
            return True
        return False

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()

        # F11 always toggles Focus Mode
        if key == Qt.Key.Key_F11:
            self.toggle_focus_mode()
            event.accept()
            return

        if key == Qt.Key.Key_Escape:
            self.deselect_all_text_boxes(prune_empty=True)
            event.accept()
            return

        # Ctrl shortcuts
        if mods & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_Z:
                self.undo()
                event.accept()
                return
            if key == Qt.Key.Key_S:
                self.save_pdf()
                event.accept()
                return
            if key == Qt.Key.Key_O:
                self.open_pdf_dialog()
                event.accept()
                return
            if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.adjust_zoom(1.15)
                event.accept()
                return
            if key == Qt.Key.Key_Minus:
                self.adjust_zoom(1.0 / 1.15)
                event.accept()
                return
            if key == Qt.Key.Key_0:
                self.zoom = 1.25
                for pw in self._page_widgets:
                    pw.set_zoom(self.zoom)
                self._refresh_all_cursors()
                self._render_visible_pages()
                event.accept()
                return

        # Do not intercept single-key hotkeys while typing in an editable text box
        if isinstance(QApplication.focusWidget(), QLineEdit):
            super().keyPressEvent(event)
            return

        if not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            if key == Qt.Key.Key_T:
                self.select_tool(TOOL_TEXT)
                event.accept()
                return
            if key == Qt.Key.Key_H:
                self.select_tool(TOOL_HIGHLIGHTER)
                event.accept()
                return
            if key == Qt.Key.Key_P:
                self.select_tool(TOOL_PAINTER)
                event.accept()
                return
            if key == Qt.Key.Key_E:
                self.select_tool(TOOL_ERASER)
                event.accept()
                return
            if key == Qt.Key.Key_1:
                self.select_color(0)
                event.accept()
                return
            if key == Qt.Key.Key_2:
                self.select_color(1)
                event.accept()
                return
            if key == Qt.Key.Key_3:
                self.select_color(2)
                event.accept()
                return
            if key == Qt.Key.Key_BracketLeft:
                self.change_size(-1)
                event.accept()
                return
            if key == Qt.Key.Key_BracketRight:
                self.change_size(1)
                event.accept()
                return

        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.deselect_all_text_boxes(prune_empty=True)
        if not self.has_unsaved_changes():
            self._engine.close()
            event.accept()
            return

        box = QMessageBox(self)
        box.setWindowTitle("Unsaved Changes")
        box.setText("You have unsaved annotations.")
        box.setInformativeText("Do you want to save your changes before exiting?")
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        box.setStyleSheet("""
            QMessageBox {
                background-color: #18181c;
                color: #f1f1f5;
            }
            QLabel {
                color: #f1f1f5;
            }
            QPushButton {
                background-color: #27272e;
                color: #f1f1f5;
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 6px;
                padding: 5px 14px;
                min-width: 72px;
            }
            QPushButton:hover {
                background-color: #34343e;
            }
        """)

        choice = box.exec()
        if choice == QMessageBox.StandardButton.Save:
            if self.save_pdf():
                self._engine.close()
                event.accept()
            else:
                event.ignore()
        elif choice == QMessageBox.StandardButton.Discard:
            self._engine.close()
            event.accept()
        else:
            event.ignore()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".pdf"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".pdf"):
                self.open_pdf(local)
                event.acceptProposedAction()
                return


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="minipdf",
        description="MiniPDF — Ultra-minimalist native Linux PDF annotator with Focus Mode.",
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=None,
        help="Optional PDF file to open on startup",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"{__app_name__} {__version__}",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    app = QApplication([sys.argv[0]])
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("minipdf")

    window = MiniPDFWindow(args.file)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
