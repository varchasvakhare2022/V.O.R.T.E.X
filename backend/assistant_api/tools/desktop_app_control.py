from __future__ import annotations

import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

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
    "brave": {
        "aliases": ["brave", "brave browser"],
        "focus_titles": ["Brave"],
        "launch": ["cmd.exe", "/c", "start", "", "brave"],
        "process_names": ["brave.exe"],
    },
    "firefox": {
        "aliases": ["firefox", "mozilla firefox"],
        "focus_titles": ["Mozilla Firefox", "Firefox"],
        "launch": ["cmd.exe", "/c", "start", "", "firefox"],
        "process_names": ["firefox.exe"],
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
    "telegram": {
        "aliases": ["telegram"],
        "focus_titles": ["Telegram"],
        "launch": ["cmd.exe", "/c", "start", "", "tg:"],
        "process_names": ["Telegram.exe"],
    },
    "word": {
        "aliases": ["word", "microsoft word", "ms word"],
        "focus_titles": ["Word"],
        "launch": ["cmd.exe", "/c", "start", "", "winword"],
        "process_names": ["WINWORD.EXE"],
    },
    "excel": {
        "aliases": ["excel", "microsoft excel", "ms excel"],
        "focus_titles": ["Excel"],
        "launch": ["cmd.exe", "/c", "start", "", "excel"],
        "process_names": ["EXCEL.EXE"],
    },
    "powerpoint": {
        "aliases": ["powerpoint", "microsoft powerpoint", "ms powerpoint", "ppt"],
        "focus_titles": ["PowerPoint"],
        "launch": ["cmd.exe", "/c", "start", "", "powerpnt"],
        "process_names": ["POWERPNT.EXE"],
    },
    "outlook": {
        "aliases": ["outlook", "microsoft outlook"],
        "focus_titles": ["Outlook"],
        "launch": ["cmd.exe", "/c", "start", "", "olk:"],
        "process_names": ["OUTLOOK.EXE", "olk.exe"],
    },
    "teams": {
        "aliases": ["teams", "microsoft teams", "ms teams"],
        "focus_titles": ["Microsoft Teams", "Teams"],
        "launch": ["cmd.exe", "/c", "start", "", "msteams:"],
        "process_names": ["ms-teams.exe", "Teams.exe"],
    },
    "zoom": {
        "aliases": ["zoom"],
        "focus_titles": ["Zoom"],
        "launch": ["cmd.exe", "/c", "start", "", "zoommtg:"],
        "process_names": ["Zoom.exe"],
    },
    "vlc": {
        "aliases": ["vlc", "vlc media player"],
        "focus_titles": ["VLC"],
        "launch": ["cmd.exe", "/c", "start", "", "vlc"],
        "process_names": ["vlc.exe"],
    },
    "obs": {
        "aliases": ["obs", "obs studio"],
        "focus_titles": ["OBS"],
        "launch": ["cmd.exe", "/c", "start", "", "obs64"],
        "process_names": ["obs64.exe", "obs32.exe"],
    },
    "steam": {
        "aliases": ["steam"],
        "focus_titles": ["Steam"],
        "launch": ["cmd.exe", "/c", "start", "", "steam:"],
        "process_names": ["steam.exe"],
    },
    "youtube music": {
        "aliases": ["youtube music", "yt music"],
        "focus_titles": ["YouTube Music"],
        "launch": ["cmd.exe", "/c", "start", "", "https://music.youtube.com"],
        "process_names": [],
        "allow_close": False,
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
        "aliases": ["windows settings", "system settings", "settings", "pc settings"],
        "focus_titles": ["Settings"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-settings:"],
        "process_names": ["SystemSettings.exe"],
    },
    "control panel": {
        "aliases": ["control panel"],
        "focus_titles": ["Control Panel"],
        "launch": ["control.exe"],
        "process_names": [],
        "allow_close": False,
    },
    "device manager": {
        "aliases": ["device manager"],
        "focus_titles": ["Device Manager"],
        "launch": ["cmd.exe", "/c", "start", "", "devmgmt.msc"],
        "process_names": [],
        "allow_close": False,
    },
    "clock": {
        "aliases": ["clock", "alarms", "timer app"],
        "focus_titles": ["Clock"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-clock:"],
        "process_names": ["Time.exe"],
    },
    "store": {
        "aliases": ["microsoft store", "windows store", "store"],
        "focus_titles": ["Microsoft Store"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-windows-store:"],
        "process_names": ["WinStore.App.exe"],
    },
    "photos": {
        "aliases": ["photos", "windows photos"],
        "focus_titles": ["Photos"],
        "launch": ["cmd.exe", "/c", "start", "", "ms-photos:"],
        "process_names": ["PhotosApp.exe"],
    },
    "downloads": {
        "aliases": ["downloads", "downloads folder"],
        "focus_titles": ["Downloads"],
        "launch": ["explorer.exe", str(Path.home() / "Downloads")],
        "process_names": [],
        "allow_close": False,
    },
    "documents": {
        "aliases": ["documents", "documents folder"],
        "focus_titles": ["Documents"],
        "launch": ["explorer.exe", str(Path.home() / "Documents")],
        "process_names": [],
        "allow_close": False,
    },
    "desktop folder": {
        "aliases": ["desktop folder", "my desktop"],
        "focus_titles": ["Desktop"],
        "launch": ["explorer.exe", str(Path.home() / "Desktop")],
        "process_names": [],
        "allow_close": False,
    },
    "pictures": {
        "aliases": ["pictures", "pictures folder"],
        "focus_titles": ["Pictures"],
        "launch": ["explorer.exe", str(Path.home() / "Pictures")],
        "process_names": [],
        "allow_close": False,
    },
}

PROTECTED_PROCESSES = {
    "explorer.exe",
    "csrss.exe",
    "lsass.exe",
    "winlogon.exe",
    "svchost.exe",
    "dwm.exe",
    "services.exe",
    "smss.exe",
    "system",
    "python.exe",
    "electron.exe",
    "node.exe",
    "ollama.exe",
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
    "exit",
)

_UWP_APPS_CACHE: dict[str, str] | None = None


def _get_start_menu_shortcuts() -> list[tuple[str, Path]]:
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    found: list[tuple[str, Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if fname.lower().endswith((".lnk", ".url")):
                    stem = Path(fname).stem.lower()
                    found.append((stem, Path(dirpath) / fname))
    return found


def _get_uwp_apps() -> dict[str, str]:
    global _UWP_APPS_CACHE
    if _UWP_APPS_CACHE is not None:
        return _UWP_APPS_CACHE
    mapping: dict[str, str] = {}
    if sys.platform == "win32":
        try:
            res = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "Get-StartApps | ForEach-Object { \"$($_.Name)|$($_.AppID)\" }",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if "|" in line:
                    name, app_id = line.split("|", 1)
                    n = name.strip().lower()
                    aid = app_id.strip()
                    if n and aid:
                        mapping[n] = aid
        except Exception:
            pass
    _UWP_APPS_CACHE = mapping
    return mapping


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

        if action is None:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No desktop app action was detected.",
                error="The request did not clearly ask to open or close an app.",
            )

        # Handle "close current window" / "close active window" / "close current app"
        if action == "close" and any(
            phrase in lowered for phrase in ("current window", "active window", "this window", "current app", "this app")
        ):
            return self._close_active_window()

        app_key = self._detect_app(lowered)
        if app_key is not None:
            return self._run_catalog_action(action, app_key)

        target_name = self._extract_target_name(query, action)
        if not target_name:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No app or target name was specified.",
                error="Tell me which app, folder, or window you want to open or close.",
            )

        if action == "open":
            return self._open_dynamic_target(target_name)
        return self._close_dynamic_target(target_name)

    def _run_catalog_action(self, action: str, app_key: str) -> ToolResult:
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
                    data=[{"action": "open", "app": app_key, "status": "opened"}],
                )

            if not app.get("allow_close", True):
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Closing {app_key} is blocked.",
                    error=f"{app_key} is marked as non-closable for safety.",
                    data=[{"action": "close", "app": app_key, "status": "blocked"}],
                )

            closed_processes: list[str] = []
            failures: list[str] = []
            for process_name in app.get("process_names", []):
                if process_name.lower() in PROTECTED_PROCESSES:
                    continue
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
                data=[{"action": "close", "app": app_key, "attempted_processes": failures}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Desktop app control failed for {app_key}.",
                error=str(exc),
            )

    def _open_dynamic_target(self, target_name: str) -> ToolResult:
        cleaned = target_name.strip(" \"'.")
        lowered = cleaned.lower()

        # 1. Local path or drive (e.g., "d drive", "c:\\users")
        drive_match = re.match(r"^([a-z])\s*drive$", lowered)
        if drive_match:
            drive_path = f"{drive_match.group(1).upper()}:\\"
            if Path(drive_path).exists():
                subprocess.Popen(["explorer.exe", drive_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Opened {drive_path}.",
                    data=[{"action": "open", "app": drive_path, "status": "opened"}],
                )

        if (":" in cleaned or "\\" in cleaned) and Path(cleaned).exists():
            os.startfile(cleaned)  # type: ignore[attr-defined]
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened {cleaned}.",
                data=[{"action": "open", "app": cleaned, "status": "opened"}],
            )

        # 2. Start Menu shortcut match
        shortcuts = _get_start_menu_shortcuts()
        best_shortcut: Path | None = None
        for stem, sc_path in shortcuts:
            if stem == lowered:
                best_shortcut = sc_path
                break
        if best_shortcut is None:
            for stem, sc_path in shortcuts:
                if lowered in stem and "uninstall" not in stem:
                    best_shortcut = sc_path
                    break

        if best_shortcut is not None:
            subprocess.Popen(
                ["cmd.exe", "/c", "start", "", str(best_shortcut)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened {best_shortcut.stem}.",
                data=[{"action": "open", "app": best_shortcut.stem, "status": "opened", "path": str(best_shortcut)}],
            )

        # 3. Executable on PATH
        exe_path = shutil.which(lowered) or shutil.which(lowered.replace(" ", ""))
        if exe_path:
            subprocess.Popen([exe_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened {cleaned}.",
                data=[{"action": "open", "app": cleaned, "status": "opened"}],
            )

        # 4. Windows StartApps (UWP / Microsoft Store apps)
        uwp = _get_uwp_apps()
        matched_uwp_name = next((name for name in uwp if name == lowered), None) or next(
            (name for name in uwp if lowered in name),
            None,
        )
        if matched_uwp_name:
            app_id = uwp[matched_uwp_name]
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{app_id}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened {matched_uwp_name}.",
                data=[{"action": "open", "app": matched_uwp_name, "status": "opened"}],
            )

        return ToolResult(
            name=self.name,
            success=False,
            summary=f"Could not find installed app '{cleaned}'.",
            error=f"No matching app or shortcut named '{cleaned}' was found on this system.",
        )

    def _close_active_window(self) -> ToolResult:
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="No active window detected.",
                    error="GetForegroundWindow returned null.",
                )
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip() or "active window"
            WM_CLOSE = 0x0010
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Closed {title}.",
                data=[{"action": "close", "app": title, "status": "closed"}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Failed to close active window.",
                error=str(exc),
            )

    def _close_dynamic_target(self, target_name: str) -> ToolResult:
        cleaned = target_name.strip(" \"'.").lower()
        try:
            res = subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    "Get-Process | Select-Object Id, ProcessName, MainWindowTitle | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            import json as _json

            raw = (res.stdout or "").strip()
            procs = _json.loads(raw) if raw else []
            if isinstance(procs, dict):
                procs = [procs]

            killed: list[str] = []
            for p in procs:
                pname = str(p.get("ProcessName") or "")
                title = str(p.get("MainWindowTitle") or "")
                pid = int(p.get("Id") or 0)
                exe_lower = f"{pname.lower()}.exe"
                if pid <= 4 or exe_lower in PROTECTED_PROCESSES or pid == os.getpid():
                    continue
                if cleaned in pname.lower() or (title and cleaned in title.lower()):
                    tk = subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                    if tk.returncode == 0:
                        killed.append(pname)

            if killed:
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"Closed {target_name}.",
                    data=[{"action": "close", "app": target_name, "status": "closed", "closed_processes": killed}],
                )
        except Exception:
            pass

        return ToolResult(
            name=self.name,
            success=False,
            summary=f"{target_name} is not running or could not be closed.",
            error="No matching running process or window was found.",
        )

    def _extract_target_name(self, query: str, action: str) -> str:
        patterns = OPEN_PATTERNS if action == "open" else CLOSE_PATTERNS
        for pat in patterns:
            m = re.search(rf"\b{pat}\s+(?:the\s+|an\s+|a\s+|app\s+)?(?P<target>.+)$", query, re.IGNORECASE)
            if m:
                candidate = m.group("target").strip(" ,.!?\"'")
                candidate = re.sub(r"\b(?:please|now|for me|app|application)\b", "", candidate, flags=re.IGNORECASE).strip()
                if candidate:
                    return candidate
        return ""

    def _detect_action(self, lowered: str) -> str | None:
        for token in OPEN_PATTERNS:
            if re.search(rf"\b{re.escape(token)}\b", lowered):
                return "open"
        for token in CLOSE_PATTERNS:
            if re.search(rf"\b{re.escape(token)}\b", lowered):
                return "close"
        return None

    def _detect_app(self, lowered: str) -> str | None:
        # Match longest alias first so "youtube music" matches before "youtube"
        candidates: list[tuple[int, str, str]] = []
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                candidates.append((len(alias), alias, app_key))
        for _length, alias, app_key in sorted(candidates, reverse=True):
            if re.search(rf"\b{re.escape(alias)}\b", lowered):
                return app_key
        return None
