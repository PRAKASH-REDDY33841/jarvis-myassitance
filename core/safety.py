"""Command validation, shell-injection blocking, and confirmation state guard."""

from __future__ import annotations

import re
from typing import Optional

from core.types import CommandResult, PendingAction
from utils.helpers import strip_wake_and_fillers
from utils.logger import get_logger

logger = get_logger("core.safety")

# Reject shell chaining, redirection, or command substitution tokens
_DANGEROUS_PATTERNS = (
    re.compile(r"[;&|`$]"),
    re.compile(r"[<>]{1,2}"),
    re.compile(r"\b(?:rm\s+-rf|del\s+/[sqf]|format\s+[a-z]:|reg\s+delete|powershell\s+-enc)\b", re.IGNORECASE),
)

_CONFIRM_WORDS = frozenset(
    {
        "yes",
        "yas",
        "ya",
        "yah",
        "yess",
        "yes yes",
        "yes please",
        "yes do it",
        "yes go ahead",
        "yes confirm",
        "yes sure",
        "yes ok",
        "yes okay",
        "yeah",
        "yeah yeah",
        "yeah sure",
        "yeah do it",
        "yep",
        "confirm",
        "proceed",
        "do it",
        "go ahead",
        "ok",
        "okay",
        "ok confirm",
        "sure",
        "i said yes",
        "i told yes",
        "haan",
        "ha",
        "haa",
        "avunu",
        "sare",
        "అవును",
        "సరే",
    }
)
_CANCEL_WORDS = frozenset(
    {"no", "nope", "cancel", "abort", "stop", "never mind", "nevermind", "dont", "don't", "vaddu", "oddu", "వద్దు", "ఆపు"}
)


class SafetyGuard:
    """Validates commands against unsafe input and gates destructive actions behind confirmation."""

    def __init__(self) -> None:
        self._pending: Optional[PendingAction] = None

    def has_pending_action(self) -> bool:
        return self._pending is not None

    def request_confirmation(self, action: PendingAction) -> CommandResult:
        """Store a destructive action and prompt the user for explicit yes/no confirmation."""
        self._pending = action
        logger.warning("Confirmation requested for sensitive action '%s': %s", action.action_id, action.description)
        prompt = f"Confirmation required: {action.description}. Say or type 'yes' to confirm, or 'cancel' to abort."
        spoken = f"{action.description}. Say yes to confirm, or cancel to abort."
        return CommandResult(
            handled=True,
            success=True,
            response_text=prompt,
            spoken_text=spoken,
            requires_confirmation=True,
        )

    def clear_pending(self) -> None:
        self._pending = None

    def handle_confirmation_reply(self, raw_text: str) -> Optional[CommandResult]:
        """Process yes/no replies when a confirmation is active; returns None if unrelated."""
        if self._pending is None:
            return None

        cleaned = strip_wake_and_fillers(raw_text).lower().strip()
        if cleaned in _CONFIRM_WORDS:
            action = self._pending
            self._pending = None
            logger.info("User confirmed sensitive action '%s'", action.action_id)
            return action.callback()

        if cleaned in _CANCEL_WORDS:
            action = self._pending
            self._pending = None
            logger.info("User cancelled sensitive action '%s'", action.action_id)
            msg = f"Cancelled: {action.description}."
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

        # Any other command cancels the stale confirmation so accidental confirmation cannot occur later
        logger.info("Clearing pending action '%s' due to unrelated input: %s", self._pending.action_id, cleaned)
        self._pending = None
        return None

    @staticmethod
    def is_safe_input(raw_text: str) -> bool:
        """Return False if the text contains shell metacharacters or destructive shell patterns."""
        for pattern in _DANGEROUS_PATTERNS:
            if pattern.search(raw_text):
                logger.warning("Blocked unsafe command input: %s", raw_text)
                return False
        return True
