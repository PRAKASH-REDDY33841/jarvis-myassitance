"""Milestone 1 unit tests (no microphone hardware required)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np

from commands.applications import ApplicationCommandHandler
from core.assistant import AssistantState, JarvisAssistant
from core.command_router import CommandRouter
from ui.main_window import MainWindow
from utils.helpers import strip_wake_and_fillers
from utils.paths import load_settings
from voice.audio_manager import compute_rms_level, normalize_pcm_to_float32
from voice.speech_recognition import SpeechRecognizerWorker
from voice.text_to_speech import TextToSpeechManager


class _FakeTtsBackend:
    """In-memory mock backend for testing TextToSpeechManager without audio hardware."""

    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.purged = False
        self.closed = False

    def configure(self, voice_name, rate, volume) -> None:
        self.config = (voice_name, rate, volume)

    def speak(self, text: str, cancel_event: threading.Event) -> None:
        if not cancel_event.is_set():
            self.spoken.append(text)

    def purge(self) -> None:
        self.purged = True

    def close(self) -> None:
        self.closed = True


def test_notepad_command_launches_whitelisted_executable() -> None:
    launched = []
    handler = ApplicationCommandHandler(launcher=lambda cmd: launched.append(cmd))

    for phrase in (
        "open notepad please",
        "Hey Jarvis, can you please open notepad right now?",
        "Jarvis launch notepad",
        "open note pad",
    ):
        launched.clear()
        result = handler.handle(phrase)
        assert result.handled is True, f"Failed for phrase: {phrase}"
        assert result.success is True
        assert launched == [["notepad.exe"]]


def test_conversational_phrase_without_launch_verb_does_not_open_notepad() -> None:
    launched = []
    handler = ApplicationCommandHandler(launcher=lambda cmd: launched.append(cmd))

    result = handler.handle("that is not bad at all")
    assert result.handled is False
    assert launched == []


def test_strip_wake_and_fillers() -> None:
    assert strip_wake_and_fillers("Hey Jarvis, can you please open notepad right now?") == "open notepad"
    assert strip_wake_and_fillers("Jarvis, what will you do right now") == "what will you do"
    assert strip_wake_and_fillers("So Jarvis, open youtube.") == "open youtube"
    assert strip_wake_and_fillers("Open youtube, Jarvis!") == "open youtube"


def test_unlisted_command_is_not_executed(tmp_path: Path) -> None:
    launched = []
    programs_dir = tmp_path / "Programs"
    programs_dir.mkdir()
    (programs_dir / "PowerShell 7 (x64).lnk").write_bytes(b"")
    handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[programs_dir],
        include_registry_apps=False,
        include_uwp_apps=False,
    )

    result = handler.handle("open powershell rm -rf")
    assert result.handled is False
    assert result.success is False
    assert launched == []


def test_load_settings_falls_back_on_corrupt_json(tmp_path: Path) -> None:
    bad_file = tmp_path / "settings.json"
    bad_file.write_text("{broken json", encoding="utf-8")

    cfg = load_settings(bad_file)
    assert cfg["assistant_name"] == "JARVIS"
    assert cfg["tts"]["engine"] == "sapi5"


def test_load_settings_merges_partial_overrides(tmp_path: Path) -> None:
    cfg_file = tmp_path / "settings.json"
    cfg_file.write_text(json.dumps({"tts": {"rate": 3}}), encoding="utf-8")

    cfg = load_settings(cfg_file)
    assert cfg["tts"]["rate"] == 3
    assert cfg["tts"]["volume"] == 95


def test_compute_rms_level_and_normalization() -> None:
    assert compute_rms_level(b"") == 0.0
    silence = b"\x00\x00" * 160
    assert compute_rms_level(silence) == 0.0
    loud = b"\xff\x3f" * 160
    assert 0.0 < compute_rms_level(loud) <= 1.0

    # Quiet speech sample should be boosted safely by RMS AGC without clipping
    quiet_samples = (np.sin(np.linspace(0, 8 * np.pi, 400)) * 2000).astype(np.int16)
    raw_peak = float(np.max(np.abs(quiet_samples))) / 32768.0
    norm = normalize_pcm_to_float32(quiet_samples.tobytes())
    assert norm.dtype == np.float32
    assert raw_peak * 2.5 < float(np.max(np.abs(norm))) <= 0.98


def test_speech_recognizer_prevents_duplicate_utterances(tmp_path: Path) -> None:
    worker = SpeechRecognizerWorker(model_path=tmp_path, engine="vosk", duplicate_cooldown_seconds=5.0)
    assert worker._is_duplicate("open notepad") is False
    assert worker._is_duplicate("  Open   Notepad ") is True
    assert worker._is_duplicate("hello jarvis") is False


def test_speech_recognizer_reports_missing_vosk_model(tmp_path: Path) -> None:
    worker = SpeechRecognizerWorker(model_path=tmp_path / "missing_model", engine="vosk")
    errors = []
    worker.error_occurred.connect(errors.append)

    loaded = worker._load_model()
    assert loaded is False
    assert len(errors) == 1
    assert "download_vosk_model.py" in errors[0]


def test_tts_manager_trims_long_text_and_speaks() -> None:
    backend = _FakeTtsBackend()
    tts = TextToSpeechManager(max_spoken_chars=40, backend_factory=lambda: backend)
    try:
        long_text = "This is a very long technical diagnostic output that exceeds forty characters easily."
        tts.speak(long_text)
        deadline = time.monotonic() + 5.0
        while not backend.spoken and time.monotonic() < deadline:
            time.sleep(0.02)
        assert len(backend.spoken) == 1
        assert "check the screen" in backend.spoken[0]
    finally:
        tts.shutdown()
    assert backend.closed is True


def test_assistant_and_main_window_offscreen(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])

    backend = _FakeTtsBackend()
    launched = []
    speech = SpeechRecognizerWorker(model_path=tmp_path / "missing_model", engine="vosk")
    tts = TextToSpeechManager(backend_factory=lambda: backend)
    handler = ApplicationCommandHandler(
        launcher=lambda cmd: launched.append(cmd),
        start_menu_dirs=[],
        include_registry_apps=False,
        include_uwp_apps=False,
    )
    router = CommandRouter(app_handler=handler)
    assistant = JarvisAssistant(speech_worker=speech, tts_manager=tts, command_router=router)
    window = MainWindow(assistant=assistant, settings=load_settings())

    try:
        assert assistant.state == AssistantState.IDLE
        assistant.submit_text_command("Hey Jarvis, open notepad")

        deadline = time.monotonic() + 8.0
        while (not launched or not backend.spoken) and time.monotonic() < deadline:
            time.sleep(0.02)
            app.processEvents()
        assert launched == [["notepad.exe"]]
        assert backend.spoken == ["Opening Notepad."]
    finally:
        window.close()
        app.processEvents()
