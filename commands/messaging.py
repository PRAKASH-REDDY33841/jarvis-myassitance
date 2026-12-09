"""Carefully controlled, confirmation-gated WhatsApp Desktop messaging automation."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from commands.applications import ApplicationCommandHandler
from core.safety import SafetyGuard
from core.types import CommandResult, PendingAction
from utils.gui_helpers import (
    close_window_by_title,
    invoke_button_in_foreground_window,
    invoke_button_in_matching_windows,
    is_window_foreground,
    is_window_open,
    safe_type_text,
    wait_for_foreground_window,
)
from utils.helpers import normalize_stt_conjunctions, strip_wake_and_fillers
from utils.logger import get_logger

logger = get_logger("commands.messaging")

_WHATSAPP_ALIAS = r"(?:whatsapp|what's\s+up|whats\s+up|whatsup|whats\s+app)"

# Common surname tokens kept attached to a preceding first name when splitting spoken recipient lists
_SURNAME_TOKENS = frozenset(
    {
        "reddy",
        "rao",
        "kumar",
        "sharma",
        "verma",
        "patel",
        "singh",
        "naidu",
        "chowdary",
        "goud",
        "gupta",
        "nair",
        "iyer",
        "khan",
        "shaik",
        "ali",
        "babu",
        "das",
        "raj",
    }
)


@dataclass(frozen=True)
class WhatsAppMessageIntent:
    """Parsed recipient list and message body for WhatsApp."""

    contacts: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class WhatsAppCallIntent:
    """Parsed contact and call mode (voice or video) for WhatsApp."""

    contact: str
    video: bool = False


def split_recipient_names(raw_contacts: str) -> tuple[str, ...]:
    """Split 'madhav, prakash and praveen' or spoken 'madhav prakash and praveen' into contacts."""
    cleaned = re.sub(r"\s+", " ", raw_contacts.strip(" \"'.,!?")).strip()
    if not cleaned:
        return ()

    has_commas = "," in cleaned
    chunks = [c.strip(" \"'.,!?") for c in re.split(r"\s*,\s*|\s+(?:and|&)\s+", cleaned, flags=re.IGNORECASE)]
    chunks = [c for c in chunks if c]

    # If spoken without commas (e.g. "madhav prakash and praveen"), split multi-word chunks unless surname-paired
    if not has_commas and len(chunks) >= 2:
        expanded: list[str] = []
        for chunk in chunks:
            words = chunk.split()
            if len(words) >= 2 and words[-1].lower() not in _SURNAME_TOKENS:
                expanded.extend(words)
            else:
                expanded.append(chunk)
        chunks = expanded

    # Deduplicate while preserving order
    seen = set()
    result: list[str] = []
    for name in chunks:
        key = name.lower()
        if key and key not in seen:
            seen.add(key)
            result.append(name)
    return tuple(result)


class PyAutoGuiDriver:
    """Thin wrapper over PyAutoGUI + Win32 foreground window verification."""

    def is_whatsapp_open(self) -> bool:
        return is_window_open("whatsapp")

    def wait_for_whatsapp_window(self, timeout_seconds: float = 12.0, cold_launch: bool = False) -> bool:
        settle = 3.5 if cold_launch else 0.0
        return wait_for_foreground_window("whatsapp", timeout_seconds=timeout_seconds, cold_settle_seconds=settle)

    def is_whatsapp_foreground(self) -> bool:
        return is_window_foreground("whatsapp")

    def send_message_steps(self, contact: str, message: str) -> bool:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.12

        if not self.is_whatsapp_foreground():
            return False

        # Focus WhatsApp search bar, find contact, open top chat
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.45)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        safe_type_text(contact)
        time.sleep(1.5)

        if not self.is_whatsapp_foreground():
            return False

        pyautogui.press("down")
        time.sleep(0.25)
        pyautogui.press("enter")
        time.sleep(0.6)

        if not self.is_whatsapp_foreground():
            return False

        safe_type_text(message)
        time.sleep(0.2)
        pyautogui.press("enter")
        return True

    def open_chat_and_call(self, contact: str, video: bool = False) -> tuple[bool, bool]:
        """Open a contact's chat in WhatsApp and click Voice/Video Call via UIA.

        Returns (chat_opened, call_started).
        """
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.12

        if not self.is_whatsapp_foreground():
            return False, False

        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.45)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("backspace")
        safe_type_text(contact)
        time.sleep(1.5)

        if not self.is_whatsapp_foreground():
            return False, False

        pyautogui.press("down")
        time.sleep(0.25)
        pyautogui.press("enter")
        time.sleep(0.8)

        if not self.is_whatsapp_foreground():
            return False, False

        if video:
            started = invoke_button_in_foreground_window(
                "whatsapp",
                button_keywords=("video call", "start video call"),
                exclude_keywords=("calls", "new call", "call link", "end", "decline", "missed"),
            )
        else:
            started = invoke_button_in_foreground_window(
                "whatsapp",
                button_keywords=("voice call", "audio call", "start voice call", "start audio call", "call"),
                exclude_keywords=("calls", "new call", "call link", "video", "end", "decline", "missed"),
            )
        return True, started

    def end_call(self) -> bool:
        """Focus the active WhatsApp / call window and click End Call / Hang Up via UIA."""
        end_keywords = (
            "end call",
            "end voice call",
            "end video call",
            "end audio call",
            "hang up",
            "leave call",
            "disconnect",
            "decline",
            "cut call",
            "leave",
            "end",
        )
        exclude = (
            "send",
            "start voice call",
            "start video call",
            "start audio call",
            "calls",
            "new call",
            "call link",
        )
        if invoke_button_in_matching_windows(
            title_hints=("whatsapp", "voice call", "video call", "audio call", "call"),
            exe_names=("WhatsApp.exe", "WhatsApp.Root.exe"),
            button_keywords=end_keywords,
            exclude_keywords=exclude,
            retries_per_window=2,
        ):
            return True
        return False

    def close_whatsapp(self) -> bool:
        return close_window_by_title("whatsapp")


class MessagingCommandHandler:
    """Parses WhatsApp messaging commands (single or multi-recipient) and confirms before sending."""

    def __init__(
        self,
        safety_guard: SafetyGuard,
        app_handler: ApplicationCommandHandler,
        gui_driver: Optional[PyAutoGuiDriver] = None,
        auto_close_after_send: bool = False,
        auto_close_delay_seconds: float = 7.0,
    ) -> None:
        self.safety = safety_guard
        self.app_handler = app_handler
        self.gui = gui_driver or PyAutoGuiDriver()
        self.auto_close_after_send = auto_close_after_send
        self.auto_close_delay_seconds = max(0.0, float(auto_close_delay_seconds))

    def handle(self, text: str) -> CommandResult:
        if self._is_end_call_intent(text):
            return self._execute_end_call()

        call_intent = self._parse_call_intent(text)
        if call_intent is not None:
            contact_display = call_intent.contact.title()
            call_label = "video call" if call_intent.video else "voice call"
            return self.safety.request_confirmation(
                PendingAction(
                    action_id="whatsapp_call",
                    description=f"Open WhatsApp and start a {call_label} with {contact_display}",
                    callback=lambda: self._execute_whatsapp_call(call_intent),
                )
            )

        intent = self._parse_intent(text)
        if intent is None:
            return CommandResult(handled=False, success=False, response_text="")

        contacts_display = ", ".join(c.title() for c in intent.contacts)
        return self.safety.request_confirmation(
            PendingAction(
                action_id="whatsapp_send",
                description=f"Open WhatsApp and send '{intent.message}' to {contacts_display}",
                callback=lambda: self._execute_whatsapp_send(intent),
            )
        )

    @staticmethod
    def _is_end_call_intent(text: str) -> bool:
        cleaned = strip_wake_and_fillers(text)
        return bool(
            re.match(
                r"^(?:(?:cut|end|n|stop|disconnect|cancel|reject|decline|close)\s+(?:(?:the|this|that|my|active)\s+)?(?:whatsapp\s+)?(?:voice\s+|video\s+)?call|hang\s*up(?:\s+(?:(?:the|this|that|my|active)\s+)?(?:whatsapp\s+)?call)?)$",
                cleaned,
                re.IGNORECASE,
            )
        )

    def _parse_call_intent(self, text: str) -> Optional[WhatsAppCallIntent]:
        cleaned = strip_wake_and_fillers(text, keep_punctuation=True)
        normalized = normalize_stt_conjunctions(re.sub(r"\s+", " ", cleaned).strip())
        patterns = (
            # "open whatsapp (and) (video/voice) call madhav"
            rf"^(?:open|launch|start)\s+{_WHATSAPP_ALIAS}[,\s]+(?:(?:and|then)\s+)?(video\s+|voice\s+|audio\s+)?call\s+(?:to\s+)?(.+)$",
            # "(video/voice) call madhav on whatsapp"
            rf"^(?:make\s+a\s+)?(video\s+|voice\s+|audio\s+)?call\s+(?:to\s+)?(.+?)\s+(?:on|in|via)\s+{_WHATSAPP_ALIAS}$",
            # Standalone "(video/voice) call madhav"
            r"^(?:make\s+a\s+)?(video\s+|voice\s+|audio\s+)?call\s+(?:to\s+)?(.+)$",
        )
        for pat in patterns:
            m = re.match(pat, normalized, re.IGNORECASE)
            if not m:
                continue
            kind = (m.group(1) or "").strip().lower()
            contact = m.group(2).strip(" \"'.,!?")
            contact_l = contact.lower()
            if not contact or contact_l in ("me", "back", "it", "the police", "911", "112") or contact_l.startswith("me "):
                continue
            return WhatsAppCallIntent(contact=contact, video=("video" in kind))
        return None

    def _parse_intent(self, text: str) -> Optional[WhatsAppMessageIntent]:
        cleaned = strip_wake_and_fillers(text, keep_punctuation=True)
        normalized = normalize_stt_conjunctions(re.sub(r"\s+", " ", cleaned).strip())
        normalized = re.sub(r"\bsent\b(?=\s+.+?\s+to\s+)", "send", normalized, flags=re.IGNORECASE)

        patterns = (
            # "open whatsapp (and) send hi (message) to madhav, prakash and praveen"
            rf"^(?:open|launch|start)\s+{_WHATSAPP_ALIAS}\s+(?:(?:and|then)\s+)?(?:send|say|type|write)\s+(?:a\s+message\s+)?(.+?)\s+to\s+(.+)$",
            # "open whatsapp (and) message praveen hi"
            rf"^(?:open|launch|start)\s+{_WHATSAPP_ALIAS}\s+(?:(?:and|then)\s+)?(?:message|text|ping)\s+(\S+(?:\s+\S+)?)\s+(?:saying\s+|that\s+)?(.+)$",
            # "send hi (message) to madhav, prakash and praveen on whatsapp"
            rf"^(?:send|say)\s+(?:a\s+message\s+)?(.+?)\s+to\s+(.+?)\s+(?:on|in|via)\s+{_WHATSAPP_ALIAS}$",
            # "send a message to praveen saying hi on whatsapp"
            rf"^(?:send\s+(?:a\s+)?message\s+to|message|text)\s+(.+?)\s+(?:saying|that|:)\s+(.+?)\s+(?:on|in|via)\s+{_WHATSAPP_ALIAS}$",
            # "message praveen hi on whatsapp"
            rf"^(?:message|text|ping)\s+(\S+)\s+(.+?)\s+(?:on|in|via)\s+{_WHATSAPP_ALIAS}$",
            # Standalone "send hi (message) to madhav prakash and praveen"
            r"^(?:send|say)\s+(?:a\s+message\s+)?(.+?)\s+to\s+(.+)$",
        )

        # Patterns 0, 2, 5 have (message, contacts); Patterns 1, 3, 4 have (contacts, message)
        for idx, pat in enumerate(patterns):
            match = re.match(pat, normalized, re.IGNORECASE)
            if not match:
                continue
            g1 = match.group(1).strip(" \"'.,!?")
            g2 = match.group(2).strip(" \"'.,!?")
            if not g1 or not g2:
                continue
            if idx in (0, 2, 5):
                message, raw_contacts = g1, g2
            else:
                raw_contacts, message = g1, g2

            # Clean trailing filler like "hi message" -> "hi"
            message = re.sub(r"\s+(?:message|msg)$", "", message, flags=re.IGNORECASE).strip()
            contacts = split_recipient_names(raw_contacts)
            if not message or not contacts:
                continue
            return WhatsAppMessageIntent(contacts=contacts, message=message)
        return None

    def _execute_whatsapp_send(self, intent: WhatsAppMessageIntent) -> CommandResult:
        was_open = self.gui.is_whatsapp_open()
        launch_res = self.app_handler.handle("open whatsapp")
        if not launch_res.success:
            return CommandResult(
                handled=True,
                success=False,
                response_text=f"Could not open WhatsApp: {launch_res.response_text}",
                spoken_text="I could not open WhatsApp on this PC.",
            )

        if not self.gui.wait_for_whatsapp_window(timeout_seconds=12.0, cold_launch=not was_open):
            msg = "Opened WhatsApp, but the WhatsApp window did not come into focus in time, so I stopped safely without typing."
            logger.warning(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        sent_to: list[str] = []
        for idx, contact in enumerate(intent.contacts):
            if idx > 0:
                time.sleep(0.6)
            if not self.gui.send_message_steps(contact, intent.message):
                msg = (
                    f"WhatsApp lost window focus before sending to {contact.title()}, "
                    "so I aborted safely."
                )
                logger.warning(msg)
                return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)
            sent_to.append(contact.title())

        contacts_display = ", ".join(sent_to)
        closed_note = ""
        if self.auto_close_after_send:
            if self.auto_close_delay_seconds > 0:
                time.sleep(self.auto_close_delay_seconds)
            if self.gui.close_whatsapp():
                closed_note = " and closed WhatsApp"

        msg = f"Sent '{intent.message}' to {contacts_display} on WhatsApp{closed_note}."
        logger.info("Executed WhatsApp message send to %s (auto_closed=%s)", sent_to, bool(closed_note))
        return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

    def _execute_whatsapp_call(self, intent: WhatsAppCallIntent) -> CommandResult:
        was_open = self.gui.is_whatsapp_open()
        launch_res = self.app_handler.handle("open whatsapp")
        if not launch_res.success:
            return CommandResult(
                handled=True,
                success=False,
                response_text=f"Could not open WhatsApp: {launch_res.response_text}",
                spoken_text="I could not open WhatsApp on this PC.",
            )

        if not self.gui.wait_for_whatsapp_window(timeout_seconds=12.0, cold_launch=not was_open):
            msg = "Opened WhatsApp, but the WhatsApp window did not come into focus in time, so I stopped safely."
            logger.warning(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        chat_opened, call_started = self.gui.open_chat_and_call(intent.contact, video=intent.video)
        if not chat_opened:
            msg = "WhatsApp lost window focus before selecting the contact, so I aborted safely."
            logger.warning(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        contact_display = intent.contact.title()
        call_label = "video call" if intent.video else "voice call"
        if call_started:
            msg = f"Starting a WhatsApp {call_label} with {contact_display}."
            logger.info("Started WhatsApp %s with '%s'", call_label, intent.contact)
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

        msg = (
            f"Opened {contact_display}'s chat in WhatsApp, but could not locate the {call_label} button automatically. "
            "Please click the Call button in WhatsApp."
        )
        logger.warning(msg)
        return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

    def _execute_end_call(self) -> CommandResult:
        if self.gui.end_call():
            msg = "Ended the WhatsApp call."
            logger.info(msg)
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)
        msg = "I could not find an active WhatsApp End Call button to cut the call."
        logger.warning(msg)
        return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)
