"""Offline free wake-word and barge-in ('stop') detector powered by local Vosk grammar."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from utils.logger import get_logger

logger = get_logger("voice.wake_word")

_WAKE_WORD_RE = re.compile(
    r"\b(?:hey\s+)?(?:jarvis|jervis|jarves|jarwis|jarvish|javis|tejaavis|sejavis|service|arvees|jeremy|job\s+is)\b",
    re.IGNORECASE,
)

_STOP_PHRASE_RE = re.compile(
    r"\b(?:stop(?:\s+(?:talking|speaking|it|now))?|be\s+quiet|quiet|shut\s+up|hush|silence|cancel|pause)\b",
    re.IGNORECASE,
)

_WAKE_GRAMMAR = json.dumps(
    [
        "hey jarvis",
        "jarvis",
        "ok jarvis",
        "okay jarvis",
        "hi jarvis",
        "hello jarvis",
        "[unk]",
    ]
)

_BARGE_IN_GRAMMAR = json.dumps(
    [
        "stop",
        "stop talking",
        "stop speaking",
        "be quiet",
        "quiet",
        "shut up",
        "cancel",
        "pause",
        "hey jarvis",
        "jarvis",
        "[unk]",
    ]
)

_CONFIRM_GRAMMAR = json.dumps(
    [
        "yes",
        "yeah",
        "yep",
        "yes please",
        "ok",
        "okay",
        "sure",
        "confirm",
        "proceed",
        "no",
        "nope",
        "cancel",
        "stop",
        "abort",
        "[unk]",
    ]
)

_CONFIRM_MATCH_SET = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "yes please",
        "ok",
        "okay",
        "sure",
        "confirm",
        "proceed",
        "no",
        "nope",
        "cancel",
        "stop",
        "abort",
    }
)


def contains_wake_word(text: str) -> bool:
    """Return True if recognized text contains 'Jarvis' or a close phonetic match."""
    return bool(text and _WAKE_WORD_RE.search(text))


def contains_stop_phrase(text: str) -> bool:
    """Return True if recognized text contains a stop/quiet phrase (used by barge-in grammar)."""
    return bool(text and _STOP_PHRASE_RE.search(text))


def is_exact_stop_command(text: str) -> bool:
    """Return True only when the entire utterance is a stop/quiet command."""
    cleaned = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    return bool(cleaned and _STOP_PHRASE_RE.fullmatch(cleaned))


class WakeWordDetector:
    """Lightweight offline Vosk keyword-grammar detector for wake-word and TTS barge-in."""

    def __init__(self, model_path: Path, sample_rate: int = 16000) -> None:
        self.model_path = Path(model_path)
        self.sample_rate = sample_rate
        self._model = None
        self._recognizer = None
        self._barge_recognizer = None
        self._confirm_recognizer = None
        self._load_attempted = False

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def _ensure_loaded(self) -> bool:
        if self._recognizer is not None:
            return True
        if self._load_attempted:
            return False
        self._load_attempted = True

        if not self.model_path.exists() or not any(self.model_path.iterdir()):
            logger.warning("Wake-word Vosk model not found at %s", self.model_path)
            return False

        try:
            from vosk import KaldiRecognizer, Model, SetLogLevel

            SetLogLevel(-1)
            self._model = Model(str(self.model_path))
            self._recognizer = KaldiRecognizer(self._model, self.sample_rate, _WAKE_GRAMMAR)
            self._recognizer.SetWords(False)
            self._barge_recognizer = KaldiRecognizer(self._model, self.sample_rate, _BARGE_IN_GRAMMAR)
            self._barge_recognizer.SetWords(False)
            self._confirm_recognizer = KaldiRecognizer(self._model, self.sample_rate, _CONFIRM_GRAMMAR)
            self._confirm_recognizer.SetWords(False)
            logger.info("Offline WakeWordDetector (wake + barge-in + confirmation grammar) loaded from %s", self.model_path)
            return True
        except Exception as exc:
            logger.warning("Failed to initialize WakeWordDetector: %s", exc)
            return False

    def detect_in_pcm16(self, pcm16_bytes: bytes) -> Optional[str]:
        """Run offline Vosk keyword grammar over a 16 kHz PCM16 utterance and return match if heard."""
        if not pcm16_bytes or not self._ensure_loaded():
            return None
        assert self._recognizer is not None
        self._recognizer.Reset()
        chunk_size = 4000
        for offset in range(0, len(pcm16_bytes), chunk_size):
            self._recognizer.AcceptWaveform(pcm16_bytes[offset : offset + chunk_size])
        payload = json.loads(self._recognizer.FinalResult())
        text = str(payload.get("text", "")).strip()
        if contains_wake_word(text):
            return text
        return None

    def detect_barge_in_pcm16(self, pcm16_bytes: bytes) -> Optional[str]:
        """Detect 'stop' / 'hey jarvis' barge-in during TTS; returns 'stop', 'wake', or None."""
        if not pcm16_bytes or not self._ensure_loaded() or self._barge_recognizer is None:
            return None
        self._barge_recognizer.Reset()
        chunk_size = 4000
        for offset in range(0, len(pcm16_bytes), chunk_size):
            self._barge_recognizer.AcceptWaveform(pcm16_bytes[offset : offset + chunk_size])
        payload = json.loads(self._barge_recognizer.FinalResult())
        text = str(payload.get("text", "")).strip()
        if contains_stop_phrase(text):
            return "stop"
        if contains_wake_word(text):
            return "wake"
        return None

    def detect_confirmation_pcm16(self, pcm16_bytes: bytes) -> Optional[str]:
        """Run constrained offline Vosk confirmation grammar ('yes'/'cancel'/etc.) on short audio."""
        if not pcm16_bytes or not self._ensure_loaded() or self._confirm_recognizer is None:
            return None
        self._confirm_recognizer.Reset()
        chunk_size = 4000
        for offset in range(0, len(pcm16_bytes), chunk_size):
            self._confirm_recognizer.AcceptWaveform(pcm16_bytes[offset : offset + chunk_size])
        payload = json.loads(self._confirm_recognizer.FinalResult())
        text = str(payload.get("text", "")).strip().lower()
        if text in _CONFIRM_MATCH_SET:
            return text
        return None
