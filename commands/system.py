"""Windows system utilities: time, date, battery, CPU, RAM, disk, volume, lock, shutdown/restart."""

from __future__ import annotations

import ctypes
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import psutil

from core.safety import SafetyGuard
from core.types import CommandResult, PendingAction
from utils.helpers import strip_wake_and_fillers
from utils.logger import get_logger

logger = get_logger("commands.system")


class WindowsVolumeController:
    """Controls Windows master speaker volume using Core Audio (pycaw)."""

    def _get_endpoint(self):
        import pythoncom
        from pycaw.pycaw import AudioUtilities

        pythoncom.CoInitialize()
        speakers = AudioUtilities.GetSpeakers()
        return speakers.EndpointVolume

    def get_level_percent(self) -> int:
        endpoint = self._get_endpoint()
        return round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)

    def set_level_percent(self, percent: int) -> int:
        clamped = max(0, min(100, int(percent)))
        endpoint = self._get_endpoint()
        endpoint.SetMasterVolumeLevelScalar(clamped / 100.0, None)
        return clamped

    def change_by(self, delta: int) -> int:
        current = self.get_level_percent()
        return self.set_level_percent(current + delta)

    def set_mute(self, mute: bool) -> None:
        endpoint = self._get_endpoint()
        endpoint.SetMute(1 if mute else 0, None)


