"""Shared, window-verified GUI automation helpers built on Win32 and PyAutoGUI."""

from __future__ import annotations

import time
from typing import Iterable, Optional

import psutil


def _is_window_cloaked(hwnd: int) -> bool:
    """Return True if DWM cloaks the window (e.g., suspended UWP background frame)."""
    try:
        import ctypes

        cloaked = ctypes.c_int(0)
        dwmapi = ctypes.windll.dwmapi
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd,
            14,  # DWMWA_CLOAKED
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def is_window_open(title_substring: str) -> bool:
    """Return True if any visible non-cloaked top-level window matches title_substring."""
    import win32gui

    needle = title_substring.lower()
    found = False

    def _enum_cb(hwnd, _extra) -> bool:
        nonlocal found
        try:
            if not found and win32gui.IsWindowVisible(hwnd) and not _is_window_cloaked(hwnd):
                if needle in win32gui.GetWindowText(hwnd).lower():
                    found = True
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_enum_cb, None)
    return found


def is_window_foreground(title_substring: str) -> bool:
    """Return True if the active foreground window title contains title_substring."""
    import win32gui

    fg = win32gui.GetForegroundWindow()
    return bool(fg and title_substring.lower() in win32gui.GetWindowText(fg).lower())


def wait_for_foreground_window(
    title_substring: str,
    timeout_seconds: float = 10.0,
    cold_settle_seconds: float = 0.0,
) -> bool:
    """Wait until a window matching title_substring is focused, restoring it if needed."""
    import win32con
    import win32gui

    needle = title_substring.lower()
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if is_window_foreground(needle):
            if cold_settle_seconds > 0:
                time.sleep(cold_settle_seconds)
            return True

        found_hwnd = None

        def _enum_cb(hwnd, _extra) -> bool:
            nonlocal found_hwnd
            try:
                if found_hwnd is None and win32gui.IsWindowVisible(hwnd) and not _is_window_cloaked(hwnd):
                    if needle in win32gui.GetWindowText(hwnd).lower():
                        found_hwnd = hwnd
            except Exception:
                pass
            return True

        win32gui.EnumWindows(_enum_cb, None)
        if found_hwnd:
            try:
                win32gui.ShowWindow(found_hwnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(found_hwnd)
            except Exception:
                pass
            time.sleep(0.35)
            if is_window_foreground(needle):
                if cold_settle_seconds > 0:
                    time.sleep(cold_settle_seconds)
                return True
        time.sleep(0.25)
    return False


def safe_type_text(text: str, interval: float = 0.02) -> None:
    """Type ASCII text directly or paste Unicode text safely via clipboard."""
    import pyautogui

    if all(ord(ch) < 128 for ch in text):
        pyautogui.write(text, interval=interval)
    else:
        import pyperclip

        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")


def _get_process_name_for_hwnd(hwnd: int) -> str:
    try:
        import win32process

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid > 0:
            return psutil.Process(pid).name().lower()
    except Exception:
        pass
    return ""


def close_window_by_title(title_substring: str) -> bool:
    """Gracefully close visible top-level windows whose title contains title_substring."""
    return close_application_windows(title_hints=(title_substring,), exe_names=())


def _dismiss_dont_save_prompt(
    title_hints: Iterable[str],
    exe_names: Iterable[str],
) -> bool:
    """Click 'Don't save' / 'Do not save' / 'Discard' if a Save/Don't save/Cancel prompt blocks closing."""
    return invoke_button_in_matching_windows(
        title_hints=title_hints,
        exe_names=exe_names,
        button_keywords=("don't save", "dont save", "do not save", "discard"),
        exclude_keywords=("cancel",),
        exact_match_only_keywords=(),
        retries_per_window=3,
    )


def close_application_windows(
    title_hints: Iterable[str] = (),
    exe_names: Iterable[str] = (),
    class_names: Iterable[str] = (),
    dismiss_unsaved_dialog: bool = False,
) -> bool:
    """Gracefully close matching application windows via WM_CLOSE (never kills JARVIS or Explorer shell)."""
    import win32con
    import win32gui

    needles = tuple(h.lower().strip() for h in title_hints if h and h.strip())
    exe_set = {e.lower().strip() for e in exe_names if e and e.strip()}
    class_set = {c.lower().strip() for c in class_names if c and c.strip()}
    matched_hwnds: list[int] = []
    closed_any = False

    def _enum_cb(hwnd, _extra) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd) or _is_window_cloaked(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            title_lower = title.lower()
            if not title or "j.a.r.v.i.s." in title_lower:
                return True

            cls_name = win32gui.GetClassName(hwnd).lower()
            matched = False
            if class_set and cls_name in class_set:
                matched = True
            if not matched and needles and any(n in title_lower for n in needles):
                matched = True
            if not matched and exe_set:
                proc_name = _get_process_name_for_hwnd(hwnd)
                if proc_name and proc_name in exe_set:
                    # Never close Windows Desktop/Taskbar shell windows
                    if proc_name == "explorer.exe" and cls_name != "cabinetwclass":
                        return True
                    matched = True

            if matched:
                matched_hwnds.append(hwnd)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_enum_cb, None)
    for hwnd in matched_hwnds:
        try:
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            closed_any = True
        except Exception:
            pass

    if matched_hwnds:
        time.sleep(0.35 if dismiss_unsaved_dialog else 0.2)
        if dismiss_unsaved_dialog:
            still_open = any(
                win32gui.IsWindow(h) and win32gui.IsWindowVisible(h) and not _is_window_cloaked(h)
                for h in matched_hwnds
            )
            if still_open:
                _dismiss_dont_save_prompt(title_hints=title_hints, exe_names=exe_names)
                time.sleep(0.25)

        for hwnd in matched_hwnds:
            try:
                if win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd) and not _is_window_cloaked(hwnd):
                    win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_CLOSE, 0)
                    if dismiss_unsaved_dialog:
                        time.sleep(0.3)
                        _dismiss_dont_save_prompt(title_hints=title_hints, exe_names=exe_names)
            except Exception:
                pass
    return closed_any


