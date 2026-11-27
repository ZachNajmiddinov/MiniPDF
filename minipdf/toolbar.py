"""Top-center floating pill toolbar with bespoke vector icons."""

from __future__ import annotations

from typing import Dict, List

from PySide6.QtCore import (
    QEvent,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from .pdf_engine import (
    COLORS,
    TOOL_ERASER,
    TOOL_HIGHLIGHTER,
    TOOL_PAINTER,
    TOOL_TEXT,
)


def make_vector_icon(kind: str, color_hex: str = "#e4e4ea", size: int = 16) -> QIcon:
    """Render a crisp HiDPI custom vector icon using QPainter."""
    dpr = 2.0
    px = int(size * dpr)
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fg = QColor(color_hex)

    if kind == TOOL_TEXT:
        # Unique framed-T text inserter icon
        pen = QPen(fg, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        # Top bar + serifs
        p.drawLine(QPointF(3.0, 3.5), QPointF(13.0, 3.5))
        p.drawLine(QPointF(3.0, 3.5), QPointF(3.0, 5.2))
        p.drawLine(QPointF(13.0, 3.5), QPointF(13.0, 5.2))
        # Stem + base
        p.drawLine(QPointF(8.0, 3.5), QPointF(8.0, 12.8))
        p.drawLine(QPointF(5.8, 12.8), QPointF(10.2, 12.8))
        # Subtle I-beam cursor accent on right
        accent_pen = QPen(QColor(fg.red(), fg.green(), fg.blue(), 150), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(accent_pen)
        p.drawLine(QPointF(13.5, 7.5), QPointF(13.5, 13.0))

    elif kind == TOOL_HIGHLIGHTER:
        # Angled chisel-tip highlighter marker + highlight underline
        pen = QPen(fg, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Marker barrel
        barrel = QPainterPath()
        barrel.moveTo(9.8, 2.2)
        barrel.lineTo(13.6, 6.0)
        barrel.lineTo(7.4, 12.2)
        barrel.lineTo(3.6, 8.4)
        barrel.closeSubpath()
        p.drawPath(barrel)
        # Chisel tip
        tip = QPainterPath()
        tip.moveTo(3.6, 8.4)
        tip.lineTo(7.4, 12.2)
        tip.lineTo(4.2, 13.4)
        tip.lineTo(2.4, 11.6)
        tip.closeSubpath()
        p.fillPath(tip, fg)
        # Soft highlight swipe bar at bottom
        p.setPen(QPen(QColor("#facc15"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(7.2, 13.8), QPointF(13.8, 13.8))

    elif kind == TOOL_PAINTER:
        # Sleek fountain-pen nib icon
        pen = QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Pen body & nib
        nib = QPainterPath()
        nib.moveTo(11.4, 2.2)
        nib.lineTo(13.8, 4.6)
        nib.lineTo(6.4, 12.0)
        nib.lineTo(2.4, 13.6)
        nib.lineTo(4.0, 9.6)
        nib.closeSubpath()
        p.drawPath(nib)
        # Collar line
        p.drawLine(QPointF(9.6, 4.0), QPointF(12.0, 6.4))
        # Nib center dot
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(5.8, 10.2), 1.0, 1.0)

    elif kind == TOOL_ERASER:
        # Angled two-tone geometric eraser block + swipe line
        pen = QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # Outer tilted block
        block = QPainterPath()
        block.moveTo(8.8, 2.6)
        block.lineTo(13.6, 7.4)
        block.lineTo(8.0, 13.0)
        block.lineTo(4.6, 13.0)
        block.lineTo(2.4, 10.8)
        block.closeSubpath()
        p.drawPath(block)
        # Divider between rubber & grip
        p.drawLine(QPointF(5.8, 5.6), QPointF(10.6, 10.4))
        # Subtle filled top grip
        grip = QPainterPath()
        grip.moveTo(8.8, 2.6)
        grip.lineTo(13.6, 7.4)
        grip.lineTo(10.6, 10.4)
        grip.lineTo(5.8, 5.6)
        grip.closeSubpath()
        p.fillPath(grip, QColor(fg.red(), fg.green(), fg.blue(), 65))
        # Baseline
        p.drawLine(QPointF(8.0, 13.0), QPointF(13.6, 13.0))

    elif kind == "focus":
        # Minimalist four-corner focus brackets
        pen = QPen(fg, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        # Top-left
        p.drawLine(QPointF(2.5, 5.8), QPointF(2.5, 2.5))
        p.drawLine(QPointF(2.5, 2.5), QPointF(5.8, 2.5))
        # Top-right
        p.drawLine(QPointF(10.2, 2.5), QPointF(13.5, 2.5))
        p.drawLine(QPointF(13.5, 2.5), QPointF(13.5, 5.8))
        # Bottom-right
        p.drawLine(QPointF(13.5, 10.2), QPointF(13.5, 13.5))
        p.drawLine(QPointF(13.5, 13.5), QPointF(10.2, 13.5))
        # Bottom-left
        p.drawLine(QPointF(5.8, 13.5), QPointF(2.5, 13.5))
        p.drawLine(QPointF(2.5, 13.5), QPointF(2.5, 10.2))

    p.end()
    return QIcon(pm)


class FloatingPillToolbar(QFrame):
    """Compact, semi-transparent floating pill anchored at top-center (y=14px)."""

    tool_selected = Signal(str)
    color_selected = Signal(int)
    focus_toggled = Signal()

    IDLE_OPACITY = 0.64
    HOVER_OPACITY = 0.98

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("FloatingPill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(self.IDLE_OPACITY)
        self.setGraphicsEffect(self._opacity_effect)

        self._fade_anim = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_anim.setDuration(150)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._tool_buttons: Dict[str, QPushButton] = {}
        self._color_buttons: List[QPushButton] = []

        self._build_ui()
        self._apply_styles()

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(5)

        tool_defs = [
            (TOOL_TEXT, "Text (T)"),
            (TOOL_HIGHLIGHTER, "Text Highlighter (H)"),
            (TOOL_PAINTER, "Pen (P)"),
            (TOOL_ERASER, "Eraser (E)"),
        ]
        for tool_id, tip in tool_defs:
            btn = QPushButton(self)
            btn.setObjectName("ToolBtn")
            btn.setCheckable(True)
            btn.setFixedSize(28, 26)
            btn.setIconSize(QSize(16, 16))
            btn.setIcon(make_vector_icon(tool_id, "#d4d4dc", 16))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, tid=tool_id: self.tool_selected.emit(tid))
            layout.addWidget(btn)
            self._tool_buttons[tool_id] = btn

        layout.addWidget(self._make_divider())

        # 3 small clickable color dots (1, 2, 3)
        for idx, (name, hex_color) in enumerate(COLORS):
            dot = QPushButton(self)
            dot.setObjectName("ColorDot")
            dot.setFixedSize(16, 16)
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            dot.setToolTip(f"{name} ({idx + 1})")
            dot.setProperty("hexColor", hex_color)
            dot.clicked.connect(lambda _checked=False, i=idx: self.color_selected.emit(i))
            layout.addWidget(dot)
            self._color_buttons.append(dot)

        layout.addWidget(self._make_divider())

        # Current size indicator ([ / ])
        self.size_label = QLabel("3px", self)
        self.size_label.setObjectName("SizeLabel")
        self.size_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.size_label.setMinimumWidth(34)
        self.size_label.setToolTip("Size ([ / ])")
        layout.addWidget(self.size_label)

        layout.addWidget(self._make_divider())

        # Subtle page counter (1 / 12)
        self.page_label = QLabel("— / —", self)
        self.page_label.setObjectName("PageLabel")
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_label.setMinimumWidth(42)
        self.page_label.setToolTip("Current page")
        layout.addWidget(self.page_label)

        layout.addWidget(self._make_divider())

        # Focus (F11) toggle button
        self.focus_btn = QPushButton(self)
        self.focus_btn.setObjectName("FocusBtn")
        self.focus_btn.setFixedSize(28, 26)
        self.focus_btn.setIconSize(QSize(15, 15))
        self.focus_btn.setIcon(make_vector_icon("focus", "#d4d4dc", 15))
        self.focus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.focus_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.focus_btn.setToolTip("Focus Mode (F11)")
        self.focus_btn.clicked.connect(self.focus_toggled.emit)
        layout.addWidget(self.focus_btn)

    def _make_divider(self) -> QFrame:
        line = QFrame(self)
        line.setObjectName("PillDivider")
        line.setFixedSize(1, 14)
        return line

    def _apply_styles(self) -> None:
        self.setStyleSheet("""
            QFrame#FloatingPill {
                background-color: rgba(22, 22, 26, 228);
                border: 1px solid rgba(255, 255, 255, 28);
                border-radius: 18px;
            }
            QFrame#PillDivider {
                background-color: rgba(255, 255, 255, 26);
                border: none;
            }
            QPushButton#ToolBtn {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 9px;
            }
            QPushButton#ToolBtn:hover {
                background-color: rgba(255, 255, 255, 18);
            }
            QPushButton#ToolBtn:checked {
                background-color: rgba(255, 255, 255, 40);
                border: 1px solid rgba(255, 255, 255, 62);
            }
            QLabel#SizeLabel {
                color: rgba(224, 224, 232, 220);
                font-family: "JetBrains Mono", "Monospace";
                font-size: 11px;
                font-weight: 500;
                padding: 0 2px;
            }
            QLabel#PageLabel {
                color: rgba(182, 182, 194, 215);
                font-family: "Inter", "Cantarell", "Sans Serif";
                font-size: 11px;
                font-weight: 500;
                padding: 0 2px;
            }
            QPushButton#FocusBtn {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 9px;
            }
            QPushButton#FocusBtn:hover {
                background-color: rgba(255, 255, 255, 20);
            }
        """)

    def set_active_tool(self, tool_id: str) -> None:
        for tid, btn in self._tool_buttons.items():
            active = tid == tool_id
            btn.setChecked(active)
            btn.setIcon(make_vector_icon(tid, "#ffffff" if active else "#b8b8c4", 16))

    def set_active_color(self, color_index: int) -> None:
        for idx, dot in enumerate(self._color_buttons):
            hex_color = dot.property("hexColor")
            if idx == color_index:
                dot.setStyleSheet(
                    f"QPushButton#ColorDot {{"
                    f"  background-color: {hex_color};"
                    f"  border: 2px solid #ffffff;"
                    f"  border-radius: 8px;"
                    f"}}"
                )
            else:
                dot.setStyleSheet(
                    f"QPushButton#ColorDot {{"
                    f"  background-color: {hex_color};"
                    f"  border: 2px solid rgba(255, 255, 255, 26);"
                    f"  border-radius: 8px;"
                    f"}}"
                    f"QPushButton#ColorDot:hover {{"
                    f"  border: 2px solid rgba(255, 255, 255, 130);"
                    f"}}"
                )

    def set_size_text(self, text: str) -> None:
        self.size_label.setText(text)
        self.adjustSize()

    def set_page_info(self, current: int, total: int) -> None:
        if total <= 0:
            self.page_label.setText("— / —")
        else:
            self.page_label.setText(f"{current} / {total}")
        self.adjustSize()

    def enterEvent(self, event: QEvent) -> None:
        self._animate_opacity(self.HOVER_OPACITY)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._animate_opacity(self.IDLE_OPACITY)
        super().leaveEvent(event)

    def _animate_opacity(self, target: float) -> None:
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self._opacity_effect.opacity())
        self._fade_anim.setEndValue(target)
        self._fade_anim.start()
