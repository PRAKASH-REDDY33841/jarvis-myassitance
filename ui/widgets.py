"""Custom PySide6 widgets: animated Arc-Reactor audio visualizer, status badge, and message cards."""

from __future__ import annotations

import math
from typing import List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.styles import STATE_COLORS


class StateBadge(QLabel):
    """Pill badge clearly displaying IDLE, LISTENING, PROCESSING, SPEAKING, or ERROR."""

    def __init__(self, parent=None) -> None:
        super().__init__("IDLE", parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(122)
        self.set_state("IDLE")

    def set_state(self, state: str) -> None:
        upper = state.upper()
        color = STATE_COLORS.get(upper, "#00E5FF")
        self.setText(f"● {upper}")
        self.setStyleSheet(
            f"""
            QLabel {{
                background-color: rgba(8, 22, 46, 220);
                border: 1px solid {color};
                border-radius: 12px;
                color: {color};
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 1.5px;
                padding: 4px 12px;
            }}
            """
        )


class ArcReactorVisualizer(QWidget):
    """Low-CPU ~30 FPS animated circular waveform and state ring."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(250, 250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._state = "IDLE"
        self._target_level = 0.0
        self._smooth_level = 0.0
        self._phase = 0.0
        self._bars: List[float] = [0.1] * 36

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS for smooth, low-CPU animation
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_state(self, state: str) -> None:
        self._state = state.upper()
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, float(level)))

    def stop_animation(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        speed_map = {
            "IDLE": 0.03,
            "LISTENING": 0.11,
            "PROCESSING": 0.17,
            "SPEAKING": 0.13,
            "ERROR": 0.06,
        }
        self._phase = (self._phase + speed_map.get(self._state, 0.04)) % (2 * math.pi)

        if self._state == "SPEAKING":
            synthetic = 0.35 + 0.28 * abs(math.sin(self._phase * 2.3))
            target = max(self._target_level, synthetic)
        elif self._state == "PROCESSING":
            target = 0.25 + 0.15 * abs(math.cos(self._phase * 3.0))
        elif self._state == "IDLE":
            target = 0.06 + 0.04 * abs(math.sin(self._phase))
        else:
            target = self._target_level

        self._smooth_level += (target - self._smooth_level) * 0.28

        bar_count = len(self._bars)
        for i in range(bar_count):
            wave = 0.5 + 0.5 * math.sin(self._phase * 2.0 + (i / bar_count) * 4.0 * math.pi)
            desired = 0.08 + self._smooth_level * (0.35 + 0.65 * wave)
            self._bars[i] += (desired - self._bars[i]) * 0.35

        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)

            w = self.width()
            h = self.height()
            cx = w / 2.0
            cy = h / 2.0
            base_r = min(w, h) * 0.34

            accent = QColor(STATE_COLORS.get(self._state, "#00E5FF"))
            glow = QColor(accent)
            glow.setAlpha(45 + int(self._smooth_level * 70))

            # Ambient radial glow
            grad = QRadialGradient(cx, cy, base_r * 1.45)
            grad.setColorAt(0.0, glow)
            grad.setColorAt(0.7, QColor(accent.red(), accent.green(), accent.blue(), 18))
            grad.setColorAt(1.0, QColor(4, 8, 20, 0))
            painter.setBrush(grad)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(
                int(cx - base_r * 1.45), int(cy - base_r * 1.45), int(base_r * 2.9), int(base_r * 2.9)
            )

            # Outer segmented rotating ring
            outer_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 180), 2.5)
            painter.setPen(outer_pen)
            painter.setBrush(Qt.NoBrush)
            outer_rect_r = base_r * 1.12
            start_deg = int(math.degrees(self._phase) * 16)
            for arc_idx in range(3):
                painter.drawArc(
                    int(cx - outer_rect_r),
                    int(cy - outer_rect_r),
                    int(outer_rect_r * 2),
                    int(outer_rect_r * 2),
                    start_deg + arc_idx * 120 * 16,
                    80 * 16,
                )

            # Inner core circle
            core_r = base_r * (0.62 + 0.08 * self._smooth_level)
            core_pen = QPen(accent, 2.0)
            painter.setPen(core_pen)
            painter.drawEllipse(int(cx - core_r), int(cy - core_r), int(core_r * 2), int(core_r * 2))

            # Radial waveform bars
            bar_pen = QPen(accent, 2.4, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(bar_pen)
            bar_count = len(self._bars)
            for i, mag in enumerate(self._bars):
                angle = (2 * math.pi * i / bar_count) - math.pi / 2.0
                r_in = base_r * 0.72
                r_out = r_in + (base_r * 0.34 * mag)
                x1 = cx + math.cos(angle) * r_in
                y1 = cy + math.sin(angle) * r_in
                x2 = cx + math.cos(angle) * r_out
                y2 = cy + math.sin(angle) * r_out
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))

            # Center state label
            painter.setPen(QColor("#E6F7FF"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
            painter.drawText(
                int(cx - core_r),
                int(cy - 12),
                int(core_r * 2),
                24,
                Qt.AlignCenter,
                self._state,
            )
        finally:
            if painter.isActive():
                painter.end()


class MessageBubble(QFrame):
    """Visually distinct conversation card for User vs JARVIS messages."""

    def __init__(self, sender: str, text: str, timestamp: str, is_user: bool, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)

        bg = "#0D2447" if is_user else "#08172E"
        border = "#1F6FEB" if is_user else "#00B8D4"
        sender_color = "#7CC4FF" if is_user else "#00E5FF"

        self.setStyleSheet(
            f"""
            QFrame {{
                background-color: {bg};
                border: 1px solid {border};
                border-radius: 10px;
                padding: 4px;
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        top_row = QHBoxLayout()
        sender_lbl = QLabel(sender)
        sender_lbl.setStyleSheet(f"color: {sender_color}; font-weight: 700; font-size: 11px; border: none;")
        time_lbl = QLabel(timestamp)
        time_lbl.setStyleSheet("color: #6B8EB5; font-size: 10px; border: none;")
        top_row.addWidget(sender_lbl)
        top_row.addStretch(1)
        top_row.addWidget(time_lbl)

        body_lbl = QLabel(text)
        body_lbl.setWordWrap(True)
        body_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body_lbl.setStyleSheet("color: #EAF5FF; font-size: 13px; border: none;")

        layout.addLayout(top_row)
        layout.addWidget(body_lbl)
