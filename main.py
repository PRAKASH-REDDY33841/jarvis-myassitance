"""Application entry point for JARVIS — Offline-First Windows AI Voice Assistant."""

from __future__ import annotations

import os
import signal
import sys

os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ai.ollama_client import OllamaClient
from core.assistant import JarvisAssistant
from core.command_router import CommandRouter
from core.conversation import ConversationManager
from ui.main_window import MainWindow
from utils.logger import get_logger
from utils.paths import SETTINGS_FILE, ensure_directories, load_settings, resolve_project_path
from voice.speech_recognition import SpeechRecognizerWorker
from voice.text_to_speech import TextToSpeechManager


def main() -> int:
    ensure_directories()
    logger = get_logger("main")
    settings = load_settings()

    app = QApplication(sys.argv)
    app.setApplicationName("JARVIS")

    audio_cfg = settings.get("audio", {})
    stt_cfg = settings.get("speech_recognition", {})
    tts_cfg = settings.get("tts", {})
    apps_cfg = settings.get("applications", {})
    ai_cfg = settings.get("ai", {})

    vosk_model_path = resolve_project_path(
        stt_cfg.get("vosk_model_path", stt_cfg.get("model_path", "models/vosk-model-small-en-in-0.4"))
    )
    whisper_models_dir = resolve_project_path(stt_cfg.get("whisper_models_dir", "models/whisper"))

    speech_worker = SpeechRecognizerWorker(
        model_path=vosk_model_path,
        engine=str(stt_cfg.get("engine", "hybrid")),
        whisper_model_name=str(stt_cfg.get("whisper_model", "base")),
        whisper_compute_type=str(stt_cfg.get("whisper_compute_type", "int8")),
        whisper_models_dir=whisper_models_dir,
        language_mode=str(stt_cfg.get("language_mode", "en")),
        listening_mode=str(stt_cfg.get("listening_mode", "wake_word")),
        custom_vocabulary=stt_cfg.get("custom_vocabulary", []),
        sample_rate=int(audio_cfg.get("sample_rate", 16000)),
        block_size=int(audio_cfg.get("block_size", 1600)),
        device_index=audio_cfg.get("input_device_index"),
        duplicate_cooldown_seconds=float(audio_cfg.get("duplicate_cooldown_seconds", 1.5)),
        silence_threshold=float(audio_cfg.get("silence_threshold", 0.015)),
        end_of_speech_silence_seconds=float(audio_cfg.get("end_of_speech_silence_seconds", 1.2)),
    )

    tts_manager = TextToSpeechManager(
        voice_name=tts_cfg.get("voice_name"),
        rate=int(tts_cfg.get("rate", 1)),
        volume=int(tts_cfg.get("volume", 95)),
        max_spoken_chars=int(tts_cfg.get("max_spoken_chars", 450)),
    )

    command_router = CommandRouter(
        custom_app_mappings=apps_cfg.get("mappings", {}),
        default_chrome_profile=apps_cfg.get("default_chrome_profile"),
        auto_close_whatsapp=bool(apps_cfg.get("auto_close_whatsapp", False)),
        auto_close_notepad=bool(apps_cfg.get("auto_close_notepad", False)),
        auto_close_delay_seconds=float(apps_cfg.get("auto_close_delay_seconds", 7.0)),
    )
    user_name = str(settings.get("user_name", "")).strip()
    ollama_client = OllamaClient(
        base_url=str(ai_cfg.get("ollama_url", "http://127.0.0.1:11434")),
        model=str(ai_cfg.get("ollama_model", "llama3.2:3b")),
    )
    conversation_manager = ConversationManager(
        ollama_client=ollama_client,
        llm_enabled=bool(ai_cfg.get("enabled", True)),
        max_turns=int(ai_cfg.get("max_turns", 8)),
        user_name=user_name,
    )
    assistant = JarvisAssistant(
        speech_worker=speech_worker,
        tts_manager=tts_manager,
        command_router=command_router,
        conversation_manager=conversation_manager,
        user_name=user_name,
        settings_path=SETTINGS_FILE,
    )
    window = MainWindow(assistant=assistant, settings=settings)
    window.show()

    # Allow clean Ctrl+C exit from PowerShell without trapping inside Qt paintEvent
    signal.signal(signal.SIGINT, lambda *_: window.close())
    sig_timer = QTimer()
    sig_timer.start(250)
    sig_timer.timeout.connect(lambda: None)

    assistant.start()
    logger.info("JARVIS UI launched")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
