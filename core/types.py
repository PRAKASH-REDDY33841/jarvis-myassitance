"""Shared dataclasses for command routing and execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class CommandResult:
    """Structured outcome returned by any JARVIS command handler."""

    handled: bool
    success: bool
    response_text: str
    spoken_text: Optional[str] = None
    requires_confirmation: bool = False


@dataclass(frozen=True)
class PendingAction:
    """A destructive or sensitive action awaiting explicit user confirmation."""

    action_id: str
    description: str
    callback: Callable[[], CommandResult]
