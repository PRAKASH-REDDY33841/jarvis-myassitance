"""Conversation context manager coordinating Ollama LLM and offline fallback AI."""

from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List, Optional

from ai.fallback import OfflineFallbackAI
from ai.ollama_client import OllamaClient, OllamaStatus
from utils.logger import get_logger

logger = get_logger("core.conversation")

SYSTEM_PROMPT = (
    "You are JARVIS, a concise, helpful, offline-first Windows desktop AI assistant. "
    "Answer clearly in plain spoken-friendly sentences. When helping with Python, JavaScript, SQL, "
    "HTML, CSS, React, errors, or coding interviews, keep explanations practical and crisp."
)


class ConversationManager:
    """Maintains sliding conversation context and routes AI queries to Ollama or fallback."""

    def __init__(
        self,
        ollama_client: Optional[OllamaClient] = None,
        fallback_ai: Optional[OfflineFallbackAI] = None,
        llm_enabled: bool = True,
        max_turns: int = 8,
        user_name: str = "",
    ) -> None:
        self.ollama = ollama_client or OllamaClient()
        self.fallback = fallback_ai or OfflineFallbackAI()
        self.llm_enabled = llm_enabled
        self.user_name = user_name.strip()
        self._history: Deque[Dict[str, str]] = deque(maxlen=max_turns * 2)

    def clear(self) -> None:
        """Reset conversation context."""
        self._history.clear()

    def get_history(self) -> List[Dict[str, str]]:
        return list(self._history)

    def get_llm_status(self) -> OllamaStatus:
        if not self.llm_enabled:
            return OllamaStatus(
                installed=self.ollama.is_installed(),
                running=False,
                models=[],
                selected_model=None,
                message="Local LLM disabled in settings. Using offline fallback AI.",
            )
        return self.ollama.get_status()

    def reply(self, user_text: str) -> tuple[str, str]:
        """Generate a conversational answer using Ollama if available, else offline fallback."""
        cleaned = " ".join(user_text.strip().split())
        if not cleaned:
            return "Please say or type a question.", "Please say or type a question."

        self._history.append({"role": "user", "content": cleaned})

        answer: Optional[str] = None
        if self.llm_enabled:
            system_prompt = SYSTEM_PROMPT
            if self.user_name:
                system_prompt += f" The user's name is {self.user_name}. Address them naturally by name when appropriate."
            messages = [{"role": "system", "content": system_prompt}] + list(self._history)
            answer = self.ollama.chat(messages)
            if answer:
                logger.info("AI reply generated via Ollama (%s)", self.ollama.model)

        if not answer:
            answer = self.fallback.respond(cleaned, history=list(self._history), user_name=self.user_name)
            logger.info("AI reply generated via OfflineFallbackAI")

        self._history.append({"role": "assistant", "content": answer})
        return answer, answer
