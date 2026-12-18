"""Centralized filesystem path resolution for JARVIS."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict


def get_base_dir() -> Path:
    """Return the application root directory (works both from source and PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Return the writable directory for user config, logs, and models."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR: Path = get_base_dir()
DATA_DIR: Path = get_data_dir()
CONFIG_DIR: Path = DATA_DIR / "config"
SETTINGS_FILE: Path = CONFIG_DIR / "settings.json"
MODELS_DIR: Path = DATA_DIR / "models"
LOGS_DIR: Path = DATA_DIR / "logs"
ASSETS_DIR: Path = BASE_DIR / "assets"
DEFAULT_VOSK_MODEL_DIR: Path = MODELS_DIR / "vosk-model-small-en-in-0.4"
DEFAULT_WHISPER_MODELS_DIR: Path = MODELS_DIR / "whisper"


def ensure_directories() -> None:
    """Create required writable runtime directories and seed default settings if missing."""
    for directory in (CONFIG_DIR, MODELS_DIR, DEFAULT_WHISPER_MODELS_DIR, LOGS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    if not SETTINGS_FILE.exists():
        for template in (CONFIG_DIR / "settings.example.json", BASE_DIR / "config" / "settings.example.json"):
            if template.exists():
                try:
                    shutil.copy2(template, SETTINGS_FILE)
                except OSError:
                    pass
                break


def resolve_project_path(relative_or_abs: str | Path) -> Path:
    """Resolve a path relative to DATA_DIR unless it is already absolute."""
    candidate = Path(relative_or_abs)
    if candidate.is_absolute():
        return candidate
    return (DATA_DIR / candidate).resolve()


def load_settings(settings_path: Path | None = None) -> Dict[str, Any]:
    """Load settings from JSON, falling back to safe defaults if missing/corrupt."""
    path = settings_path or SETTINGS_FILE
    defaults: Dict[str, Any] = {
        "assistant_name": "JARVIS",
        "user_name": "",
        "audio": {
            "input_device_index": None,
            "input_device_name": "Default",
            "sample_rate": 16000,
            "block_size": 1600,
            "silence_threshold": 0.025,
            "end_of_speech_silence_seconds": 1.2,
            "duplicate_cooldown_seconds": 1.5,
        },
        "speech_recognition": {
            "engine": "hybrid",
            "whisper_model": "base",
            "whisper_compute_type": "int8",
            "whisper_models_dir": "models/whisper",
            "vosk_model_path": "models/vosk-model-small-en-in-0.4",
            "language_mode": "en",
            "listening_mode": "wake_word",
            "custom_vocabulary": [],
        },
        "tts": {
            "engine": "sapi5",
            "voice_name": "Microsoft David Desktop - English (United States)",
            "rate": 1,
            "volume": 95,
            "max_spoken_chars": 450,
        },
        "applications": {
            "default_chrome_profile": "",
            "auto_close_whatsapp": False,
            "auto_close_notepad": False,
            "auto_close_delay_seconds": 7.0,
            "mappings": {},
        },
        "ai": {
            "enabled": True,
            "ollama_url": "http://127.0.0.1:11434",
            "ollama_model": "llama3.2:3b",
            "max_turns": 8,
        },
        "ui": {
            "theme": "jarvis_dark",
            "window_width": 1120,
            "window_height": 740,
        },
    }
    if not path.exists():
        return defaults
    try:
        with path.open("r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            return defaults
        for section, value in defaults.items():
            if isinstance(value, dict) and isinstance(loaded.get(section), dict):
                merged = dict(value)
                merged.update(loaded[section])
                loaded[section] = merged
            elif section not in loaded:
                loaded[section] = value
        return loaded
    except (OSError, json.JSONDecodeError):
        return defaults