class SystemCommandHandler:
    """Handles local system diagnostics, volume, lock, and confirmation-gated power commands."""

    def __init__(
        self,
        safety_guard: SafetyGuard,
        volume_controller: Optional[WindowsVolumeController] = None,
        lock_fn: Optional[Callable[[], object]] = None,
        power_runner: Optional[Callable[[list[str]], object]] = None,
    ) -> None:
        self.safety = safety_guard
        self.volume = volume_controller or WindowsVolumeController()
        self._lock_fn = lock_fn or (lambda: ctypes.windll.user32.LockWorkStation())
        self._power_runner = power_runner or (lambda cmd: subprocess.Popen(cmd))

    def handle(self, text: str) -> CommandResult:
        norm = strip_wake_and_fillers(text)
        if not norm:
            return CommandResult(handled=False, success=False, response_text="")

        # Time & Date
        if any(
            p in norm
            for p in (
                "what time",
                "what is the time",
                "whats the time",
                "current time",
                "tell me the time",
                "time is it",
            )
        ) or norm == "time":
            now_str = datetime.now().strftime("%I:%M %p")
            reply = f"The current time is {now_str}."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

        if any(
            p in norm
            for p in (
                "what date",
                "what is the date",
                "whats the date",
                "what is todays date",
                "what is today s date",
                "current date",
                "tell me the date",
                "today date",
                "todays date",
                "today s date",
                "what day is it",
            )
        ) or norm == "date":
            date_str = datetime.now().strftime("%A, %B %d, %Y")
            reply = f"Today is {date_str}."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

        # System monitoring
        if "battery" in norm:
            return self._battery_status()

        if any(p in norm for p in ("cpu usage", "cpu status", "processor usage", "check cpu")):
            return self._cpu_status()

        if any(p in norm for p in ("ram usage", "memory usage", "check ram", "check memory", "ram status")):
            return self._ram_status()

        if any(p in norm for p in ("disk space", "disk usage", "storage space", "check disk", "free space")):
            return self._disk_status()

        if any(p in norm for p in ("system status", "system health", "pc status", "computer status")):
            return self._full_system_status()

        # Volume control
        vol_result = self._handle_volume(norm)
        if vol_result is not None:
            return vol_result

        # Lock workstation
        if any(p in norm for p in ("lock computer", "lock the computer", "lock pc", "lock my pc", "lock screen", "lock laptop")):
            return self._lock_computer()

        # Confirmation-gated destructive power actions
        if re.search(
            r"\b(?:shut\s*down|shutdown|power\s+off|(?:turn|switch)\s+off(?:\s+(?:the|my))?\s*(?:pc|computer|laptop|system|windows)?)\b",
            norm,
        ) and not any(app in norm for app in ("jarvis", "chrome", "whatsapp", "notepad", "edge")):
            return self.safety.request_confirmation(
                PendingAction(
                    action_id="shutdown",
                    description="Shut down your Windows computer",
                    callback=self._execute_shutdown,
                )
            )

        if re.search(
            r"\b(?:re-?\s*start|reboot)(?:\s+(?:the|my))?(?:\s+(?:pc|computer|laptop|system|windows))?\b",
            norm,
        ) and not any(app in norm for app in ("jarvis", "chrome", "whatsapp", "notepad", "edge")):
            return self.safety.request_confirmation(
                PendingAction(
                    action_id="restart",
                    description="Restart your Windows computer",
                    callback=self._execute_restart,
                )
            )

        return CommandResult(handled=False, success=False, response_text="")

    def _battery_status(self) -> CommandResult:
        bat = psutil.sensors_battery()
        if bat is None:
            reply = "No battery detected on this system (likely running on AC desktop power)."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        status = "plugged in and charging" if bat.power_plugged else "on battery power"
        reply = f"Battery is at {round(bat.percent)}% and {status}."
        return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

    def _cpu_status(self) -> CommandResult:
        pct = psutil.cpu_percent(interval=0.2)
        cores = psutil.cpu_count(logical=True) or 1
        reply = f"CPU usage is currently {pct:.1f}% across {cores} logical cores."
        return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

    def _ram_status(self) -> CommandResult:
        vm = psutil.virtual_memory()
        used_gb = vm.used / (1024 ** 3)
        total_gb = vm.total / (1024 ** 3)
        reply = f"RAM usage is {vm.percent:.1f}% ({used_gb:.1f} GB used of {total_gb:.1f} GB)."
        return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

    def _disk_status(self) -> CommandResult:
        drive_root = Path.home().anchor or "C:\\"
        usage = psutil.disk_usage(drive_root)
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        reply = f"Drive {drive_root} has {free_gb:.1f} GB free out of {total_gb:.1f} GB ({usage.percent:.1f}% used)."
        return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

    def _full_system_status(self) -> CommandResult:
        cpu = psutil.cpu_percent(interval=0.2)
        vm = psutil.virtual_memory()
        bat = psutil.sensors_battery()
        bat_part = f", Battery {round(bat.percent)}%" if bat is not None else ""
        reply = f"System status: CPU {cpu:.1f}%, RAM {vm.percent:.1f}%{bat_part}."
        return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

    def _handle_volume(self, norm: str) -> Optional[CommandResult]:
        try:
            if norm in ("mute", "mute volume", "mute audio", "mute sound"):
                self.volume.set_mute(True)
                return CommandResult(handled=True, success=True, response_text="Audio muted.", spoken_text="Muted.")

            if norm in ("unmute", "unmute volume", "unmute audio", "unmute sound"):
                self.volume.set_mute(False)
                return CommandResult(handled=True, success=True, response_text="Audio unmuted.", spoken_text="Audio unmuted.")

            set_match = re.match(r"^(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*(?:percent)?$", norm)
            if set_match:
                level = self.volume.set_level_percent(int(set_match.group(1)))
                reply = f"Volume set to {level}%."
                return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

            if any(p in norm for p in ("volume up", "increase volume", "turn up volume", "raise volume")):
                level = self.volume.change_by(10)
                reply = f"Volume increased to {level}%."
                return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

            if any(p in norm for p in ("volume down", "decrease volume", "turn down volume", "lower volume")):
                level = self.volume.change_by(-10)
                reply = f"Volume decreased to {level}%."
                return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)

            if any(p in norm for p in ("check volume", "current volume", "what is the volume")):
                level = self.volume.get_level_percent()
                reply = f"Current volume is {level}%."
                return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        except Exception as exc:
            err = f"Could not adjust Windows volume: {exc}"
            logger.exception(err)
            return CommandResult(handled=True, success=False, response_text=err, spoken_text=err)
        return None

    def _lock_computer(self) -> CommandResult:
        try:
            self._lock_fn()
            logger.info("Locked Windows workstation")
            reply = "Locking your computer."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        except Exception as exc:
            err = f"Failed to lock workstation: {exc}"
            logger.exception(err)
            return CommandResult(handled=True, success=False, response_text=err, spoken_text=err)

    def _execute_shutdown(self) -> CommandResult:
        try:
            self._power_runner(["shutdown", "/s", "/t", "5"])
            logger.warning("Initiated Windows shutdown (/s /t 5)")
            reply = "Shutting down Windows in 5 seconds."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        except Exception as exc:
            err = f"Failed to initiate shutdown: {exc}"
            logger.exception(err)
            return CommandResult(handled=True, success=False, response_text=err, spoken_text=err)

    def _execute_restart(self) -> CommandResult:
        try:
            self._power_runner(["shutdown", "/r", "/t", "5"])
            logger.warning("Initiated Windows restart (/r /t 5)")
            reply = "Restarting Windows in 5 seconds."
            return CommandResult(handled=True, success=True, response_text=reply, spoken_text=reply)
        except Exception as exc:
            err = f"Failed to initiate restart: {exc}"
            logger.exception(err)
            return CommandResult(handled=True, success=False, response_text=err, spoken_text=err)
