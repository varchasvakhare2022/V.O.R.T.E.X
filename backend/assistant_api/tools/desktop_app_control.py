from __future__ import annotations

import re
import subprocess

from django.conf import settings

from .base import BaseTool, ToolResult


APP_CATALOG: dict[str, dict] = {
    "notepad": {
        "aliases": ["notepad"],
        "focus_titles": ["Notepad"],
        "launch": ["notepad.exe"],
        "process_names": ["notepad.exe"],
    },
    "calculator": {
        "aliases": ["calculator", "calc"],
        "focus_titles": ["Calculator"],
        "launch": ["calc.exe"],
        "process_names": ["CalculatorApp.exe", "calc.exe"],
    },
    "paint": {
        "aliases": ["paint", "mspaint"],
        "focus_titles": ["Paint"],
        "launch": ["mspaint.exe"],
        "process_names": ["mspaint.exe"],
    },
    "cmd": {
        "aliases": ["cmd", "command prompt", "terminal"],
        "focus_titles": ["Command Prompt", "Windows Terminal"],
        "launch": ["cmd.exe"],
        "process_names": ["cmd.exe", "WindowsTerminal.exe"],
    },
    "powershell": {
        "aliases": ["powershell", "power shell"],
        "focus_titles": ["PowerShell", "Windows PowerShell"],
        "launch": ["powershell.exe"],
        "process_names": ["powershell.exe", "pwsh.exe"],
    },
    "task manager": {
        "aliases": ["task manager", "taskmgr"],
        "focus_titles": ["Task Manager"],
        "launch": ["taskmgr.exe"],
        "process_names": ["Taskmgr.exe"],
    },
    "file explorer": {
        "aliases": ["file explorer", "explorer", "windows explorer"],
        "focus_titles": ["File Explorer", "Explorer"],
        "launch": ["explorer.exe"],
        "process_names": ["explorer.exe"],
        "allow_close": False,
    },
    "chrome": {
        "aliases": ["chrome", "google chrome"],
        "focus_titles": ["Chrome", "Google Chrome"],
        "launch": ["cmd.exe", "/c", "start", "", "chrome"],
        "process_names": ["chrome.exe"],
    },
    "edge": {
        "aliases": ["edge", "microsoft edge"],
        "focus_titles": ["Microsoft Edge", "Edge"],
        "launch": ["cmd.exe", "/c", "start", "", "msedge"],
        "process_names": ["msedge.exe"],
    },
    "vscode": {
        "aliases": ["vscode", "vs code", "visual studio code", "code"],
        "focus_titles": ["Visual Studio Code", "Code"],
        "launch": ["cmd.exe", "/c", "start", "", "code"],
        "process_names": ["Code.exe"],
    },
    "spotify": {
        "aliases": ["spotify"],
        "focus_titles": ["Spotify"],
        "launch": ["cmd.exe", "/c", "start", "", "spotify:"],
        "process_names": ["Spotify.exe"],
    },
    "discord": {
        "aliases": ["discord"],
        "focus_titles": ["Discord"],
        "launch": ["cmd.exe", "/c", "start", "", "discord:"],
        "process_names": ["Discord.exe"],
    },
    "whatsapp": {
        "aliases": ["whatsapp", "whats app"],
        "focus_titles": ["WhatsApp"],
        "launch": ["cmd.exe", "/c", "start", "", "whatsapp:"],
        "process_names": ["WhatsApp.exe"],
    },
    "youtube": {
        "aliases": ["youtube"],
        "focus_titles": ["YouTube"],
        "launch": ["cmd.exe", "/c", "start", "", "https://www.youtube.com"],
        "process_names": [],
        "allow_close": False,
    },
    "gmail": {
        "aliases": ["gmail"],
        "focus_titles": ["Gmail"],
        "launch": ["cmd.exe", "/c", "start", "", "https://mail.google.com"],
        "process_names": [],
        "allow_close": False,
    },
    "camera": {
        "aliases": ["camera app", "windows camera"],
        "focus_titles": ["Camera"],
        "launch": ["cmd.exe", "/c", "start", "", "microsoft.windows.camera:"],
        "process_names": ["WindowsCamera.exe"],
    },
    "snipping tool": {
        "aliases": ["snipping tool", "snip"],
        "focus_titles": ["Snipping Tool"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-screenclip:"],
        "process_names": ["SnippingTool.exe"],
    },
    "settings": {
        "aliases": ["windows settings", "system settings"],
        "focus_titles": ["Settings"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-settings:"],
        "process_names": ["SystemSettings.exe"],
    },
}

OPEN_PATTERNS = (
    "open",
    "launch",
    "start",
    "run",
)
CLOSE_PATTERNS = (
    "close",
    "quit",
    "kill",
    "stop",
)


class DesktopAppControlTool(BaseTool):
    name = "desktop_app_control"

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_APP_CONTROL_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Desktop app control is disabled.",
                error="VORTEX_APP_CONTROL_ENABLED is false.",
            )

        lowered = query.lower().strip()
        action = self._detect_action(lowered)
        app_key = self._detect_app(lowered)

        if action is None:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No desktop app action was detected.",
                error="The request did not clearly ask to open or close an allowed app.",
            )

        if app_key is None:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No supported app was detected for desktop control.",
                error="The requested app is not in the allowed app list.",
                data=[
                    {
                        "allowed_apps": sorted(APP_CATALOG.keys()),
                    }
                ],
            )

        app = APP_CATALOG[app_key]

        try:
            if action == "open":
                subprocess.Popen(
                    app["launch"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Opened {app_key}.",
                    data=[
                        {
                            "action": "open",
                            "app": app_key,
                            "status": "opened",
                        }
                    ],
                )

            if not app.get("allow_close", True):
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Closing {app_key} is blocked.",
                    error=f"{app_key} is marked as non-closable for safety.",
                )

            closed_processes: list[str] = []
            failures: list[str] = []
            for process_name in app.get("process_names", []):
                result = subprocess.run(
                    ["taskkill", "/IM", process_name, "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    check=False,
                )
                if result.returncode == 0:
                    closed_processes.append(process_name)
                else:
                    failures.append(process_name)

            if closed_processes:
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Closed {app_key}.",
                    data=[
                        {
                            "action": "close",
                            "app": app_key,
                            "status": "closed",
                            "closed_processes": closed_processes,
                        }
                    ],
                )

            return ToolResult(
                name=self.name,
                success=False,
                summary=f"{app_key} was not running or could not be closed.",
                error="No matching running process was terminated.",
                data=[
                    {
                        "action": "close",
                        "app": app_key,
                        "attempted_processes": failures,
                    }
                ],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Desktop app control failed for {app_key}.",
                error=str(exc),
            )

    def _detect_action(self, lowered: str) -> str | None:
        for token in OPEN_PATTERNS:
            if re.search(rf"\b{re.escape(token)}\b", lowered):
                return "open"
        for token in CLOSE_PATTERNS:
            if re.search(rf"\b{re.escape(token)}\b", lowered):
                return "close"
        return None

    def _detect_app(self, lowered: str) -> str | None:
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                if re.search(rf"\b{re.escape(alias)}\b", lowered):
                    return app_key
        return None
