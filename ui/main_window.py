"""Main futuristic desktop window for JARVIS (Milestone 1)."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Dict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from ui.styles import JARVIS_DARK_QSS
from ui.widgets import ArcReactorVisualizer, MessageBubble, StateBadge
from voice.audio_manager import list_input_devices


class MainWindow(QMainWindow):
    """JARVIS Desktop Control & Conversation Interface."""

    def __init__(self, assistant: JarvisAssistant, settings: Dict, parent=None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self.settings = settings
        self._press_time = 0.0
        self._toggle_listening_mode = False

        ui_cfg = settings.get("ui", {})
        self.setWindowTitle("J.A.R.V.I.S. — Offline Windows AI Assistant")
        self.resize(int(ui_cfg.get("window_width", 1120)), int(ui_cfg.get("window_height", 740)))
        self.setMinimumSize(900, 620)
        self.setStyleSheet(JARVIS_DARK_QSS)

        self._build_ui()
        self._wire_signals()
        self._populate_microphones()
        self._start_clock()

        app_count = len(self.assistant.command_router.app_handler.list_available_app_names())
        llm_status = self.assistant.conversation_manager.get_llm_status()
        self.add_assistant_message(
            f"J.A.R.V.I.S. Milestone 3 online. Indexed {app_count} PC apps. {llm_status.message} "
            "Speech engine uses studio mic AGC + Hybrid (Google en-IN/te-IN with offline Whisper fallback). "
            "Try voice commands, Telugu/Tenglish, or ask coding/interview questions!"
        )

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("RootContainer")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(12)

        # Header Bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 10, 16, 10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("J.A.R.V.I.S.")
        title_lbl.setObjectName("TitleLabel")
        subtitle_lbl = QLabel("OFFLINE-FIRST WINDOWS VOICE ASSISTANT • MILESTONE 3")
        subtitle_lbl.setObjectName("SubtitleLabel")
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)

        self.state_badge = StateBadge()
        self.mic_status_label = QLabel("MIC: Ready")
        self.mic_status_label.setStyleSheet("color: #7CC4FF; font-weight: 600;")

        self.clock_label = QLabel()
        self.clock_label.setObjectName("ClockLabel")

        self.settings_btn = QPushButton("Settings")
        self.clear_btn = QPushButton("Clear Chat")

        header_layout.addLayout(title_col)
        header_layout.addStretch(1)
        header_layout.addWidget(self.mic_status_label)
        header_layout.addSpacing(12)
        header_layout.addWidget(self.state_badge)
        header_layout.addSpacing(14)
        header_layout.addWidget(self.clock_label)
        header_layout.addSpacing(12)
        header_layout.addWidget(self.clear_btn)
        header_layout.addWidget(self.settings_btn)
        outer.addWidget(header)

        # Main Body Split
        body = QHBoxLayout()
        body.setSpacing(12)

        # Left Telemetry & Voice Core Panel
        left_panel = QFrame()
        left_panel.setObjectName("LeftPanel")
        left_panel.setFixedWidth(360)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(16, 16, 16, 16)
        left_layout.setSpacing(12)

        core_hdr = QLabel("AUDIO CORE")
        core_hdr.setObjectName("SectionHeader")
        left_layout.addWidget(core_hdr)

        self.visualizer = ArcReactorVisualizer()
        left_layout.addWidget(self.visualizer, stretch=1)

        self.transcript_preview = QLabel("Recognized speech will appear here...")
        self.transcript_preview.setObjectName("TranscriptPreview")
        self.transcript_preview.setWordWrap(True)
        self.transcript_preview.setMinimumHeight(48)
        left_layout.addWidget(self.transcript_preview)

        mic_hdr = QLabel("MICROPHONE INPUT")
        mic_hdr.setObjectName("SectionHeader")
        left_layout.addWidget(mic_hdr)

        self.mic_combo = QComboBox()
        left_layout.addWidget(self.mic_combo)

        eng_hdr = QLabel("SPEECH ENGINE")
        eng_hdr.setObjectName("SectionHeader")
        left_layout.addWidget(eng_hdr)

        self.engine_combo = QComboBox()
        self.engine_combo.addItem("Hybrid (Online en-IN/te-IN + Offline Whisper)", "hybrid")
        self.engine_combo.addItem("100% Offline (Whisper / Vosk Only)", "faster_whisper")
        configured_eng = str(self.settings.get("speech_recognition", {}).get("engine", "hybrid"))
        eng_idx = self.engine_combo.findData(configured_eng)
        if eng_idx >= 0:
            self.engine_combo.setCurrentIndex(eng_idx)
        left_layout.addWidget(self.engine_combo)

        lang_hdr = QLabel("SPEECH LANGUAGE")
        lang_hdr.setObjectName("SectionHeader")
        left_layout.addWidget(lang_hdr)

        self.language_combo = QComboBox()
        self.language_combo.addItem("English / Tenglish (Fast & Accurate)", "en")
        self.language_combo.addItem("Telugu → English Commands (te translate)", "te-translate")
        self.language_combo.addItem("Telugu Script (తెలుగు)", "te")
        self.language_combo.addItem("Vosk Offline Telugu (తెలుగు)", "vosk-te")
        self.language_combo.addItem("Auto-Detect (English / Telugu)", "auto")
        configured_mode = str(self.settings.get("speech_recognition", {}).get("language_mode", "en"))
        idx = self.language_combo.findData(configured_mode)
        if idx >= 0:
            self.language_combo.setCurrentIndex(idx)
        left_layout.addWidget(self.language_combo)

        listen_hdr = QLabel("LISTENING MODE")
        listen_hdr.setObjectName("SectionHeader")
        left_layout.addWidget(listen_hdr)

        self.listening_mode_combo = QComboBox()
        self.listening_mode_combo.addItem("Hands-Free: 'Hey Jarvis' Wake Word", "wake_word")
        self.listening_mode_combo.addItem("Hands-Free: Always Listening", "continuous")
        self.listening_mode_combo.addItem("Push to Talk (Click / Ctrl+Space)", "ptt")
        configured_lmode = str(self.settings.get("speech_recognition", {}).get("listening_mode", "wake_word"))
        lidx = self.listening_mode_combo.findData(configured_lmode)
        if lidx >= 0:
            self.listening_mode_combo.setCurrentIndex(lidx)
        left_layout.addWidget(self.listening_mode_combo)

        self.ptt_button = QPushButton("Hands-Free Active (Say 'Hey Jarvis' or Click)")
        self.ptt_button.setObjectName("PrimaryMicButton")
        self.ptt_button.setProperty("listening", False)
        left_layout.addWidget(self.ptt_button)

        self.stop_speaking_btn = QPushButton("Stop Speaking")
        self.stop_speaking_btn.setObjectName("StopButton")
        self.stop_speaking_btn.setEnabled(False)
        left_layout.addWidget(self.stop_speaking_btn)

        # Right Conversation Panel
        chat_panel = QFrame()
        chat_panel.setObjectName("ChatPanel")
        chat_layout = QVBoxLayout(chat_panel)
        chat_layout.setContentsMargins(16, 16, 16, 16)
        chat_layout.setSpacing(10)

        chat_hdr = QLabel("CONVERSATION LOG")
        chat_hdr.setObjectName("SectionHeader")
        chat_layout.addWidget(chat_hdr)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.chat_container = QWidget()
        self.chat_messages_layout = QVBoxLayout(self.chat_container)
        self.chat_messages_layout.setContentsMargins(2, 2, 6, 2)
        self.chat_messages_layout.setSpacing(10)
        self.chat_messages_layout.addStretch(1)
        self.scroll_area.setWidget(self.chat_container)
        chat_layout.addWidget(self.scroll_area, stretch=1)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self.text_input = QLineEdit()
        self.text_input.setObjectName("CommandInput")
        self.text_input.setPlaceholderText("Type a command (e.g., 'open notepad') and press Enter...")
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("SendButton")
        input_row.addWidget(self.text_input, stretch=1)
        input_row.addWidget(self.send_btn)
        chat_layout.addLayout(input_row)

        body.addWidget(left_panel)
        body.addWidget(chat_panel, stretch=1)
        outer.addLayout(body, stretch=1)

        # Bottom Application Status Strip
        status_strip = QFrame()
        status_strip.setObjectName("StatusStrip")
        status_layout = QHBoxLayout(status_strip)
        status_layout.setContentsMargins(14, 7, 14, 7)

        self.status_note_label = QLabel("Initializing offline subsystems...")
        self.status_note_label.setStyleSheet("color: #8FB8E6; font-size: 12px;")
        self.tts_status_label = QLabel("TTS: Offline SAPI5")
        self.tts_status_label.setStyleSheet("color: #64FFDA; font-size: 12px; font-weight: 600;")

        status_layout.addWidget(self.status_note_label, stretch=1)
        status_layout.addWidget(self.tts_status_label)
        outer.addWidget(status_strip)

        # Keyboard shortcut Ctrl+Space toggles Push-to-Talk
        self._ptt_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self._ptt_shortcut.activated.connect(self._toggle_ptt_via_shortcut)

    def _wire_signals(self) -> None:
        self.assistant.state_changed.connect(self._on_state_changed)
        self.assistant.user_message_received.connect(self._on_user_message)
        self.assistant.assistant_message_ready.connect(self.add_assistant_message)
        self.assistant.partial_transcript.connect(self._on_partial_transcript)
        self.assistant.audio_level_changed.connect(self.visualizer.set_audio_level)
        self.assistant.status_note_changed.connect(self.status_note_label.setText)

        self.send_btn.clicked.connect(self._submit_text)
        self.text_input.returnPressed.connect(self._submit_text)
        self.clear_btn.clicked.connect(self._clear_conversation)
        self.stop_speaking_btn.clicked.connect(self.assistant.stop_speaking)
        self.settings_btn.clicked.connect(self._show_settings_info)
        self.mic_combo.currentIndexChanged.connect(self._on_mic_changed)
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        self.listening_mode_combo.currentIndexChanged.connect(self._on_listening_mode_changed)

        self.ptt_button.pressed.connect(self._on_ptt_pressed)
        self.ptt_button.released.connect(self._on_ptt_released)

    def _populate_microphones(self) -> None:
        self.mic_combo.blockSignals(True)
        self.mic_combo.clear()
        self.mic_combo.addItem("System Default Microphone", None)
        devices = list_input_devices()
        for dev in devices:
            self.mic_combo.addItem(f"{dev.name} (#{dev.index})", dev.index)
        if not devices:
            self.mic_status_label.setText("MIC: None detected")
            self.mic_status_label.setStyleSheet("color: #FF5252; font-weight: 600;")
        self.mic_combo.blockSignals(False)

    def _on_mic_changed(self, _idx: int) -> None:
        device_index = self.mic_combo.currentData()
        self.assistant.speech_worker.set_device_index(device_index)
        self.status_note_label.setText(f"Microphone set to: {self.mic_combo.currentText()}")

    def _on_engine_changed(self, _idx: int) -> None:
        engine = str(self.engine_combo.currentData() or "hybrid")
        self.assistant.speech_worker.set_engine_mode(engine)
        self.status_note_label.setText(f"Speech engine set to: {self.engine_combo.currentText()}")

    def _on_language_changed(self, _idx: int) -> None:
        mode = str(self.language_combo.currentData() or "en")
        self.assistant.speech_worker.set_language_mode(mode)
        self.status_note_label.setText(f"Speech language set to: {self.language_combo.currentText()}")

    def _on_listening_mode_changed(self, _idx: int) -> None:
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        self.assistant.speech_worker.set_listening_mode(lmode)
        self.status_note_label.setText(f"Listening mode set to: {self.listening_mode_combo.currentText()}")
        self._refresh_ptt_button_label(self.assistant.state.value == "LISTENING")

    def _start_clock(self) -> None:
        self._update_clock()
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()

    def _update_clock(self) -> None:
        now = datetime.now()
        self.clock_label.setText(now.strftime("%a, %d %b %Y  |  %I:%M:%S %p"))

    def _on_ptt_pressed(self) -> None:
        self._press_time = time.monotonic()
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        if lmode != "ptt":
            if self.assistant.tts_manager.is_speaking():
                self.assistant.stop_speaking()
            self.assistant.speech_worker.open_followup_window(10.0)
            self.transcript_preview.setText("Hearing: \"Yes? Listening for your command...\"")
            return
        if self.assistant.speech_worker.is_listening():
            self._toggle_listening_mode = False
            self.assistant.end_push_to_talk()
            return
        self._toggle_listening_mode = False
        self.assistant.begin_push_to_talk(auto_stop_on_final=False)

    def _on_ptt_released(self) -> None:
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        if lmode != "ptt":
            return
        held_duration = time.monotonic() - self._press_time
        if held_duration >= 0.30:
            # Hold-to-talk release: stop and recognize utterance
            self.assistant.end_push_to_talk()
        else:
            # Quick tap: keep listening until next click or phrase endpoint
            if self.assistant.speech_worker.is_listening():
                self._toggle_listening_mode = True
                self.assistant.speech_worker.set_auto_stop_on_final(True)

    def _toggle_ptt_via_shortcut(self) -> None:
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        if lmode != "ptt":
            self.assistant.speech_worker.open_followup_window(10.0)
            self.transcript_preview.setText("Hearing: \"Yes? Listening for your command...\"")
            return
        if self.assistant.speech_worker.is_listening():
            self.assistant.end_push_to_talk()
        else:
            self.assistant.begin_push_to_talk(auto_stop_on_final=True)

    def _submit_text(self) -> None:
        text = self.text_input.text().strip()
        if not text:
            return
        self.text_input.clear()
        self.assistant.submit_text_command(text)

    def _refresh_ptt_button_label(self, is_listening: bool) -> None:
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        if is_listening:
            self.ptt_button.setText("Listening... Speak Now")
        elif lmode == "wake_word":
            self.ptt_button.setText("Hands-Free Active (Say 'Hey Jarvis' or Click)")
        elif lmode == "continuous":
            self.ptt_button.setText("Hands-Free Always Listening")
        else:
            self.ptt_button.setText("Hold or Click: Push to Talk (Ctrl+Space)")

    def _on_state_changed(self, state: str) -> None:
        self.state_badge.set_state(state)
        self.visualizer.set_state(state)

        is_listening = state == "LISTENING"
        is_speaking = state == "SPEAKING"

        self.ptt_button.setProperty("listening", is_listening)
        self.ptt_button.style().unpolish(self.ptt_button)
        self.ptt_button.style().polish(self.ptt_button)
        self._refresh_ptt_button_label(is_listening)
        lmode = str(self.listening_mode_combo.currentData() or "wake_word")
        self.mic_status_label.setText(
            "MIC: Active" if is_listening else ("MIC: Hands-Free" if lmode != "ptt" else "MIC: Ready")
        )
        self.stop_speaking_btn.setEnabled(is_speaking)

    def _on_partial_transcript(self, text: str) -> None:
        if text:
            self.transcript_preview.setText(f"Hearing: \"{text}\"")
        else:
            self.transcript_preview.setText("Recognized speech will appear here...")

    def _on_user_message(self, text: str, source: str) -> None:
        label = "YOU (VOICE)" if source == "voice" else "YOU (TEXT)"
        self._append_bubble(label, text, is_user=True)

    def add_assistant_message(self, text: str) -> None:
        self._append_bubble("J.A.R.V.I.S.", text, is_user=False)

    def _append_bubble(self, sender: str, text: str, is_user: bool) -> None:
        ts = datetime.now().strftime("%I:%M %p")
        bubble = MessageBubble(sender, text, ts, is_user=is_user)
        # Insert right before the trailing stretch item
        insert_idx = max(0, self.chat_messages_layout.count() - 1)
        self.chat_messages_layout.insertWidget(insert_idx, bubble)
        QTimer.singleShot(25, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        bar = self.scroll_area.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _clear_conversation(self) -> None:
        while self.chat_messages_layout.count() > 1:
            item = self.chat_messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.assistant.clear_conversation()
        self.status_note_label.setText("Conversation and AI context cleared.")

    def _show_settings_info(self) -> None:
        QMessageBox.information(
            self,
            "JARVIS Settings (Milestone 1)",
            "Microphone selection is available directly in the Audio Core panel.\n\n"
            "Full Settings (TTS voice/speed/volume, wake-word, continuous listening, "
            "local Ollama LLM model selector, and custom app mappings) will be added in Milestone 5.",
        )

    def closeEvent(self, event) -> None:
        self.visualizer.stop_animation()
        self.assistant.shutdown()
        super().closeEvent(event)