def close_active_foreground_app() -> Optional[str]:
    """Close the currently focused non-JARVIS, non-desktop Windows app and return its title."""
    import win32con
    import win32gui

    fg = win32gui.GetForegroundWindow()
    if not fg or not win32gui.IsWindowVisible(fg):
        return None
    title = win32gui.GetWindowText(fg).strip()
    cls_name = win32gui.GetClassName(fg).lower()
    lowered = title.lower()
    if not title or "j.a.r.v.i.s." in lowered or cls_name in ("progman", "shell_traywnd", "workerw"):
        return None
    try:
        win32gui.PostMessage(fg, win32con.WM_CLOSE, 0, 0)
        if "paint" in lowered:
            time.sleep(0.35)
            if win32gui.IsWindow(fg) and win32gui.IsWindowVisible(fg):
                _dismiss_dont_save_prompt(title_hints=("paint",), exe_names=("mspaint.exe",))
        return title
    except Exception:
        return None


def _uia_element_label(elem: object) -> str:
    """Return normalized lowercase accessible Name or fallback AutomationId words for a UIA element."""
    import re

    name = str(getattr(elem, "CurrentName", "") or "").strip()
    if name:
        return name.replace("\u2019", "'").replace("\u2018", "'").replace("&", "").lower()
    auto_id = str(getattr(elem, "CurrentAutomationId", "") or "").strip()
    if not auto_id:
        return ""
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", auto_id).replace("_", " ").replace("-", " ")
    return " ".join(spaced.lower().split())


