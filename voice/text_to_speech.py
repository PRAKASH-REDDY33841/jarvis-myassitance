"""Offline Text-to-Speech manager using Windows SAPI5 with pyttsx3 fallback."""

from __future__ import annotations

import queue
import threading
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

from utils.logger import get_logger

logger = get_logger("text_to_speech")

SVS_FLAGS_ASYNC = 1
SVS_PURGE_BEFORE_SPEAK = 2


class Sapi5Backend:
    """Thread-local Windows SAPI5 COM speech backend supporting instant interruption."""

    def __init__(self) -> None:
        import pythoncom
        import win32com.client

        self._pythoncom = pythoncom
        self._pythoncom.CoInitialize()
        self._voice = win32com.client.Dispatch("SAPI.SpVoice")

    def list_voices(self) -> List[str]:
        return [v.GetDescription() for v in self._voice.GetVoices()]

    def configure(self, voice_name: Optional[str], rate: int, volume: int) -> None:
        self._voice.Rate = max(-10, min(10, int(rate)))
        self._voice.Volume = max(0, min(100, int(volume)))
        if voice_name:
            for voice in self._voice.GetVoices():
                if voice_name.lower() in voice.GetDescription().lower():
                    self._voice.Voice = voice
                    break

    def speak(self, text: str, cancel_event: threading.Event) -> None:
        if cancel_event.is_set():
            return
        self._voice.Speak(text, SVS_FLAGS_ASYNC)
        while not cancel_event.is_set():
            # Wait in short slices so stop() cancels speech almost immediately
            if self._voice.WaitUntilDone(80):
                break
        if cancel_event.is_set():
            self._voice.Speak("", SVS_PURGE_BEFORE_SPEAK)

    def purge(self) -> None:
        try:
            self._voice.Speak("", SVS_PURGE_BEFORE_SPEAK)
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.purge()
        finally:
            self._pythoncom.CoUninitialize()


class TextToSpeechManager(QObject):
    """Asynchronous, non-blocking offline TTS controller."""

    speaking_started = Signal(str)
    speaking_finished = Signal()
    tts_error = Signal(str)

    def __init__(
        self,
        voice_name: Optional[str] = None,
        rate: int = 1,
        volume: int = 95,
        max_spoken_chars: int = 450,
        backend_factory=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.voice_name = voice_name
        self.rate = rate
        self.volume = volume
        self.max_spoken_chars = max_spoken_chars
        self._backend_factory = backend_factory or Sapi5Backend

        self._queue: queue.Queue[Optional[str]] = queue.Queue()
        self._cancel_event = threading.Event()
        self._running = True
        self._is_speaking = False
        self._lock = threading.Lock()

        self._worker = threading.Thread(target=self._run_loop, name="JarvisTTSWorker", daemon=True)
        self._worker.start()

    def is_speaking(self) -> bool:
        with self._lock:
            return self._is_speaking

    def prepare_spoken_text(self, text: str) -> str:
        """Trim overly long technical replies so spoken output stays natural."""
        cleaned = " ".join(text.strip().split())
        if len(cleaned) <= self.max_spoken_chars:
            return cleaned
        cutoff = cleaned[: self.max_spoken_chars].rsplit(" ", 1)[0].rstrip(".,;:")
        return f"{cutoff}. Please check the screen for the full details."

    def speak(self, text: str, force_full: bool = False) -> None:
        """Queue text to be spoken asynchronously."""
        if not text or not text.strip():
            return
        spoken = " ".join(text.strip().split()) if force_full else self.prepare_spoken_text(text)
        self._cancel_event.clear()
        self._queue.put(spoken)

    def stop(self) -> None:
        """Immediately stop any active speech and discard queued utterances."""
        self._cancel_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def shutdown(self) -> None:
        """Gracefully terminate the TTS worker thread."""
        self._running = False
        self.stop()
        self._queue.put(None)
        self._worker.join(timeout=2.5)

    def _run_loop(self) -> None:
        backend = None
        try:
            backend = self._backend_factory()
            backend.configure(self.voice_name, self.rate, self.volume)
        except Exception as exc:
            msg = f"Offline TTS initialization error: {exc}"
            logger.exception(msg)
            self.tts_error.emit(msg)
            return

        try:
            while self._running:
                try:
                    item = self._queue.get(timeout=0.25)
                except queue.Empty:
                    continue

                if item is None:
                    break

                if self._cancel_event.is_set():
                    backend.purge()
                    continue

                with self._lock:
                    self._is_speaking = True
                self.speaking_started.emit(item)
                try:
                    backend.configure(self.voice_name, self.rate, self.volume)
                    backend.speak(item, self._cancel_event)
                except Exception as exc:
                    msg = f"TTS playback error: {exc}"
                    logger.exception(msg)
                    self.tts_error.emit(msg)
                finally:
                    with self._lock:
                        self._is_speaking = False
                    self.speaking_finished.emit()
        finally:
            try:
                backend.close()
            except Exception:
                pass
