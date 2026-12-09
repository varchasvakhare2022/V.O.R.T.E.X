from __future__ import annotations

import ctypes
import re
import subprocess

from django.conf import settings

from .base import BaseTool, ToolResult
from .desktop_app_control import APP_CATALOG


class WindowManagerTool(BaseTool):
    name = "window_manager"

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_WINDOW_MANAGER_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Window management is disabled.",
                error="VORTEX_WINDOW_MANAGER_ENABLED is false.",
            )

        lowered = query.lower()
        if any(token in lowered for token in ("active window", "current window", "focused window", "window title")):
            title = self._get_active_window_title()
            return ToolResult(
                name=self.name,
                success=bool(title),
                summary="Read the active window title." if title else "Could not detect the active window title.",
                data=[{"action": "read_active_window", "title": title}],
                error=None if title else "No active window title was available.",
            )

        if any(token in lowered for token in ("focus ", "switch to ", "activate ")):
            app_key = self._detect_app(lowered)
            if not app_key:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="No supported app was detected for window focus.",
                    error="The requested app is not in the Phase 1 focus allowlist.",
                )
            return self._focus_app(app_key)

        return ToolResult(
            name=self.name,
            success=False,
            summary="No window management action was detected.",
            error="Supported Phase 1 actions are reading the active window and focusing a supported app.",
        )

    def _get_active_window_title(self) -> str:
        user32 = ctypes.windll.user32
        handle = user32.GetForegroundWindow()
        if not handle:
            return ""
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value.strip()

    def _detect_app(self, lowered: str) -> str | None:
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                if re.search(rf"\b{re.escape(alias)}\b", lowered):
                    return app_key
        return None

    def _focus_app(self, app_key: str) -> ToolResult:
        candidates = list(APP_CATALOG[app_key].get("focus_titles", [])) + list(APP_CATALOG[app_key].get("aliases", []))
        powershell_candidates = ", ".join(f"'{candidate}'" for candidate in candidates)
        try:
            result = subprocess.run(
                [
                    "powershell.exe",
                    "-Command",
                    (
                        "$wshell = New-Object -ComObject WScript.Shell; "
                        f"$targets = @({powershell_candidates}); "
                        "$focused = $false; "
                        "foreach ($target in $targets) { "
                        "  if ($wshell.AppActivate($target)) { "
                        "    $focused = $true; "
                        "    break; "
                        "  } "
                        "} "
                        "if ($focused) { exit 0 } else { exit 1 }"
                    ),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                shell=False,
            )
            if result.returncode != 0:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Could not focus {app_key}.",
                    error=f"{app_key} was not found as an active window.",
                    data=[{"action": "focus_app", "app": app_key}],
                )

            title = self._get_active_window_title()
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Focused {app_key}.",
                data=[{"action": "focus_app", "app": app_key, "title_after_focus": title}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Failed to focus {app_key}.",
                error=str(exc),
            )
