"""Dark futuristic JARVIS QSS stylesheet and theme constants."""

from __future__ import annotations

STATE_COLORS = {
    "IDLE": "#00E5FF",        # Cyan
    "LISTENING": "#00FFA3",   # Electric Mint-Cyan
    "PROCESSING": "#448AFF",  # Electric Blue
    "SPEAKING": "#38BDF8",    # Sky Blue Glow
    "ERROR": "#FF5252",       # Alert Red
}

JARVIS_DARK_QSS = """
QMainWindow, QWidget#RootContainer {
    background-color: #040814;
    color: #E2F1FF;
    font-family: "Segoe UI", "Consolas", sans-serif;
    font-size: 13px;
}

QFrame#HeaderBar, QFrame#LeftPanel, QFrame#ChatPanel, QFrame#StatusStrip {
    background-color: #081022;
    border: 1px solid #12315A;
    border-radius: 12px;
}

QLabel#TitleLabel {
    color: #00E5FF;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 4px;
}

QLabel#SubtitleLabel {
    color: #7FA8D6;
    font-size: 11px;
    letter-spacing: 1px;
}

QLabel#ClockLabel {
    color: #B8DCFF;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 13px;
    font-weight: 600;
}

QLabel#SectionHeader {
    color: #64B5F6;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.5px;
    text-transform: uppercase;
}

QLabel#TranscriptPreview {
    background-color: #050B18;
    border: 1px solid #153866;
    border-radius: 8px;
    padding: 8px 12px;
    color: #9EEFFF;
    font-style: italic;
}

QComboBox {
    background-color: #071329;
    border: 1px solid #1A467A;
    border-radius: 7px;
    padding: 5px 10px;
    color: #D8EEFF;
    min-height: 24px;
}

QComboBox:hover {
    border-color: #00E5FF;
}

QComboBox QAbstractItemView {
    background-color: #081226;
    color: #E2F1FF;
    selection-background-color: #133A6A;
    border: 1px solid #1A467A;
}

QScrollArea {
    background: transparent;
    border: none;
}

QScrollArea > QWidget > QWidget {
    background: transparent;
}

QScrollBar:vertical {
    background: #060D1C;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #1B4B80;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #00E5FF;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QLineEdit#CommandInput {
    background-color: #050C1B;
    border: 1px solid #19457A;
    border-radius: 9px;
    padding: 9px 14px;
    color: #F0F7FF;
    font-size: 13px;
}

QLineEdit#CommandInput:focus {
    border: 1px solid #00E5FF;
}

QPushButton {
    background-color: #0C1F3F;
    border: 1px solid #1D4F8A;
    border-radius: 8px;
    color: #D9F2FF;
    padding: 8px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #122E5C;
    border-color: #00E5FF;
    color: #FFFFFF;
}

QPushButton:pressed {
    background-color: #091830;
}

QPushButton:disabled {
    background-color: #071020;
    border-color: #11233D;
    color: #4A6685;
}

QPushButton#PrimaryMicButton {
    background-color: #082849;
    border: 2px solid #00E5FF;
    border-radius: 12px;
    color: #00E5FF;
    font-size: 14px;
    font-weight: 700;
    padding: 12px 18px;
}

QPushButton#PrimaryMicButton:hover {
    background-color: #0D3966;
}

QPushButton#PrimaryMicButton[listening="true"] {
    background-color: #063D36;
    border-color: #00FFA3;
    color: #00FFA3;
}

QPushButton#StopButton {
    background-color: #2A121B;
    border: 1px solid #B71C1C;
    color: #FF8A80;
}

QPushButton#StopButton:hover:enabled {
    background-color: #3E1826;
    border-color: #FF5252;
    color: #FFFFFF;
}

QPushButton#SendButton {
    background-color: #0B3663;
    border: 1px solid #00B0FF;
    color: #E3F7FF;
    padding: 9px 18px;
}

QPushButton#SendButton:hover {
    background-color: #124B85;
    border-color: #00E5FF;
}
"""
