"""Safe web navigation and search commands using the default browser."""

from __future__ import annotations

import re
import urllib.parse
import webbrowser
from typing import Callable, Dict, Optional

from core.types import CommandResult
from utils.gui_helpers import scroll_browser_window
from utils.helpers import normalize_stt_conjunctions, strip_wake_and_fillers
from utils.logger import get_logger

logger = get_logger("commands.browser")

KNOWN_SITES: Dict[str, tuple[str, str]] = {
    "youtube": ("YouTube", "https://www.youtube.com"),
    "google": ("Google", "https://www.google.com"),
    "github": ("GitHub", "https://github.com"),
    "git hub": ("GitHub", "https://github.com"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "linked in": ("LinkedIn", "https://www.linkedin.com"),
    "stackoverflow": ("Stack Overflow", "https://stackoverflow.com"),
    "stack overflow": ("Stack Overflow", "https://stackoverflow.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "wikipedia": ("Wikipedia", "https://www.wikipedia.org"),
    "instagram": ("Instagram", "https://www.instagram.com"),
}

_DOMAIN_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[^\s]*)?)$",
    re.IGNORECASE,
)


class BrowserCommandHandler:
    """Opens safe HTTP/HTTPS websites and performs Google/YouTube searches."""

    def __init__(
        self,
        opener: Optional[Callable[[str], object]] = None,
        scroller: Optional[Callable[[str, Optional[str]], bool]] = None,
    ) -> None:
        self._opener = opener or webbrowser.open
        self._scroller = scroller or scroll_browser_window

    def handle(self, text: str) -> CommandResult:
        scroll_res = self._handle_scroll_command(text)
        if scroll_res is not None:
            return scroll_res

        resolved = self.resolve_url(text)
        if resolved is None:
            return CommandResult(handled=False, success=False, response_text="")
        url, message = resolved
        if url == "__BLOCKED__":
            return CommandResult(
                handled=True,
                success=False,
                response_text=message,
                spoken_text="I blocked that URL for safety.",
            )
        return self._open_url(url, message)

    def _handle_scroll_command(self, text: str) -> Optional[CommandResult]:
        """Parse and execute scroll/go-up/go-down commands in Chrome or YouTube."""
        lowered = normalize_stt_conjunctions(strip_wake_and_fillers(text, keep_punctuation=False))
        if not lowered:
            return None

        target_hint: Optional[str] = None
        for hint in ("youtube", "chrome", "edge"):
            if re.search(rf"\b(?:in|on)\s+{hint}\b", lowered):
                target_hint = hint
                lowered = re.sub(rf"\b(?:in|on)\s+{hint}\b", "", lowered).strip()
                break
        lowered = re.sub(r"\b(?:in|on)\s+(?:the\s+)?browser\b", "", lowered).strip()
        lowered = re.sub(r"\s+(?:fast|quickly|little|a bit|more)$", "", lowered).strip()

        direction: Optional[str] = None
        if re.match(r"^(?:scroll\s+to\s+(?:the\s+)?top|go\s+to\s+(?:the\s+)?top|top\s+of\s+(?:the\s+)?page)$", lowered):
            direction = "top"
        elif re.match(r"^(?:scroll\s+to\s+(?:the\s+)?bottom|go\s+to\s+(?:the\s+)?bottom|bottom\s+of\s+(?:the\s+)?page)$", lowered):
            direction = "bottom"
        elif re.match(
            r"^(?:scroll\s+up|go\s*up|move\s+up|page\s+up|scroll\s+back\s+up|(?:paiki|up)\s+scroll(?:\s+chey(?:yi|i)?)?)$",
            lowered,
        ):
            direction = "up"
        elif re.match(
            r"^(?:scroll(?:\s+down)?|go\s*down|godowm|move\s+down|page\s+down|keep\s+scrolling|(?:kindi\s+ki\s+|down\s+)?scroll(?:\s+chey(?:yi|i)?)?)$",
            lowered,
        ):
            direction = "down"

        if direction is None:
            return None

        if self._scroller(direction, target_hint):
            label = {"up": "up", "down": "down", "top": "to the top", "bottom": "to the bottom"}[direction]
            msg = f"Scrolled {label}."
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

        msg = "I could not find an open Chrome or YouTube window to scroll."
        return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

    def resolve_url(self, text: str) -> Optional[tuple[str, str]]:
        """Resolve a web navigation or search command into (url, message), or None."""
        cleaned = normalize_stt_conjunctions(strip_wake_and_fillers(text, keep_punctuation=True))
        lowered = normalize_stt_conjunctions(strip_wake_and_fillers(text, keep_punctuation=False))
        if not lowered:
            return None

        # 1. YouTube search patterns
        yt_query = self._extract_youtube_query(cleaned)
        if yt_query:
            url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(yt_query)}"
            return url, f"Searching YouTube for '{yt_query}'."

        # 2. Google search patterns
        google_query = self._extract_google_query(cleaned)
        if google_query:
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(google_query)}"
            return url, f"Searching Google for '{google_query}'."

        # 3. Direct website opening ("open youtube", "go to github.com", "visit python.org")
        for verb in ("open ", "go to ", "visit ", "launch ", "browse "):
            if lowered.startswith(verb):
                target = lowered[len(verb) :].strip()
                if target.startswith("the "):
                    target = target[4:].strip()
                if target in KNOWN_SITES:
                    label, url = KNOWN_SITES[target]
                    return url, f"Opening {label}."

                raw_target = cleaned.split(None, len(verb.split()))[-1].strip().rstrip(".,!?")
                if raw_target.lower().startswith(("javascript:", "file:", "data:", "vbscript:")):
                    return "__BLOCKED__", "Blocked unsafe URL scheme."
                domain_match = _DOMAIN_RE.match(raw_target)
                if domain_match:
                    url = (
                        raw_target
                        if raw_target.lower().startswith(("http://", "https://"))
                        else f"https://{domain_match.group(0)}"
                    )
                    return url, f"Opening {url}."

        return None

    def _extract_youtube_query(self, cleaned: str) -> Optional[str]:
        patterns = (
            r"^(?:open|go\s+to|launch|visit)\s+youtube\s+(?:(?:and|then)\s+)?(?:search|find|look\s+up|play)\s+(?:for\s+)?(.+)$",
            r"^(?:search\s+youtube\s+for|youtube\s+search(?:\s+for)?)\s+(.+)$",
            r"^(?:search|find|look\s+up|play)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+youtube$",
        )
        for pat in patterns:
            m = re.match(pat, cleaned, re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip("?.!")
        return None

    def _extract_google_query(self, cleaned: str) -> Optional[str]:
        patterns = (
            r"^(?:open|go\s+to|launch|visit)\s+google\s+(?:(?:and|then)\s+)?(?:search|find|look\s+up)\s+(?:for\s+)?(.+)$",
            r"^(?:search\s+google\s+for|google\s+search(?:\s+for)?|google)\s+(.+)$",
            r"^(?:search\s+for|search\s+the\s+web\s+for|look\s+up)\s+(.+)$",
            r"^(?:search)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+google$",
            r"^search\s+(.+)$",
        )
        for pat in patterns:
            m = re.match(pat, cleaned, re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip("?.!")
        return None

    def _open_url(self, url: str, message: str) -> CommandResult:
        try:
            self._opener(url)
            logger.info("Opened browser URL: %s", url)
            return CommandResult(handled=True, success=True, response_text=message, spoken_text=message)
        except Exception as exc:
            err = f"Could not open browser URL ({url}): {exc}"
            logger.exception(err)
            return CommandResult(handled=True, success=False, response_text=err, spoken_text=err)
