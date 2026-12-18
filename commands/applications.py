"""Safe, whitelisted + Start-Menu-discovered Windows application launcher."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from commands.browser import BrowserCommandHandler
from core.types import CommandResult
from utils.gui_helpers import (
    close_active_foreground_app,
    close_application_windows,
    close_window_by_title,
    is_window_foreground,
    safe_type_text,
    wait_for_foreground_window,
)
from utils.helpers import normalize_stt_conjunctions, strip_wake_and_fillers
from utils.logger import get_logger
from utils.paint_artist import draw_in_ms_paint, normalize_paint_subject

logger = get_logger("commands.applications")

_JUNK_SHORTCUT_KEYWORDS = (
    "uninstall",
    "remove ",
    "readme",
    "manual",
    "documentation",
    "release notes",
    "license",
    "help",
    "troubleshoot",
    "website",
    "samples for ",
    "tools for ",
)

_PHONETIC_ALIASES_BY_APP: Dict[str, tuple[str, ...]] = {
    "whatsapp": ("what s up", "whats up", "whatsup", "whats app", "whatapp", "what app"),
    "youtube": ("your tube", "you tube", "u tube"),
    "paint": ("painting", "paintings", "paints", "binding", "pending", "pendant"),
}


@dataclass(frozen=True)
class ChromeProfile:
    """Represents a Google Chrome profile from Local State."""

    directory: str
    display_name: str
    gaia_name: str
    email: str


def _default_chrome_local_state_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "")
    return Path(local_app) / "Google" / "Chrome" / "User Data" / "Local State"


def _find_chrome_executable() -> Optional[str]:
    which_chrome = shutil.which("chrome")
    if which_chrome:
        return which_chrome
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env_var)
        if not base:
            continue
        candidate = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if candidate.exists():
            return str(candidate)
    return None


def _normalize_spoken_email(raw_query: str) -> str:
    """Normalize spoken email phrases like 'prakash 33841 at the rate of gmail dot com account'."""
    text = raw_query.strip().lower()
    text = re.sub(r"\s+(?:account|profile|mail\s*id|email)$", "", text).strip()
    text = re.sub(r"\s+at\s+(?:the\s+rate\s+(?:of\s+)?)?", "@", text)
    text = re.sub(r"\s+dot\s+", ".", text)
    if "@" in text:
        local, domain = text.split("@", 1)
        local = re.sub(r"\s+", "", local)
        domain = re.sub(r"\s+", "", domain)
        return f"{local}@{domain}"
    return " ".join(text.split())


def load_chrome_profiles(local_state_path: Optional[Path] = None) -> List[ChromeProfile]:
    """Read Chrome profile directory names and email/display labels from Local State."""
    path = local_state_path or _default_chrome_local_state_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        info_cache = data.get("profile", {}).get("info_cache", {})
        profiles: List[ChromeProfile] = []
        for directory, meta in info_cache.items():
            if not isinstance(meta, dict):
                continue
            profiles.append(
                ChromeProfile(
                    directory=str(directory),
                    display_name=str(meta.get("name", "")).strip(),
                    gaia_name=str(meta.get("gaia_name", "")).strip(),
                    email=str(meta.get("user_name", "")).strip(),
                )
            )
        return profiles
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read Chrome Local State (%s): %s", path, exc)
        return []


def match_chrome_profile(query: str, profiles: List[ChromeProfile]) -> Optional[ChromeProfile]:
    """Match a spoken or typed email/name query to a Chrome profile."""
    norm = _normalize_spoken_email(query)
    if not norm or not profiles:
        return None

    compact = re.sub(r"\s+", "", norm)
    query_local = compact.split("@", 1)[0] if "@" in compact else compact

    # 1. Exact email match
    for prof in profiles:
        if prof.email and prof.email.lower() == compact:
            return prof

    # 2. Exact email local-part match (e.g. "prakash33841")
    for prof in profiles:
        if prof.email and prof.email.split("@", 1)[0].lower() == query_local:
            return prof

    # 2b. Unique numeric-ID match inside email local-part (e.g. "records 33841@gmail.com" or "recosh 3841@gmail.com")
    query_domain = compact.split("@", 1)[1] if "@" in compact else ""
    digit_tokens = re.findall(r"\d{4,}", query_local)
    for digits in digit_tokens:
        exact_digit_matches = [
            prof
            for prof in profiles
            if prof.email
            and digits in prof.email.split("@", 1)[0]
            and (not query_domain or prof.email.lower().endswith(f"@{query_domain}"))
        ]
        if len(exact_digit_matches) == 1:
            return exact_digit_matches[0]
        # Handle 1-digit drop in speech (e.g. "3841" -> "33841") when domain matches uniquely
        if not exact_digit_matches and len(digits) >= 4:
            suffix_matches = [
                prof
                for prof in profiles
                if prof.email
                and prof.email.split("@", 1)[0].endswith(digits)
                and (not query_domain or prof.email.lower().endswith(f"@{query_domain}"))
            ]
            if len(suffix_matches) == 1:
                return suffix_matches[0]

    # 3. Fuzzy email / local-part match (handles typos like praakash33841@gmail.com)
    best_prof: Optional[ChromeProfile] = None
    best_ratio = 0.0
    for prof in profiles:
        if not prof.email:
            continue
        email_lower = prof.email.lower()
        local_lower = email_lower.split("@", 1)[0]
        ratio = max(
            difflib.SequenceMatcher(None, compact, email_lower).ratio(),
            difflib.SequenceMatcher(None, query_local, local_lower).ratio(),
        )
        if ratio > best_ratio:
            best_ratio = ratio
            best_prof = prof
    if best_prof is not None and best_ratio >= 0.78:
        return best_prof

    # 4. Profile display name / gaia name match (exact, token subset, or fuzzy)
    for prof in profiles:
        if norm in (prof.display_name.lower(), prof.gaia_name.lower()):
            return prof

    norm_tokens = set(norm.split())
    if norm_tokens:
        for prof in profiles:
            for label in (prof.gaia_name.lower(), prof.display_name.lower()):
                if not label:
                    continue
                if norm in label or norm_tokens.issubset(set(label.split())):
                    return prof

    name_candidates: Dict[str, ChromeProfile] = {}
    for prof in profiles:
        for label in (prof.gaia_name, prof.display_name):
            if label:
                name_candidates.setdefault(label.lower(), prof)
    close = difflib.get_close_matches(norm, list(name_candidates.keys()), n=1, cutoff=0.75)
    if close:
        return name_candidates[close[0]]
    return None


@dataclass(frozen=True)
class ApplicationEntry:
    """Launchable application definition."""

    display_name: str
    target: str | List[str]
    launch_kind: str  # "popen" | "startfile" | "url"
    aliases: tuple[str, ...]
    phonetic_aliases: tuple[str, ...] = ()


def _default_start_menu_dirs() -> List[Path]:
    dirs: List[Path] = []
    for env_key in ("PROGRAMDATA", "APPDATA"):
        base = os.environ.get(env_key)
        if base:
            candidate = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if candidate.exists():
                dirs.append(candidate)
    return dirs


def _normalize_app_key(name: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", name.lower())
    return " ".join(cleaned.split())


def discover_start_menu_apps(search_dirs: Optional[Iterable[Path]] = None) -> Dict[str, ApplicationEntry]:
    """Safely index installed Windows applications from Start Menu .lnk shortcuts."""
    discovered: Dict[str, ApplicationEntry] = {}
    dirs = list(search_dirs) if search_dirs is not None else _default_start_menu_dirs()

    for root in dirs:
        if not root.exists():
            continue
        try:
            for lnk in root.rglob("*.lnk"):
                stem_lower = lnk.stem.lower()
                if any(bad in stem_lower for bad in _JUNK_SHORTCUT_KEYWORDS):
                    continue
                key = _normalize_app_key(lnk.stem)
                if not key or key in discovered:
                    continue
                discovered[key] = ApplicationEntry(
                    display_name=lnk.stem,
                    target=str(lnk),
                    launch_kind="startfile",
                    aliases=(key,),
                )
        except OSError as exc:
            logger.warning("Could not scan Start Menu folder %s: %s", root, exc)
    return discovered


def discover_registry_app_paths() -> Dict[str, ApplicationEntry]:
    """Read Windows Registry App Paths for installed desktop executables."""
    discovered: Dict[str, ApplicationEntry] = {}
    try:
        import winreg
    except ImportError:
        return discovered

    subkey_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, subkey_path) as parent:
                count = winreg.QueryInfoKey(parent)[0]
                for i in range(count):
                    exe_name = winreg.EnumKey(parent, i)
                    stem = Path(exe_name).stem
                    key = _normalize_app_key(stem)
                    if not key or key in discovered:
                        continue
                    try:
                        with winreg.OpenKey(parent, exe_name) as app_key:
                            raw_path, _ = winreg.QueryValueEx(app_key, "")
                            exe_path = str(raw_path).strip().strip('"')
                            if exe_path and Path(exe_path).exists():
                                discovered[key] = ApplicationEntry(
                                    display_name=stem,
                                    target=[exe_path],
                                    launch_kind="popen",
                                    aliases=(key,),
                                )
                    except OSError:
                        continue
        except OSError:
            continue
    return discovered


def discover_uwp_apps() -> Dict[str, ApplicationEntry]:
    """Discover Microsoft Store / UWP apps (e.g., WhatsApp, Camera, Clock) via Shell AppsFolder."""
    discovered: Dict[str, ApplicationEntry] = {}
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        shell = win32com.client.Dispatch("Shell.Application")
        folder = shell.NameSpace("shell:AppsFolder")
        if folder is None:
            return discovered
        for item in folder.Items():
            name = str(getattr(item, "Name", "")).strip()
            app_id = str(getattr(item, "Path", "")).strip()
            if not name or not app_id:
                continue
            name_lower = name.lower()
            if any(bad in name_lower for bad in _JUNK_SHORTCUT_KEYWORDS):
                continue
            key = _normalize_app_key(name)
            if not key or key in discovered:
                continue
            discovered[key] = ApplicationEntry(
                display_name=name,
                target=["explorer.exe", f"shell:AppsFolder\\{app_id}"],
                launch_kind="popen",
                aliases=(key,),
                phonetic_aliases=_PHONETIC_ALIASES_BY_APP.get(key, ()),
            )
    except Exception as exc:
        logger.warning("Failed to query Shell AppsFolder: %s", exc)
    return discovered


def _find_vscode_executable() -> List[str]:
    which_code = shutil.which("code")
    if which_code:
        return [which_code]
    local_app = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    for candidate in (
        Path(local_app) / "Programs" / "Microsoft VS Code" / "Code.exe",
        Path(prog_files) / "Microsoft VS Code" / "Code.exe",
    ):
        if candidate.exists():
            return [str(candidate)]
    return ["code"]


def _build_builtin_whitelist() -> Dict[str, ApplicationEntry]:
    return {
        "notepad": ApplicationEntry(
            display_name="Notepad",
            target=["notepad.exe"],
            launch_kind="popen",
            aliases=("notepad", "note pad", "text editor"),
            phonetic_aliases=("not bad", "not pad", "note bad", "not bennett"),
        ),
        "calculator": ApplicationEntry(
            display_name="Calculator",
            target=["calc.exe"],
            launch_kind="popen",
            aliases=("calculator", "calc"),
            phonetic_aliases=("calculate", "calci"),
        ),
        "paint": ApplicationEntry(
            display_name="Paint",
            target=["mspaint.exe"],
            launch_kind="popen",
            aliases=("paint", "ms paint", "microsoft paint", "painting"),
            phonetic_aliases=("paintings", "paints", "binding", "pending", "pendant"),
        ),
        "cmd": ApplicationEntry(
            display_name="Command Prompt",
            target=["cmd.exe"],
            launch_kind="popen",
            aliases=("command prompt", "cmd", "terminal command prompt"),
        ),
        "windows_terminal": ApplicationEntry(
            display_name="Windows Terminal",
            target=["wt.exe"],
            launch_kind="popen",
            aliases=("windows terminal", "terminal", "wt"),
        ),
        "vscode": ApplicationEntry(
            display_name="Visual Studio Code",
            target=_find_vscode_executable(),
            launch_kind="popen",
            aliases=("visual studio code", "vs code", "vscode", "code editor"),
        ),
        "explorer": ApplicationEntry(
            display_name="File Explorer",
            target=["explorer.exe"],
            launch_kind="popen",
            aliases=("file explorer", "explorer", "files", "my computer", "this pc"),
        ),
        "task_manager": ApplicationEntry(
            display_name="Task Manager",
            target=["taskmgr.exe"],
            launch_kind="popen",
            aliases=("task manager", "taskmgr"),
        ),
        "settings": ApplicationEntry(
            display_name="Windows Settings",
            target="ms-settings:",
            launch_kind="startfile",
            aliases=("settings", "windows settings", "pc settings"),
        ),
        "control_panel": ApplicationEntry(
            display_name="Control Panel",
            target=["control.exe"],
            launch_kind="popen",
            aliases=("control panel",),
        ),
        "snipping_tool": ApplicationEntry(
            display_name="Snipping Tool",
            target=["snippingtool.exe"],
            launch_kind="popen",
            aliases=("snipping tool", "screenshot tool"),
        ),
        "default_browser": ApplicationEntry(
            display_name="Default Browser",
            target="https://www.google.com",
            launch_kind="url",
            aliases=("browser", "web browser", "default browser", "internet"),
        ),
    }


class ApplicationCommandHandler:
    """Validates and launches built-in, configured, and Start-Menu-discovered Windows apps."""

    LAUNCH_VERBS = ("open", "launch", "start", "run")
    CLOSE_VERBS = ("close", "exit", "quit")

    def __init__(
        self,
        custom_mappings: Optional[Dict[str, str]] = None,
        default_chrome_profile: Optional[str] = None,
        auto_close_notepad_after_type: bool = False,
        auto_close_delay_seconds: float = 7.0,
        launcher: Optional[Callable[[List[str]], object]] = None,
        startfile_fn: Optional[Callable[[str], object]] = None,
        url_opener: Optional[Callable[[str], object]] = None,
        start_menu_dirs: Optional[Iterable[Path]] = None,
        include_registry_apps: bool = True,
        include_uwp_apps: bool = True,
        uwp_discoverer: Optional[Callable[[], Dict[str, ApplicationEntry]]] = None,
        chrome_local_state_path: Optional[Path] = None,
        chrome_exe_finder: Optional[Callable[[], Optional[str]]] = None,
        notepad_typer: Optional[Callable[[str, bool], bool]] = None,
        paint_drawer: Optional[Callable[[str], bool]] = None,
        window_closer: Optional[Callable[[str], bool]] = None,
        active_window_closer: Optional[Callable[[], Optional[str]]] = None,
    ) -> None:
        self._launcher = launcher or (lambda cmd: subprocess.Popen(cmd))
        self._startfile = startfile_fn or os.startfile
        self._url_opener = url_opener
        self._custom_mappings = custom_mappings or {}
        self._default_chrome_profile = default_chrome_profile
        self._auto_close_notepad_after_type = auto_close_notepad_after_type
        self._auto_close_delay_seconds = max(0.0, float(auto_close_delay_seconds))
        self._start_menu_dirs = list(start_menu_dirs) if start_menu_dirs is not None else None
        self._include_registry_apps = include_registry_apps
        self._include_uwp_apps = include_uwp_apps
        self._uwp_discoverer = uwp_discoverer or discover_uwp_apps
        self._chrome_local_state_path = chrome_local_state_path
        self._chrome_exe_finder = chrome_exe_finder or _find_chrome_executable
        self._notepad_typer = notepad_typer or self._default_notepad_typer
        self._paint_drawer = paint_drawer or draw_in_ms_paint
        self._window_closer = window_closer
        self._active_window_closer = active_window_closer or close_active_foreground_app
        self._browser_resolver = BrowserCommandHandler()
        self._entries: Dict[str, ApplicationEntry] = {}
        self._last_opened_app: Optional[ApplicationEntry] = None
        self.refresh_installed_apps()

    def mark_last_opened_browser(self) -> None:
        """Record default browser as last opened so 'close the app' can close browser tabs/windows."""
        chrome_entry = self._find_entry_for_target("chrome")
        edge_entry = self._find_entry_for_target("edge")
        self._last_opened_app = chrome_entry or edge_entry or ApplicationEntry(
            display_name="Browser",
            target=["chrome.exe"],
            launch_kind="popen",
            aliases=("chrome", "edge", "browser"),
        )

    @staticmethod
    def _default_notepad_typer(text_to_type: str, new_tab: bool = False) -> bool:
        import pyautogui

        if not wait_for_foreground_window("notepad", timeout_seconds=8.0, cold_settle_seconds=0.6):
            return False
        if not is_window_foreground("notepad"):
            return False
        pyautogui.FAILSAFE = True
        if new_tab:
            pyautogui.hotkey("ctrl", "n")
            time.sleep(0.25)
            if not is_window_foreground("notepad"):
                return False
        if text_to_type:
            safe_type_text(text_to_type, interval=0.02)
        return True

    def refresh_installed_apps(self) -> int:
        """Rebuild the indexed application catalog from built-ins, config, and Windows PC."""
        catalog: Dict[str, ApplicationEntry] = {}

        # 1. Discovered installed apps (lowest priority so built-ins & user config win collisions)
        for key, entry in discover_start_menu_apps(self._start_menu_dirs).items():
            catalog[key] = entry

        if self._include_registry_apps:
            for key, entry in discover_registry_app_paths().items():
                catalog.setdefault(key, entry)

        if self._include_uwp_apps:
            for key, entry in self._uwp_discoverer().items():
                catalog.setdefault(key, entry)

        # 2. Built-in Windows utilities & common aliases
        for key, entry in _build_builtin_whitelist().items():
            catalog[key] = entry

        # 3. User-configured mappings from config/settings.json
        for alias, target in self._custom_mappings.items():
            norm_alias = _normalize_app_key(alias)
            if not norm_alias or not target:
                continue
            target_str = str(target).strip()
            is_uri_scheme = bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]{1,15}:", target_str)) and not re.match(
                r"^[a-zA-Z]:[/\\]", target_str
            )
            kind = "startfile" if target_str.lower().endswith(".lnk") or is_uri_scheme else "popen"
            payload: str | List[str] = target_str if kind == "startfile" else [target_str]
            catalog[f"custom_{norm_alias}"] = ApplicationEntry(
                display_name=alias.strip().title(),
                target=payload,
                launch_kind=kind,
                aliases=(norm_alias,),
            )

        self._entries = catalog
        logger.info("Indexed %d launchable applications", len(self._entries))
        return len(self._entries)

    def list_available_app_names(self) -> List[str]:
        """Return sorted unique display names of indexed applications."""
        seen = {entry.display_name for entry in self._entries.values()}
        return sorted(seen, key=str.lower)

    def handle(self, text: str) -> CommandResult:
        """Match application listing, refresh, or launch requests."""
        normalized = strip_wake_and_fillers(text)
        if not normalized:
            return CommandResult(handled=False, success=False, response_text="")

        if normalized in (
            "list apps",
            "list installed apps",
            "what apps can you open",
            "show installed apps",
            "show apps",
        ):
            names = self.list_available_app_names()
            preview = ", ".join(names[:25])
            extra = f" (and {len(names) - 25} more)" if len(names) > 25 else ""
            reply = f"I found {len(names)} applications on your PC, including: {preview}{extra}."
            spoken = f"I found {len(names)} applications on your PC. Say open followed by any app name, such as Chrome, Calculator, or VS Code."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=spoken)

        if normalized in ("refresh apps", "rescan apps", "reload apps"):
            count = self.refresh_installed_apps()
            reply = f"Rescanned your PC and indexed {count} launchable applications."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

        chrome_result = self._handle_chrome_profile_command(text)
        if chrome_result is not None:
            return chrome_result

        notepad_type_result = self._handle_notepad_typing_command(text)
        if notepad_type_result is not None:
            return notepad_type_result

        paint_draw_result = self._handle_paint_drawing_command(text)
        if paint_draw_result is not None:
            return paint_draw_result

        close_result = self._handle_close_command(normalized)
        if close_result is not None:
            return close_result

        matched_app = self._match_application(normalized)
        if matched_app is None:
            return CommandResult(handled=False, success=False, response_text="")

        # If launching Chrome without an explicit profile and a default profile is configured, use it directly
        if self._default_chrome_profile and "chrome" in matched_app.display_name.lower():
            default_res = self._launch_chrome_with_query(self._default_chrome_profile, web_action_text=None)
            if default_res is not None:
                return default_res

        return self._execute_entry(matched_app)

    def _execute_entry(self, entry: ApplicationEntry) -> CommandResult:
        try:
            if entry.launch_kind == "url":
                if self._url_opener is not None:
                    self._url_opener(str(entry.target))
                else:
                    import webbrowser

                    webbrowser.open(str(entry.target))
            elif entry.launch_kind == "startfile":
                self._startfile(str(entry.target))
            else:
                cmd = entry.target if isinstance(entry.target, list) else [str(entry.target)]
                self._launcher(cmd)

            self._last_opened_app = entry
            logger.info("Launched application: %s (%s)", entry.display_name, entry.target)
            reply = f"Opening {entry.display_name}."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        except FileNotFoundError:
            msg = f"{entry.display_name} does not appear to be installed or accessible on this system."
            logger.error(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)
        except Exception as exc:
            msg = f"Failed to open {entry.display_name}: {exc}"
            logger.exception(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

    def _match_application(self, normalized_text: str) -> Optional[ApplicationEntry]:
        for verb in self.LAUNCH_VERBS:
            prefix = f"{verb} "
            if normalized_text.startswith(prefix):
                target = normalized_text[len(prefix) :].strip()
                if target.startswith("the "):
                    target = target[4:].strip()
                if not target:
                    return None

                # 0. Never treat shell-flag/dangerous CLI argument phrases as an app name
                if re.search(r"(?:^|\s)(?:-+[a-z0-9]+|/[a-z])\b", target) or re.search(
                    r"\b(?:rm|del|rmdir|format|reg|shutdown)\b", target
                ):
                    return None

                # 1. Exact alias or known phonetic alias
                for entry in self._entries.values():
                    if target in entry.aliases or target in entry.phonetic_aliases:
                        return entry

                # 2. Substring match against discovered app names (e.g. "open chrome" -> "Google Chrome")
                substring_matches = [
                    entry
                    for entry in self._entries.values()
                    if any(target == alias or f" {target} " in f" {alias} " for alias in entry.aliases)
                ]
                if substring_matches:
                    # Prefer shortest matching name (e.g. "Microsoft Edge" over "Microsoft Edge Dev")
                    return min(substring_matches, key=lambda e: len(e.display_name))

                # 3. Fuzzy match against all indexed aliases (guarded against unrelated trailing words)
                alias_map: Dict[str, ApplicationEntry] = {}
                for entry in self._entries.values():
                    for alias in entry.aliases:
                        alias_map.setdefault(alias, entry)
                close = difflib.get_close_matches(target, list(alias_map.keys()), n=1, cutoff=0.80)
                if close:
                    matched_alias = close[0]
                    target_words = target.split()
                    alias_words = matched_alias.split()
                    if len(target_words) <= 1 or len(target_words) == len(alias_words):
                        return alias_map[matched_alias]
        return None

    def _handle_chrome_profile_command(self, raw_text: str) -> Optional[CommandResult]:
        """Handle Chrome profile listing, profile login, incognito mode, and combined web search commands."""
        cleaned = normalize_stt_conjunctions(strip_wake_and_fillers(raw_text, keep_punctuation=True))
        lowered = normalize_stt_conjunctions(strip_wake_and_fillers(raw_text, keep_punctuation=False))

        if any(
            p in lowered
            for p in (
                "list chrome profiles",
                "show chrome profiles",
                "which chrome profiles",
                "list chrome accounts",
                "show chrome accounts",
                "chrome emails",
                "mail id accounts",
                "accounts are present in chrome",
                "accounts in chrome",
            )
        ):
            profiles = load_chrome_profiles(self._chrome_local_state_path)
            if not profiles:
                msg = "No Google Chrome profiles were found on this system."
                return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)
            labels = [
                f"{p.gaia_name or p.display_name} ({p.email})" if p.email else (p.gaia_name or p.display_name)
                for p in profiles
            ]
            msg = f"Found {len(profiles)} Chrome profiles: " + ", ".join(labels) + "."
            spoken = f"Found {len(profiles)} Chrome profiles. Please check the screen to see all accounts."
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=spoken)

        incognito = bool(re.search(r"\bincognito\b", cleaned, re.IGNORECASE))
        working = cleaned
        if incognito:
            # Handle standalone "open incognito (tab/window/mode)"
            if re.match(r"^(?:open|launch|start)\s+(?:an?\s+)?incognito(?:\s+(?:tab|window|mode))?$", working, re.IGNORECASE):
                working = "open chrome"
            else:
                working = re.sub(
                    r"(?:,\s*|\s+)(?:(?:and|then|on|or|to)\s+)?(?:(?:select|open|use|start|go\s+to|in)\s+(?:an?\s+)?)?incognito(?:\s+(?:tab|window|mode))?",
                    "",
                    working,
                    flags=re.IGNORECASE,
                ).strip(" ,")

        # Extract optional trailing web search / URL action (e.g. "... and search for prabhas images")
        web_action_text: Optional[str] = None
        base_command = working
        web_split = re.match(
            r"^(.+?)[,\s]+(?:and\s+then|then|and)\s+((?:search|google|youtube|open|go\s+to|visit|look\s+up)\s+.+)$",
            working,
            re.IGNORECASE,
        )
        if web_split:
            candidate_base = web_split.group(1).strip(" ,")
            candidate_web = web_split.group(2).strip()
            if self._browser_resolver.resolve_url(candidate_web) is not None and "chrome" in candidate_base.lower():
                base_command = candidate_base
                web_action_text = candidate_web

        # Handle "open chrome (in incognito) (and search for <query>)"
        if (web_action_text or incognito) and re.match(
            r"^(?:open|launch|start)\s+(?:google\s+)?chrome$", base_command, re.IGNORECASE
        ):
            if self._default_chrome_profile:
                default_res = self._launch_chrome_with_query(
                    self._default_chrome_profile, web_action_text=web_action_text, incognito=incognito
                )
                if default_res is not None:
                    return default_res
            return self._launch_chrome_direct(profile=None, web_action_text=web_action_text, incognito=incognito)

        patterns = (
            r"^(?:open|launch|start)\s+(?:google\s+)?chrome[,\s]+(?:and\s+)?(?:log\s*in|sign\s*in|select|choose|pick|use|with|as|profile)\s+(?:with\s+|as\s+|to\s+)?(.+)$",
            r"^(?:log\s*in|sign\s*in|select|switch\s+chrome(?:\s+profile)?)\s+(?:to\s+chrome\s+)?(?:with|as|to)\s+(.+?)(?:\s+(?:in|on)\s+(?:google\s+)?chrome)?$",
            r"^(?:open|use)\s+chrome\s+profile\s+(.+)$",
        )

        profile_query: Optional[str] = None
        for pat in patterns:
            m = re.match(pat, base_command, re.IGNORECASE)
            if m:
                profile_query = m.group(1).strip(" \"'.,!?")
                break

        if not profile_query:
            return None

        res = self._launch_chrome_with_query(
            profile_query, web_action_text=web_action_text, incognito=incognito
        )
        if res is not None:
            return res
        msg = (
            f"I could not find a Chrome profile matching '{profile_query}'. "
            "Say 'list chrome profiles' to see available profiles."
        )
        return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

    def _launch_chrome_with_query(
        self, profile_query: str, web_action_text: Optional[str], incognito: bool = False
    ) -> Optional[CommandResult]:
        profiles = load_chrome_profiles(self._chrome_local_state_path)
        if not profiles:
            return None

        matched = match_chrome_profile(profile_query, profiles)
        if matched is None:
            return None

        return self._launch_chrome_direct(profile=matched, web_action_text=web_action_text, incognito=incognito)

    def _launch_chrome_direct(
        self,
        profile: Optional[ChromeProfile],
        web_action_text: Optional[str],
        incognito: bool = False,
    ) -> CommandResult:
        chrome_exe = self._chrome_exe_finder()
        if not chrome_exe:
            msg = "Google Chrome executable was not found on this PC."
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        cmd = [chrome_exe]
        if profile is not None:
            cmd.append(f"--profile-directory={profile.directory}")
        if incognito:
            cmd.append("--incognito")

        web_msg = ""
        if web_action_text:
            resolved = self._browser_resolver.resolve_url(web_action_text)
            if resolved is not None:
                if resolved[0] == "__BLOCKED__":
                    return CommandResult(
                        handled=True,
                        success=False,
                        response_text=resolved[1],
                        spoken_text="I blocked that URL for safety.",
                    )
                cmd.append(resolved[0])
                web_msg = resolved[1]

        try:
            self._launcher(cmd)
            self._last_opened_app = ApplicationEntry(
                display_name="Google Chrome",
                target=[chrome_exe],
                launch_kind="popen",
                aliases=("google chrome", "chrome"),
            )
            label = (profile.email or profile.gaia_name or profile.display_name) if profile else ""
            incognito_tag = " in Incognito mode" if incognito else ""
            logger.info(
                "Launched Chrome profile='%s' incognito=%s url=%s",
                profile.directory if profile else "default",
                incognito,
                web_action_text or "-",
            )
            if web_msg:
                prof_part = f" ({label})" if label else ""
                msg = f"Opening Chrome{prof_part}{incognito_tag} and {web_msg[0].lower() + web_msg[1:]}"
            elif label:
                msg = f"Opening Chrome{incognito_tag} with profile {label}."
            else:
                msg = f"Opening Chrome{incognito_tag}."
            return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)
        except Exception as exc:
            msg = f"Failed to open Chrome: {exc}"
            logger.exception(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

    def _handle_notepad_typing_command(self, raw_text: str) -> Optional[CommandResult]:
        """Launch Notepad (with optional Ctrl+N new tab) and safely type dictated text inside it."""
        cleaned = normalize_stt_conjunctions(strip_wake_and_fillers(raw_text, keep_punctuation=True))
        new_tab_clause = r"(?:(?:and|then)\s+)?(?:(?:select|open|create|start)\s+(?:a\s+)?)?new\s+tab\s+"
        patterns = (
            (
                rf"^(?:open|launch|start)\s+(?:notepad|note\s+pad)[,\s]+{new_tab_clause}(?:(?:and|then)\s+)?(?:type|write|enter|dictate)\s+(.+)$",
                True,
            ),
            (
                r"^(?:open|launch|start)\s+(?:notepad|note\s+pad)[,\s]+(?:(?:and|then)\s+)?(?:type|write|enter|dictate)\s+(.+)$",
                False,
            ),
            (
                rf"^(?:select|open|create)\s+(?:a\s+)?new\s+tab\s+(?:in|on)\s+(?:notepad|note\s+pad)\s+(?:(?:and|then)\s+)?(?:type|write|enter|dictate)\s+(.+)$",
                True,
            ),
            (
                r"^(?:type|write|enter|dictate)\s+(.+?)\s+(?:in|into|on)\s+(?:a\s+new\s+tab\s+(?:in|on)\s+)?(?:notepad|note\s+pad)$",
                False,
            ),
        )
        text_to_type: Optional[str] = None
        use_new_tab = False
        for pat, pat_new_tab in patterns:
            m = re.match(pat, cleaned, re.IGNORECASE)
            if m:
                text_to_type = m.group(1).strip()
                use_new_tab = pat_new_tab or ("new tab" in cleaned.lower())
                break

        # Handle "open notepad and select new tab" without typing text yet
        if text_to_type is None and re.match(
            rf"^(?:open|launch|start)\s+(?:notepad|note\s+pad)[,\s]+{new_tab_clause.strip()}$",
            cleaned,
            re.IGNORECASE,
        ):
            text_to_type = ""
            use_new_tab = True

        if text_to_type is None:
            return None

        try:
            self._launcher(["notepad.exe"])
        except Exception as exc:
            msg = f"Failed to launch Notepad: {exc}"
            logger.exception(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        if not self._notepad_typer(text_to_type, use_new_tab):
            msg = "Opened Notepad, but it did not gain window focus in time, so I stopped safely without typing."
            logger.warning(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        logger.info("Notepad action complete (new_tab=%s, chars=%d)", use_new_tab, len(text_to_type))
        if text_to_type:
            tab_note = " in a new tab" if use_new_tab else ""
            closed_note = ""
            if self._auto_close_notepad_after_type:
                if self._auto_close_delay_seconds > 0:
                    time.sleep(self._auto_close_delay_seconds)
                if self._close_by_title("notepad"):
                    closed_note = " and closed Notepad"
            msg = f"Opened Notepad{tab_note}, typed '{text_to_type}'{closed_note}."
            spoken = f"Opened Notepad{tab_note} and typed your text{closed_note}."
        else:
            msg = "Opened Notepad with a new tab."
            spoken = msg
        return CommandResult(handled=True, success=True, response_text=msg, spoken_text=spoken)

    _KNOWN_PAINT_SUBJECTS = frozenset(
        {
            "house",
            "scenery",
            "flower",
            "smiley",
            "heart",
            "star",
            "tree",
            "sun",
            "car",
            "boat",
            "fish",
            "rocket",
            "circle",
            "square",
            "rectangle",
            "triangle",
            "diamond",
            "spiral",
        }
    )

    def _handle_paint_drawing_command(self, raw_text: str) -> Optional[CommandResult]:
        """Launch MS Paint and quickly draw the requested shape or scenery on the canvas."""
        cleaned = normalize_stt_conjunctions(strip_wake_and_fillers(raw_text, keep_punctuation=True))
        paint_alias = r"(?:(?:print|ms|microsoft)\s+)?(?:paint(?:ing|s)?|binding|pending|pendant)"
        draw_verb = r"(?:draw|paint|sketch|create|make|drop)"

        explicit_paint_patterns = (
            rf"^(?:open|launch|start)\s+{paint_alias}[,\s]+(?:(?:and|then|on)\s+)?{draw_verb}\s+(.+?)(?:\s+(?:in|on)\s+(?:it|paint|that))?$",
            rf"^{draw_verb}\s+(.+?)\s+(?:in|on|inside|using)\s+{paint_alias}$",
        )
        subject: Optional[str] = None
        for pat in explicit_paint_patterns:
            m = re.match(pat, cleaned, re.IGNORECASE)
            if m:
                subject = m.group(1).strip(" .,!?")
                break

        if subject is None:
            m_direct = re.match(rf"^(?:draw|sketch|paint)\s+(.+)$", cleaned, re.IGNORECASE)
            if m_direct:
                candidate = m_direct.group(1).strip(" .,!?")
                norm_cand = normalize_paint_subject(candidate)
                if norm_cand in self._KNOWN_PAINT_SUBJECTS or "painting" in candidate.lower():
                    subject = candidate

        if not subject:
            return None

        try:
            self._launcher(["mspaint.exe"])
        except Exception as exc:
            msg = f"Failed to launch Paint: {exc}"
            logger.exception(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        if not self._paint_drawer(subject):
            msg = "Opened Paint, but could not keep the Paint canvas focused in time, so I stopped safely."
            logger.warning(msg)
            return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

        motif = normalize_paint_subject(subject)
        paint_entry = self._find_entry_for_target("paint")
        if paint_entry is not None:
            self._last_opened_app = paint_entry
        logger.info("Paint drawing complete (subject='%s', motif='%s')", subject, motif)
        msg = f"Opened Paint and drew a {motif} on the canvas."
        return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

    def _close_target_entry(self, entry: ApplicationEntry) -> bool:
        if self._window_closer is not None:
            return bool(self._window_closer(entry.display_name))

        title_hints = [entry.display_name, *entry.aliases]
        exe_names: List[str] = []
        class_names: List[str] = []

        if isinstance(entry.target, list) and entry.target:
            exe_base = Path(entry.target[0]).name
            if exe_base.lower().endswith(".exe") and exe_base.lower() != "explorer.exe":
                exe_names.append(exe_base)

        dismiss_unsaved = False
        name_l = entry.display_name.lower()
        if "chrome" in name_l:
            title_hints.extend(["Google Chrome", "Chrome"])
            exe_names.append("chrome.exe")
        elif "edge" in name_l:
            title_hints.extend(["Microsoft Edge", "Edge"])
            exe_names.append("msedge.exe")
        elif "calculator" in name_l:
            exe_names.append("CalculatorApp.exe")
        elif "visual studio code" in name_l or name_l == "code":
            title_hints.append("Visual Studio Code")
            exe_names.append("Code.exe")
        elif "paint" in name_l:
            title_hints.extend(["Paint", "Untitled - Paint"])
            exe_names.append("mspaint.exe")
            dismiss_unsaved = True
        elif "whatsapp" in name_l:
            title_hints.extend(["WhatsApp", "WhatsApp Beta"])
            exe_names.extend(["WhatsApp.exe", "WhatsApp.Root.exe"])
        elif "file explorer" in name_l:
            class_names.append("CabinetWClass")
        elif "terminal" in name_l:
            title_hints.extend(["Windows PowerShell", "Command Prompt", "Terminal"])
            exe_names.append("WindowsTerminal.exe")

        return close_application_windows(
            title_hints=title_hints,
            exe_names=exe_names,
            class_names=class_names,
            dismiss_unsaved_dialog=dismiss_unsaved,
        )

    def _close_by_title(self, title: str) -> bool:
        if self._window_closer is not None:
            return bool(self._window_closer(title))
        return close_window_by_title(title)

    def _handle_close_command(self, normalized_text: str) -> Optional[CommandResult]:
        """Gracefully close a named app or the last-opened / active foreground app."""
        for verb in self.CLOSE_VERBS:
            prefix = f"{verb} "
            if normalized_text.startswith(prefix):
                target = normalized_text[len(prefix) :].strip()
                for filler in ("the ", "this ", "that ", "current ", "active "):
                    if target.startswith(filler):
                        target = target[len(filler) :].strip()
                if not target:
                    return None

                if target in ("app", "application", "program", "window", "it", "that"):
                    if self._last_opened_app is not None and self._close_target_entry(self._last_opened_app):
                        closed_name = self._last_opened_app.display_name
                        self._last_opened_app = None
                        msg = f"Closed {closed_name}."
                        return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

                    active_title = self._active_window_closer()
                    if active_title:
                        msg = f"Closed {active_title}."
                        return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)

                    msg = "I could not find an open application window to close."
                    return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)

                target = re.sub(r"\s+(?:app|application|program|window|browser)$", "", target).strip()
                if not target:
                    return None
                if target in _PHONETIC_ALIASES_BY_APP["whatsapp"]:
                    target = "whatsapp"

                matched = self._find_entry_for_target(target)
                if matched is not None:
                    closed = self._close_target_entry(matched)
                    display = matched.display_name
                else:
                    closed = self._close_by_title(target)
                    display = target.title()

                if closed:
                    if self._last_opened_app and self._last_opened_app.display_name == display:
                        self._last_opened_app = None
                    msg = f"Closed {display}."
                    return CommandResult(handled=True, success=True, response_text=msg, spoken_text=msg)
                msg = f"I could not find an open {display} window to close."
                return CommandResult(handled=True, success=False, response_text=msg, spoken_text=msg)
        return None

    def _find_entry_for_target(self, target: str) -> Optional[ApplicationEntry]:
        for entry in self._entries.values():
            if target in entry.aliases:
                return entry
        for entry in self._entries.values():
            if target in entry.phonetic_aliases:
                return entry
        substring_matches = [
            entry
            for entry in self._entries.values()
            if any(target == alias or f" {target} " in f" {alias} " for alias in entry.aliases)
        ]
        if substring_matches:
            return min(substring_matches, key=lambda e: len(e.display_name))
        return None