def _invoke_uia_button_on_hwnd(
    hwnd: int,
    uia: object,
    uia_mod: object,
    btn_cond: object,
    needles: tuple[str, ...],
    excluded: tuple[str, ...],
    exact_only: set[str],
    retries: int = 3,
) -> bool:
    for attempt in range(max(1, retries)):
        root = uia.ElementFromHandle(hwnd)
        if not root:
            return False
        elements = root.FindAll(uia_mod.TreeScope_Descendants, btn_cond)
        if elements and elements.Length > 0:
            buttons: list[tuple[str, object]] = []
            for idx in range(elements.Length):
                elem = elements.GetElement(idx)
                name_lower = _uia_element_label(elem)
                if not name_lower:
                    continue
                if excluded and any(ex in name_lower for ex in excluded):
                    continue
                buttons.append((name_lower, elem))

            # Search in priority order across all buttons (so specific labels beat generic ones)
            for needle in needles:
                for name_lower, elem in buttons:
                    matched = (name_lower == needle) if needle in exact_only else (needle in name_lower)
                    if not matched:
                        continue
                    try:
                        # UIA_InvokePatternId = 10000
                        pattern = elem.GetCurrentPattern(10000)
                        invoke = pattern.QueryInterface(uia_mod.IUIAutomationInvokePattern)
                        invoke.Invoke()
                        return True
                    except Exception:
                        rect = elem.CurrentBoundingRectangle
                        cx = (rect.left + rect.right) // 2
                        cy = (rect.top + rect.bottom) // 2
                        if cx > 0 and cy > 0:
                            import pyautogui

                            pyautogui.click(cx, cy)
                            return True
        if attempt < retries - 1:
            time.sleep(0.4)
    return False


def invoke_button_in_foreground_window(
    title_substring: str,
    button_keywords: tuple[str, ...],
    exclude_keywords: tuple[str, ...] = (),
    exact_match_only_keywords: tuple[str, ...] = ("call", "end", "leave"),
    retries: int = 3,
) -> bool:
    """Find and invoke an accessible Button by priority-ordered keywords inside the active foreground window."""
    import comtypes.client
    import pythoncom
    import win32gui

    fg = win32gui.GetForegroundWindow()
    if not fg or title_substring.lower() not in win32gui.GetWindowText(fg).lower():
        return False

    pythoncom.CoInitialize()
    try:
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia_mod.IUIAutomation,
        )
        # UIA_ControlTypePropertyId = 30003, UIA_ButtonControlTypeId = 50000
        btn_cond = uia.CreatePropertyCondition(30003, 50000)
        needles = tuple(k.lower() for k in button_keywords)
        excluded = tuple(k.lower() for k in exclude_keywords)
        exact_only = {k.lower() for k in exact_match_only_keywords}

        return _invoke_uia_button_on_hwnd(
            hwnd=fg,
            uia=uia,
            uia_mod=uia_mod,
            btn_cond=btn_cond,
            needles=needles,
            excluded=excluded,
            exact_only=exact_only,
            retries=retries,
        )
    except Exception:
        return False
    finally:
        pythoncom.CoUninitialize()


def invoke_button_in_matching_windows(
    title_hints: Iterable[str] = (),
    exe_names: Iterable[str] = (),
    button_keywords: tuple[str, ...] = (),
    exclude_keywords: tuple[str, ...] = (),
    exact_match_only_keywords: tuple[str, ...] = ("call", "end", "leave"),
    retries_per_window: int = 2,
) -> bool:
    """Focus each non-cloaked window matching title_hints/exe_names and invoke a matching UIA Button."""
    import comtypes.client
    import pythoncom
    import win32con
    import win32gui

    needles_title = tuple(h.lower().strip() for h in title_hints if h and h.strip())
    exe_set = {e.lower().strip() for e in exe_names if e and e.strip()}
    fg = win32gui.GetForegroundWindow()
    candidates: list[int] = []

    def _enum_cb(hwnd, _extra) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd) or _is_window_cloaked(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            title_lower = title.lower()
            if "j.a.r.v.i.s." in title_lower:
                return True
            matched = bool(title and needles_title and any(t in title_lower for t in needles_title))
            if not matched and exe_set:
                proc_name = _get_process_name_for_hwnd(hwnd)
                matched = bool(proc_name and proc_name in exe_set)
            if matched:
                candidates.append(hwnd)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_enum_cb, None)
    if not candidates:
        return False

    # Try current foreground candidate first (often a floating active call window)
    if fg in candidates:
        candidates.remove(fg)
        candidates.insert(0, fg)

    pythoncom.CoInitialize()
    try:
        uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia_mod.IUIAutomation,
        )
        btn_cond = uia.CreatePropertyCondition(30003, 50000)
        needles = tuple(k.lower() for k in button_keywords)
        excluded = tuple(k.lower() for k in exclude_keywords)
        exact_only = {k.lower() for k in exact_match_only_keywords}

        for hwnd in candidates:
            try:
                if win32gui.GetForegroundWindow() != hwnd:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(hwnd)
                    time.sleep(0.2)
            except Exception:
                pass
            if _invoke_uia_button_on_hwnd(
                hwnd=hwnd,
                uia=uia,
                uia_mod=uia_mod,
                btn_cond=btn_cond,
                needles=needles,
                excluded=excluded,
                exact_only=exact_only,
                retries=retries_per_window,
            ):
                return True
        return False
    except Exception:
        return False
    finally:
        pythoncom.CoUninitialize()


