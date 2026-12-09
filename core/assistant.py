"""Core JARVIS assistant state machine and Milestone 2 request coordinator."""

from __future__ import annotations

import json
import re
import threading
from enum import Enum
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Signal

from core.command_router import CommandRouter
from core.conversation import ConversationManager
from utils.helpers import format_gentle_thank_you_reply, is_thank_you_phrase, strip_wake_and_fillers
from utils.logger import get_logger
from voice.speech_recognition import SpeechRecognizerWorker
from voice.text_to_speech import TextToSpeechManager
from voice.wake_word import is_exact_stop_command

logger = get_logger("assistant")

_SET_NAME_RE = re.compile(
    r"^(?:please\s+)?(?:my\s+name\s+is|call\s+me|remember\s+(?:that\s+)?my\s+name\s+is|address\s+me\s+as)\s+(.+)$",
    re.IGNORECASE,
)
_ASK_NAME_RE = re.compile(
    r"^(?:what\s+(?:is|'s)\s+my\s+name|who\s+am\s+i|do\s+you\s+know\s+my\s+name)$",
    re.IGNORECASE,
)


class AssistantState(str, Enum):
    """Explicit operational states displayed in the JARVIS desktop UI."""

    IDLE = "IDLE"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


class JarvisAssistant(QObject):
    """Coordinates voice input, safe command routing, and spoken/text responses."""

    state_changed = Signal(str)
    user_message_received = Signal(str, str)       # (text, source)
    assistant_message_ready = Signal(str)          # response_text
    partial_transcript = Signal(str)
    audio_level_changed = Signal(float)
    status_note_changed = Signal(str)
    _response_ready = Signal(str, str)

    def __init__(
        self,
        speech_worker: SpeechRecognizerWorker,
        tts_manager: TextToSpeechManager,
        command_router: Optional[CommandRouter] = None,
        conversation_manager: Optional[ConversationManager] = None,
        user_name: str = "",
        settings_path: Optional[Path] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.speech_worker = speech_worker
        self.tts_manager = tts_manager
        self.command_router = command_router or CommandRouter()
        self.conversation_manager = conversation_manager or ConversationManager(user_name=user_name)
        self.user_name = (user_name or self.conversation_manager.user_name or "").strip()
        if self.user_name and not self.conversation_manager.user_name:
            self.conversation_manager.user_name = self.user_name
        self._settings_path = settings_path
        self._state = AssistantState.IDLE

        self._connect_signals()

    @property
    def state(self) -> AssistantState:
        return self._state

    def _set_state(self, new_state: AssistantState, note: str = "") -> None:
        self._state = new_state
        self.state_changed.emit(new_state.value)
        if note:
            self.status_note_changed.emit(note)

    def _connect_signals(self) -> None:
        self.speech_worker.listening_started.connect(self._on_listening_started)
        self.speech_worker.listening_stopped.connect(self._on_listening_stopped)
        self.speech_worker.wake_word_detected.connect(self._on_wake_word_detected)
        self.speech_worker.barge_in_detected.connect(self._on_barge_in)
        self.speech_worker.partial_text.connect(self.partial_transcript.emit)
        self.speech_worker.final_text.connect(self._on_voice_final_text)
        self.speech_worker.audio_level.connect(self.audio_level_changed.emit)
        self.speech_worker.silence_detected.connect(self._on_silence_detected)
        self.speech_worker.error_occurred.connect(self._on_error)
        self.speech_worker.model_status.connect(self._on_model_status)

        self.tts_manager.speaking_started.connect(self._on_speaking_started)
        self.tts_manager.speaking_finished.connect(self._on_speaking_finished)
        self.tts_manager.tts_error.connect(self._on_error)
        self._response_ready.connect(self._on_response_ready)

    def start(self) -> None:
        """Start background workers."""
        if not self.speech_worker.isRunning():
            self.speech_worker.start()

    def shutdown(self) -> None:
        """Cleanly shut down background audio and TTS threads."""
        self.speech_worker.shutdown()
        self.tts_manager.shutdown()

    def begin_push_to_talk(self, auto_stop_on_final: bool = False) -> None:
        """Start listening on push-to-talk; interrupts any active TTS first."""
        if self.tts_manager.is_speaking():
            self.tts_manager.stop()
        self.speech_worker.set_muted(False)
        self.speech_worker.start_listening(auto_stop_on_final=auto_stop_on_final)

    def end_push_to_talk(self) -> None:
        """Stop listening on push-to-talk release."""
        self.speech_worker.stop_listening()

    def stop_speaking(self) -> None:
        """Stop TTS output immediately."""
        self.tts_manager.stop()
        self.speech_worker.set_muted(False)
        if not self.speech_worker.is_listening():
            self._set_state(AssistantState.IDLE, "Speech stopped.")

    def clear_conversation(self) -> None:
        """Reset conversation history context."""
        self.conversation_manager.clear()

    def submit_text_command(self, text: str) -> None:
        """Handle a text message entered in the UI."""
        self._handle_input(text, source="text")

    def _on_voice_final_text(self, text: str) -> None:
        self._handle_input(text, source="voice")

    def _handle_input(self, raw_text: str, source: str) -> None:
        text = " ".join(raw_text.strip().split())
        if not text:
            return

        logger.info("User input (%s): %s", source, text)
        self.partial_transcript.emit("")
        self.user_message_received.emit(text, source)
        self._set_state(AssistantState.PROCESSING, "Processing request...")

        worker = threading.Thread(
            target=self._process_in_background,
            args=(text,),
            name="JarvisCommandWorker",
            daemon=True,
        )
        worker.start()

    def _process_in_background(self, text: str) -> None:
        try:
            response_text, spoken_text = self._generate_response(text)
        except Exception as exc:
            logger.exception("Command processing failed: %s", exc)
            response_text = f"[Error] Failed to process command: {exc}"
            spoken_text = "Sorry, something went wrong while processing that command."
        self._response_ready.emit(response_text, spoken_text)

    def _on_response_ready(self, response_text: str, spoken_text: str) -> None:
        if response_text == "__STOP_QUIET__":
            self.stop_speaking()
            return
        self.assistant_message_ready.emit(response_text)
        pending = self.command_router.safety.has_pending_action()
        self.speech_worker.set_awaiting_confirmation(pending)
        if pending:
            # Keep hands-free follow-up open so user can say 'yes' or 'cancel' without repeating 'Hey Jarvis'
            self.speech_worker.open_followup_window(14.0)
        self.speech_worker.set_muted(True)
        self.tts_manager.speak(spoken_text or response_text)

    def _save_user_name(self, name: str) -> None:
        self.user_name = name
        self.conversation_manager.user_name = name
        if self._settings_path is None:
            return
        try:
            data = {}
            if self._settings_path.exists():
                data = json.loads(self._settings_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = {}
            data["user_name"] = name
            self._settings_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("Could not persist user_name to %s: %s", self._settings_path, exc)

    def _generate_response(self, text: str) -> tuple[str, str]:
        stripped_cmd = strip_wake_and_fillers(text)
        if is_exact_stop_command(stripped_cmd) or stripped_cmd in ("aapu", "ఆపు"):
            return "__STOP_QUIET__", ""

        name_match = _SET_NAME_RE.match(stripped_cmd)
        if name_match:
            candidate = " ".join(name_match.group(1).strip(" \"'.,!?").split())
            if candidate and candidate.lower() not in ("me", "sir", "madam", "boss"):
                formatted_name = candidate.title()
                self._save_user_name(formatted_name)
                reply = f"Got it, {formatted_name}! I will remember your name and call you {formatted_name}."
                return reply, reply

        if _ASK_NAME_RE.match(stripped_cmd):
            if self.user_name:
                reply = f"Your name is {self.user_name}."
            else:
                reply = "I don't know your name yet. Say 'call me <your name>' and I will remember it."
            return reply, reply

        route_result = self.command_router.route(text)
        if route_result.handled:
            return route_result.response_text, route_result.spoken_text or route_result.response_text

        stripped = strip_wake_and_fillers(text)
        lowered = text.lower()
        name_suffix = f", {self.user_name}" if self.user_name else ""

        if is_thank_you_phrase(text):
            reply = format_gentle_thank_you_reply(self.user_name)
            return reply, reply

        if any(p in lowered for p in ("namaskaram", "ela unnav", "em cheyagalavu", "నమస్కారం", "ఎలా ఉన్నావు", "ఏం చేయగలవు")):
            reply = (
                f"నమస్కారం{name_suffix}! నేను JARVIS. మీరు తెలుగు లేదా ఇంగ్లీష్‌లో మాట్లాడవచ్చు — "
                "ఉదాహరణకు 'YouTube open cheyyi', 'notepad తెరువు', 'time entha', లేదా 'battery entha'. "
                "(Namaskaram! You can speak in Telugu, Tenglish, or English.)"
            )
            spoken = f"Namaskaram{name_suffix}! I am Jarvis. You can speak to me in Telugu, Tenglish, or English."
            return reply, spoken

        if stripped in ("good morning", "good afternoon", "good evening"):
            reply = f"{stripped.title()}{name_suffix}! I am ready whenever you need help."
            return reply, reply

        if stripped == "" or stripped in ("hello", "hi", "hey"):
            reply = f"Yes{name_suffix}, I am ready. You can ask me to open any PC app, browse websites, or check system stats."
            return reply, reply

        if any(
            phrase in stripped or phrase in lowered
            for phrase in (
                "who are you",
                "what can you do",
                "what will you do",
                "what do you do",
                "how can you help",
                "capabilities",
                "help",
            )
        ):
            app_count = len(self.command_router.app_handler.list_available_app_names())
            reply = (
                f"I am JARVIS. Right now I can open {app_count} installed apps on your PC "
                "(try 'open calculator', 'open chrome', 'open vs code', or 'list apps'), "
                "open or search websites ('search youtube for Python', 'open github'), "
                "and run system utilities (time, date, battery, CPU, RAM, disk, volume, lock, shutdown/restart)."
            )
            spoken = (
                f"I am JARVIS. I can open {app_count} applications on your PC, "
                "navigate and search the web, and check system stats like battery, CPU, RAM, disk, and volume."
            )
            return reply, spoken

        return self.conversation_manager.reply(text)

    def _on_listening_started(self) -> None:
        self._set_state(AssistantState.LISTENING, "Listening... Speak now.")

    def _on_wake_word_detected(self) -> None:
        wake_prompt = f"Yes, {self.user_name}?" if self.user_name else "Yes?"
        self._set_state(AssistantState.LISTENING, f"{wake_prompt} Listening for your command...")
        self.speech_worker.open_followup_window(12.0)
        # Brief spoken acknowledgment so user hears JARVIS is awake even on Bluetooth/speakers
        self.speech_worker.set_muted(True)
        self.tts_manager.speak(wake_prompt)

    def _on_barge_in(self, reason: str) -> None:
        """Interrupt active speech immediately when user says 'stop' or speaks over JARVIS."""
        self.tts_manager.stop()
        self.speech_worker.set_muted(False)
        if reason == "stop":
            self._set_state(AssistantState.IDLE, "Stopped speaking.")
            self.partial_transcript.emit("")
        else:
            self.speech_worker.open_followup_window(10.0)
            self._set_state(AssistantState.LISTENING, "Interrupted — listening...")
            self.partial_transcript.emit("Listening for your command...")

    def _on_listening_stopped(self) -> None:
        if self._state == AssistantState.LISTENING:
            self._set_state(AssistantState.IDLE, "Ready.")

    def _on_silence_detected(self) -> None:
        self.partial_transcript.emit("")
        if self._state == AssistantState.LISTENING:
            self._set_state(AssistantState.IDLE, "No speech detected.")

    def _on_speaking_started(self, _text: str) -> None:
        self.speech_worker.set_muted(True)
        self._set_state(AssistantState.SPEAKING, "Speaking response...")

    def _on_speaking_finished(self) -> None:
        pending = self.command_router.safety.has_pending_action()
        self.speech_worker.set_awaiting_confirmation(pending)
        if pending:
            self.speech_worker.open_followup_window(14.0)
        self.speech_worker.set_muted(False)
        if self._state == AssistantState.SPEAKING:
            if self.speech_worker.is_in_followup():
                self.speech_worker.open_followup_window(14.0)
                self._set_state(AssistantState.LISTENING, "Listening for your command...")
            else:
                self._set_state(AssistantState.IDLE, "Ready.")

    def _on_model_status(self, ready: bool, message: str) -> None:
        if ready:
            self.status_note_changed.emit(message)
        else:
            self._set_state(AssistantState.ERROR, message)

    def _on_error(self, message: str) -> None:
        logger.error("Assistant error: %s", message)
        self.speech_worker.set_muted(False)
        self._set_state(AssistantState.ERROR, message)
        self.assistant_message_ready.emit(f"[Error] {message}")
