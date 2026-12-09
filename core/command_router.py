"""Central modular command router coordinating safety, messaging, system, browser, and app handlers."""

from __future__ import annotations

import re
from typing import Dict, Optional

from commands.applications import ApplicationCommandHandler
from commands.browser import BrowserCommandHandler
from commands.messaging import MessagingCommandHandler
from commands.system import SystemCommandHandler
from core.safety import SafetyGuard
from core.types import CommandResult
from utils.helpers import normalize_telugu_and_tenglish
from utils.logger import get_logger

logger = get_logger("core.command_router")

_COMPOUND_SPLIT_RE = re.compile(
    r"\s+(?:and\s+then|then|and|ans)\s+(?=(?:open|launch|start|run|close|exit|quit|check|what|tell|search|google|youtube|mute|unmute|volume|set|lock|send|message|text)\b)",
    re.IGNORECASE,
)


class CommandRouter:
    """Routes validated natural-language commands across JARVIS modules."""

    def __init__(
        self,
        safety_guard: Optional[SafetyGuard] = None,
        system_handler: Optional[SystemCommandHandler] = None,
        browser_handler: Optional[BrowserCommandHandler] = None,
        app_handler: Optional[ApplicationCommandHandler] = None,
        messaging_handler: Optional[MessagingCommandHandler] = None,
        custom_app_mappings: Optional[Dict[str, str]] = None,
        default_chrome_profile: Optional[str] = None,
        auto_close_whatsapp: bool = False,
        auto_close_notepad: bool = False,
        auto_close_delay_seconds: float = 7.0,
    ) -> None:
        self.safety = safety_guard or SafetyGuard()
        self.system_handler = system_handler or SystemCommandHandler(safety_guard=self.safety)
        self.browser_handler = browser_handler or BrowserCommandHandler()
        self.app_handler = app_handler or ApplicationCommandHandler(
            custom_mappings=custom_app_mappings,
            default_chrome_profile=default_chrome_profile,
            auto_close_notepad_after_type=auto_close_notepad,
            auto_close_delay_seconds=auto_close_delay_seconds,
        )
        self.messaging_handler = messaging_handler or MessagingCommandHandler(
            safety_guard=self.safety,
            app_handler=self.app_handler,
            auto_close_after_send=auto_close_whatsapp,
            auto_close_delay_seconds=auto_close_delay_seconds,
        )

    def route(self, raw_text: str) -> CommandResult:
        """Validate and dispatch a user command to the appropriate handler."""
        text = " ".join(raw_text.strip().split())
        if not text:
            return CommandResult(handled=False, success=False, response_text="")

        # 1. Check pending destructive/external action confirmations first
        if self.safety.has_pending_action():
            confirm_result = self.safety.handle_confirmation_reply(text)
            if confirm_result is not None:
                return confirm_result

        # 2. Block dangerous shell metacharacters / injection patterns
        if not self.safety.is_safe_input(text):
            msg = "Command blocked: unsafe shell characters or disallowed system syntax detected."
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text="Command blocked for safety.")

        # 3. Normalize Telugu/Tenglish command idioms to canonical form, then route
        canonical_text = normalize_telugu_and_tenglish(text)
        single = self._route_single(canonical_text)
        if single.handled:
            return single

        # 4. Try safe compound splitting (e.g. "open notepad and open calculator")
        parts = [p.strip() for p in _COMPOUND_SPLIT_RE.split(canonical_text) if p.strip()]
        if len(parts) > 1:
            results = []
            for part in parts:
                res = self._route_single(part)
                if not res.handled:
                    return CommandResult(handled=False, success=False, response_text="")
                results.append(res)
                if res.requires_confirmation:
                    break
            combined = " ".join(r.response_text for r in results)
            all_ok = all(r.success for r in results)
            requires_conf = any(r.requires_confirmation for r in results)
            return CommandResult(
                handled=True,
                success=all_ok,
                response_text=combined,
                spoken_text=combined,
                requires_confirmation=requires_conf,
            )

        return CommandResult(handled=False, success=False, response_text="")

    def _route_single(self, text: str) -> CommandResult:
        for handler in (self.messaging_handler, self.system_handler, self.browser_handler, self.app_handler):
            result = handler.handle(text)
            if result.handled:
                if handler is self.browser_handler and result.success:
                    self.app_handler.mark_last_opened_browser()
                logger.info("Routed command '%s' via %s (success=%s)", text, type(handler).__name__, result.success)
                return result
        return CommandResult(handled=False, success=False, response_text="")
