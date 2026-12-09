"""Normalized vector-stroke generators and safe Win32/PyAutoGUI drawing helper for MS Paint."""

from __future__ import annotations

import math
import time
from typing import Callable, List, Optional, Tuple

Point = Tuple[float, float]
Stroke = List[Point]


def _circle_points(cx: float, cy: float, rx: float, ry: float, steps: int = 24, start_deg: float = 0.0, end_deg: float = 360.0) -> Stroke:
    pts: Stroke = []
    for i in range(steps + 1):
        t = start_deg + (end_deg - start_deg) * (i / steps)
        rad = math.radians(t)
        pts.append((cx + rx * math.cos(rad), cy + ry * math.sin(rad)))
    return pts


def _rect_stroke(x0: float, y0: float, x1: float, y1: float) -> Stroke:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def normalize_paint_subject(raw_subject: str) -> str:
    """Map freeform spoken phrases ('some painting', 'a nice house') to a canonical drawing motif."""
    cleaned = " ".join(raw_subject.lower().strip(" .,!?\"'").split())
    for prefix in ("a ", "an ", "the ", "some ", "nice ", "simple ", "beautiful ", "cute ", "cool "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    aliases = {
        "home": "house",
        "hut": "house",
        "cottage": "house",
        "smile": "smiley",
        "smiley face": "smiley",
        "happy face": "smiley",
        "face": "smiley",
        "landscape": "scenery",
        "nature": "scenery",
        "mountain": "scenery",
        "mountains": "scenery",
        "sunset": "scenery",
        "sunrise": "scenery",
        "painting": "scenery",
        "picture": "scenery",
        "art": "scenery",
        "something": "scenery",
        "anything": "scenery",
        "drawing": "scenery",
        "rose": "flower",
        "lotus": "flower",
        "love": "heart",
        "box": "square",
    }
    if cleaned in aliases:
        return aliases[cleaned]
    for key in (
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
    ):
        if key in cleaned:
            return key
    for word, target in aliases.items():
        if word in cleaned:
            return target
    return cleaned or "scenery"


def _build_normalized_strokes(subject: str) -> List[Stroke]:
    """Build strokes in normalized [-1, 1] canvas space (y downward)."""
    motif = normalize_paint_subject(subject)

    if motif == "house":
        return [
            _rect_stroke(-0.45, -0.05, 0.45, 0.72),                  # main walls
            [(-0.55, -0.05), (0.0, -0.68), (0.55, -0.05)],           # roof
            [(0.22, -0.42), (0.22, -0.65), (0.34, -0.65), (0.34, -0.28)],  # chimney
            _rect_stroke(-0.11, 0.25, 0.11, 0.72),                   # door
            _circle_points(0.06, 0.50, 0.02, 0.02, steps=10),        # doorknob
            _rect_stroke(-0.36, 0.12, -0.18, 0.34),                  # left window
            [(-0.27, 0.12), (-0.27, 0.34)],
            [(-0.36, 0.23), (-0.18, 0.23)],
            _rect_stroke(0.18, 0.12, 0.36, 0.34),                    # right window
            [(0.27, 0.12), (0.27, 0.34)],
            [(0.18, 0.23), (0.36, 0.23)],
            [(-0.75, 0.72), (0.75, 0.72)],                           # ground
        ]

    if motif == "star":
        pts: Stroke = []
        for i in range(11):
            r = 0.72 if i % 2 == 0 else 0.30
            ang = math.radians(-90 + i * 36)
            pts.append((r * math.cos(ang), r * math.sin(ang)))
        return [pts]

    if motif == "heart":
        pts = []
        for i in range(49):
            t = 2 * math.pi * (i / 48)
            x = 16 * (math.sin(t) ** 3)
            y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append((x / 22.0, y / 22.0))
        return [pts]

    if motif == "smiley":
        return [
            _circle_points(0.0, 0.0, 0.65, 0.65, steps=32),
            _circle_points(-0.23, -0.18, 0.07, 0.09, steps=14),
            _circle_points(0.23, -0.18, 0.07, 0.09, steps=14),
            _circle_points(0.0, 0.05, 0.36, 0.32, steps=18, start_deg=25, end_deg=155),
        ]

    if motif == "sun":
        strokes: List[Stroke] = [_circle_points(0.0, 0.0, 0.32, 0.32, steps=26)]
        for i in range(10):
            ang = math.radians(i * 36)
            strokes.append([
                (0.42 * math.cos(ang), 0.42 * math.sin(ang)),
                (0.68 * math.cos(ang), 0.68 * math.sin(ang)),
            ])
        return strokes

    if motif == "tree":
        return [
            [(-0.10, 0.72), (-0.08, 0.12), (0.08, 0.12), (0.10, 0.72)],
            _circle_points(0.0, -0.22, 0.36, 0.32, steps=24),
            _circle_points(-0.26, -0.05, 0.24, 0.22, steps=20),
            _circle_points(0.26, -0.05, 0.24, 0.22, steps=20),
            [(-0.65, 0.72), (0.65, 0.72)],
        ]

    if motif == "flower":
        strokes = [
            [(0.0, 0.12), (0.0, 0.78)],
            [(0.0, 0.52), (-0.22, 0.38), (-0.02, 0.42)],
            [(0.0, 0.56), (0.22, 0.42), (0.02, 0.46)],
            _circle_points(0.0, -0.15, 0.12, 0.12, steps=18),
        ]
        for i in range(6):
            ang = math.radians(i * 60)
            px = 0.26 * math.cos(ang)
            py = -0.15 + 0.26 * math.sin(ang)
            strokes.append(_circle_points(px, py, 0.14, 0.14, steps=16))
        return strokes

    if motif == "car":
        return [
            [(-0.68, 0.32), (-0.68, 0.05), (-0.42, 0.05), (-0.25, -0.26), (0.22, -0.26), (0.42, 0.05), (0.68, 0.08), (0.68, 0.32), (-0.68, 0.32)],
            [(-0.34, 0.05), (-0.21, -0.20), (0.18, -0.20), (0.33, 0.05)],
            _circle_points(-0.36, 0.34, 0.14, 0.14, steps=20),
            _circle_points(0.36, 0.34, 0.14, 0.14, steps=20),
            [(-0.82, 0.48), (0.82, 0.48)],
        ]

    if motif == "boat":
        return [
            [(-0.65, 0.18), (-0.42, 0.48), (0.42, 0.48), (0.65, 0.18), (-0.65, 0.18)],
            [(0.0, 0.18), (0.0, -0.58)],
            [(0.0, -0.56), (0.38, 0.08), (0.0, 0.08)],
            [(-0.82, 0.58), (-0.55, 0.52), (-0.28, 0.58), (0.0, 0.52), (0.28, 0.58), (0.55, 0.52), (0.82, 0.58)],
        ]

    if motif == "fish":
        body = _circle_points(-0.08, 0.0, 0.44, 0.26, steps=26)
        return [
            body,
            [(0.34, -0.02), (0.64, -0.24), (0.64, 0.24), (0.34, 0.02)],
            _circle_points(-0.30, -0.06, 0.05, 0.05, steps=12),
        ]

    if motif == "rocket":
        return [
            [(-0.18, 0.45), (-0.18, -0.25), (0.0, -0.68), (0.18, -0.25), (0.18, 0.45), (-0.18, 0.45)],
            [(-0.18, 0.18), (-0.38, 0.52), (-0.18, 0.45)],
            [(0.18, 0.18), (0.38, 0.52), (0.18, 0.45)],
            _circle_points(0.0, -0.10, 0.09, 0.09, steps=16),
            [(-0.10, 0.45), (0.0, 0.72), (0.10, 0.45)],
        ]

    if motif == "circle":
        return [_circle_points(0.0, 0.0, 0.58, 0.58, steps=34)]

    if motif in ("square", "rectangle"):
        rx = 0.65 if motif == "rectangle" else 0.52
        return [_rect_stroke(-rx, -0.50, rx, 0.50)]

    if motif == "triangle":
        return [[(0.0, -0.60), (0.60, 0.52), (-0.60, 0.52), (0.0, -0.60)]]

    if motif == "diamond":
        return [[(0.0, -0.62), (0.52, 0.0), (0.0, 0.62), (-0.52, 0.0), (0.0, -0.62)]]

    if motif == "spiral":
        pts = []
        steps = 80
        for i in range(steps + 1):
            t = 3.5 * 2 * math.pi * (i / steps)
            r = 0.68 * (i / steps)
            pts.append((r * math.cos(t), r * math.sin(t)))
        return [pts]

    # Default scenic landscape ("scenery" / "painting" / any creative subject)
    scenery: List[Stroke] = [
        _rect_stroke(-0.85, -0.72, 0.85, 0.72),                        # picture frame
        [(-0.85, 0.36), (-0.42, -0.15), (-0.02, 0.32), (0.38, -0.24), (0.85, 0.36)],  # mountains
        _circle_points(-0.48, -0.42, 0.13, 0.13, steps=20),             # sun
        [(-0.66, -0.42), (-0.75, -0.42)],
        [(-0.48, -0.58), (-0.48, -0.66)],
        [(-0.32, -0.52), (-0.25, -0.58)],
        [(0.05, -0.46), (0.11, -0.52), (0.17, -0.46), (0.23, -0.52), (0.29, -0.46)],  # bird
        _rect_stroke(0.26, 0.34, 0.66, 0.68),                           # small cottage
        [(0.20, 0.34), (0.46, 0.14), (0.72, 0.34)],
        [(-0.85, 0.68), (0.85, 0.68)],                                  # ground
    ]
    return scenery


def build_painting_strokes(subject: str, center_x: int, center_y: int, half_w: int, half_h: int) -> List[List[Tuple[int, int]]]:
    """Scale normalized drawing strokes to integer screen coordinates centered on Paint's canvas."""
    norm_strokes = _build_normalized_strokes(subject)
    radius_x = max(60, half_w)
    radius_y = max(60, half_h)
    scaled: List[List[Tuple[int, int]]] = []
    for stroke in norm_strokes:
        if len(stroke) < 2:
            continue
        scaled.append([(int(center_x + x * radius_x), int(center_y + y * radius_y)) for x, y in stroke])
    return scaled


def draw_in_ms_paint(
    subject: str,
    focus_checker: Optional[Callable[[], bool]] = None,
) -> bool:
    """Focus and maximize MS Paint, verify foreground safety, and draw strokes quickly."""
    import pyautogui
    import win32con
    import win32gui

    from utils.gui_helpers import is_window_foreground, wait_for_foreground_window

    if not wait_for_foreground_window("paint", timeout_seconds=10.0, cold_settle_seconds=0.8):
        return False

    fg = win32gui.GetForegroundWindow()
    if not fg or not is_window_foreground("paint"):
        return False

    try:
        win32gui.ShowWindow(fg, win32con.SW_MAXIMIZE)
        time.sleep(0.35)
    except Exception:
        pass

    fg = win32gui.GetForegroundWindow()
    if not fg or not is_window_foreground("paint"):
        return False

    left, top, right, bottom = win32gui.GetWindowRect(fg)
    w = max(500, right - left)
    h = max(400, bottom - top)
    # Stay strictly inside the white Paint canvas (clear of the ~240px top ribbon & bottom status bar)
    canvas_top = top + max(280, int(h * 0.35))
    canvas_bottom = bottom - max(90, int(h * 0.14))
    center_x = (left + right) // 2
    center_y = (canvas_top + canvas_bottom) // 2
    half_h = max(80, int((canvas_bottom - canvas_top) * 0.40))
    half_w = min(int(w * 0.28), int(half_h * 1.40))

    strokes = build_painting_strokes(subject, center_x, center_y, half_w, half_h)
    if not strokes:
        return False

    pyautogui.FAILSAFE = True
    prev_pause = pyautogui.PAUSE
    pyautogui.PAUSE = 0.0
    try:
        for stroke in strokes:
            if focus_checker is not None:
                if not focus_checker():
                    return False
            elif not is_window_foreground("paint"):
                return False

            x0, y0 = stroke[0]
            pyautogui.moveTo(x0, y0, duration=0.0)
            pyautogui.mouseDown(button="left")
            try:
                for x, y in stroke[1:]:
                    pyautogui.moveTo(x, y, duration=0.006)
                    time.sleep(0.004)
            finally:
                pyautogui.mouseUp(button="left")
            time.sleep(0.02)
        return True
    finally:
        pyautogui.PAUSE = prev_pause
