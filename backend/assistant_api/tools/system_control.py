from __future__ import annotations

import ctypes
import re
import subprocess

from ..security import get_security_guardian
from .base import BaseTool, ToolResult


WM_APPCOMMAND = 0x0319
APPCOMMAND_VOLUME_MUTE = 0x80000
APPCOMMAND_VOLUME_DOWN = 0x90000
APPCOMMAND_VOLUME_UP = 0xA0000
APPCOMMAND_MEDIA_NEXTTRACK = 0xB0000
APPCOMMAND_MEDIA_PREVIOUSTRACK = 0xC0000
APPCOMMAND_MEDIA_PLAY_PAUSE = 0xE0000

SETTINGS_URI_MAP = {
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "network": "ms-settings:network",
    "bluetooth": "ms-settings:bluetooth",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "battery": "ms-settings:batterysaver",
    "power": "ms-settings:powersleep",
    "camera privacy": "ms-settings:privacy-camera",
    "microphone privacy": "ms-settings:privacy-microphone",
    "windows update": "ms-settings:windowsupdate",
    "settings": "ms-settings:",
}


class SystemControlTool(BaseTool):
    name = "system_control"

    def run(self, query: str) -> ToolResult:
        lowered = query.lower().strip()

        if any(tok in lowered for tok in ("lock laptop", "lock screen", "lock pc", "lock computer", "lock vortex")):
            get_security_guardian().lock_now(reason="assistant_command", message="Locked via VORTEX command.")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Locked the laptop.",
                data=[{"action": "lock_screen"}],
            )

        if "mute" in lowered or "unmute" in lowered:
            self._send_app_command(APPCOMMAND_VOLUME_MUTE)
            return ToolResult(
                name=self.name,
                success=True,
                summary="Toggled system volume mute.",
                data=[{"action": "volume_mute"}],
            )

        if "volume" in lowered or "sound" in lowered:
            if any(tok in lowered for tok in ("up", "increase", "raise", "louder", "badha")):
                for _ in range(5):
                    self._send_app_command(APPCOMMAND_VOLUME_UP)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary="Increased system volume.",
                    data=[{"action": "volume_up"}],
                )
            if any(tok in lowered for tok in ("down", "decrease", "lower", "quieter", "kam")):
                for _ in range(5):
                    self._send_app_command(APPCOMMAND_VOLUME_DOWN)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary="Decreased system volume.",
                    data=[{"action": "volume_down"}],
                )

        if any(tok in lowered for tok in ("play music", "pause music", "play/pause", "resume music", "pause media", "play media")):
            self._send_app_command(APPCOMMAND_MEDIA_PLAY_PAUSE)
            return ToolResult(
                name=self.name,
                success=True,
                summary="Toggled media play/pause.",
                data=[{"action": "media_play_pause"}],
            )

        if any(tok in lowered for tok in ("next track", "next song", "skip song", "skip track")):
            self._send_app_command(APPCOMMAND_MEDIA_NEXTTRACK)
            return ToolResult(
                name=self.name,
                success=True,
                summary="Skipped to next media track.",
                data=[{"action": "media_next"}],
            )

        if any(tok in lowered for tok in ("previous track", "previous song", "last song")):
            self._send_app_command(APPCOMMAND_MEDIA_PREVIOUSTRACK)
            return ToolResult(
                name=self.name,
                success=True,
                summary="Returned to previous media track.",
                data=[{"action": "media_previous"}],
            )

        if "brightness" in lowered:
            target = self._extract_brightness_target(lowered)
            if target is not None:
                ok, msg = self._set_brightness(target)
                return ToolResult(
                    name=self.name,
                    success=ok,
                    summary=msg,
                    data=[{"action": "brightness", "level": target}],
                    error=None if ok else msg,
                )

        for key, uri in SETTINGS_URI_MAP.items():
            if key in lowered and any(v in lowered for v in ("open ", "show ", "launch ", "go to ")):
                subprocess.Popen(["cmd.exe", "/c", "start", "", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Opened Windows {key} settings.",
                    data=[{"action": "open_settings", "target": key, "uri": uri}],
                )

        return ToolResult(
            name=self.name,
            success=False,
            summary="No supported system control command was matched.",
            error="Supported actions: lock screen, volume up/down/mute, media play/pause/next/prev, brightness %, and Windows Settings.",
        )

    def _send_app_command(self, cmd: int) -> None:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow() or user32.GetDesktopWindow()
        user32.SendMessageW(hwnd, WM_APPCOMMAND, hwnd, cmd)

    def _extract_brightness_target(self, lowered: str) -> int | None:
        match = re.search(r"\b(\d{1,3})\s*%?", lowered)
        if match:
            return max(5, min(100, int(match.group(1))))
        if any(tok in lowered for tok in ("up", "increase", "brighter", "max", "full")):
            return 85
        if any(tok in lowered for tok in ("down", "decrease", "dim", "low")):
            return 35
        return None

    def _set_brightness(self, level: int) -> tuple[bool, str]:
        try:
            ps = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {int(level)})"
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", ps],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=4,
            )
            if res.returncode == 0:
                return True, f"Set screen brightness to {level}%."
            return False, "Display driver does not expose WMI brightness control."
        except Exception as exc:
            return False, str(exc)