def scroll_browser_window(
    direction: str = "down",
    target_hint: Optional[str] = None,
    steps: int = 4,
) -> bool:
    """Focus Chrome/YouTube (or active non-JARVIS window) and scroll rapidly via mouse wheel / Home / End."""
    import pyautogui
    import win32con
    import win32gui

    hints = ["youtube", "chrome", "edge", "firefox"]
    if target_hint:
        hint_l = target_hint.lower().strip()
        hints = [hint_l] + [h for h in hints if h != hint_l]

    matched_hwnd: Optional[int] = None
    windows_by_priority: list[tuple[int, int]] = []

    def _enum_cb(hwnd, _extra) -> bool:
        try:
            if not win32gui.IsWindowVisible(hwnd) or _is_window_cloaked(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            title_lower = title.lower()
            if not title or "j.a.r.v.i.s." in title_lower:
                return True
            for prio, hint in enumerate(hints):
                if hint in title_lower:
                    windows_by_priority.append((prio, hwnd))
                    break
        except Exception:
            pass
        return True

    win32gui.EnumWindows(_enum_cb, None)
    if windows_by_priority:
        windows_by_priority.sort(key=lambda item: item[0])
        matched_hwnd = windows_by_priority[0][1]
    else:
        fg = win32gui.GetForegroundWindow()
        if fg and win32gui.IsWindowVisible(fg):
            fg_title = win32gui.GetWindowText(fg).strip().lower()
            if fg_title and "j.a.r.v.i.s." not in fg_title:
                matched_hwnd = fg

    if not matched_hwnd:
        return False

    try:
        if win32gui.IsIconic(matched_hwnd):
            win32gui.ShowWindow(matched_hwnd, win32con.SW_RESTORE)
        if win32gui.GetForegroundWindow() != matched_hwnd:
            win32gui.SetForegroundWindow(matched_hwnd)
            time.sleep(0.1)
    except Exception:
        pass

    try:
        left, top, right, bottom = win32gui.GetWindowRect(matched_hwnd)
        cx = (left + right) // 2
        cy = top + max(180, (bottom - top) // 2)
    except Exception:
        cx, cy = pyautogui.size()[0] // 2, pyautogui.size()[1] // 2

    dir_l = direction.lower().strip()
    pyautogui.FAILSAFE = True
    prev_pause = pyautogui.PAUSE
    pyautogui.PAUSE = 0.0
    try:
        pyautogui.moveTo(cx, cy, duration=0.0)
        if dir_l == "top":
            pyautogui.press("home")
        elif dir_l == "bottom":
            pyautogui.press("end")
        else:
            delta = 180 if dir_l == "up" else -180
            for _ in range(max(1, steps)):
                pyautogui.scroll(delta, x=cx, y=cy)
                time.sleep(0.015)
        return True
    finally:
        pyautogui.PAUSE = prev_pause
