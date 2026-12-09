"""Optional local Ollama LLM client with detection, model listing, and graceful fallback."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import Dict, List, Optional

import requests

from utils.logger import get_logger

logger = get_logger("ai.ollama")


@dataclass(frozen=True)
class OllamaStatus:
    """Snapshot of local Ollama availability and installed models."""

    installed: bool
    running: bool
    models: List[str]
    selected_model: Optional[str]
    message: str


class OllamaClient:
    """Lightweight HTTP client for local Ollama (no API keys, no cloud calls)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "llama3.2:3b",
        timeout_seconds: float = 25.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def is_installed() -> bool:
        return shutil.which("ollama") is not None

    def get_status(self) -> OllamaStatus:
        """Check whether Ollama is installed, running, and which models are available."""
        installed = self.is_installed()
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=1.5)
            resp.raise_for_status()
            data = resp.json()
            models = [str(m.get("name", "")).strip() for m in data.get("models", []) if m.get("name")]
            if not models:
                return OllamaStatus(
                    installed=True,
                    running=True,
                    models=[],
                    selected_model=None,
                    message=(
                        "Ollama is running, but no models are downloaded yet. "
                        "Run 'ollama pull llama3.2:3b' in PowerShell when ready."
                    ),
                )
            active = self.model if self.model in models else models[0]
            return OllamaStatus(
                installed=True,
                running=True,
                models=models,
                selected_model=active,
                message=f"Ollama ready (model: {active})",
            )
        except Exception:
            if installed:
                msg = "Ollama is installed but not running. Start it with 'ollama serve' or open the Ollama app."
            else:
                msg = "Ollama is not installed. Using built-in offline AI fallback."
            return OllamaStatus(
                installed=installed,
                running=False,
                models=[],
                selected_model=None,
                message=msg,
            )

    def set_model(self, model_name: str) -> None:
        if model_name and model_name.strip():
            self.model = model_name.strip()

    def chat(self, messages: List[Dict[str, str]]) -> Optional[str]:
        """Send multi-turn chat messages to local Ollama; returns None if unavailable."""
        status = self.get_status()
        if not status.running or not status.selected_model:
            return None

        payload = {
            "model": status.selected_model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.4},
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=self.timeout_seconds,
            )
            resp.raise_for_status()
            data = resp.json()
            content = str(data.get("message", {}).get("content", "")).strip()
            return content or None
        except Exception as exc:
            logger.warning("Ollama chat failed (%s); falling back to built-in offline AI.", exc)
            return None

    @staticmethod
    def setup_guide() -> str:
        return (
            "Optional Local LLM Setup (Ollama — 100% free & offline):\n"
            "1. Install Ollama for Windows from https://ollama.com/download\n"
            "2. For an 8 GB RAM laptop, pull a lightweight model manually:\n"
            "   ollama pull llama3.2:3b   (or: ollama pull qwen2.5:1.5b)\n"
            "3. Restart or ask JARVIS again — it detects Ollama automatically."
        )
