from __future__ import annotations

import ctypes
from ctypes import wintypes
import difflib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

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
        "aliases": ["chrome", "google chrome", "shrome", "crome", "grome", "chrom", "google shrome", "krome", "crow"],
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
        "aliases": ["brave", "brave browser", "brave bowser"],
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
    "antigravity": {
        "aliases": ["antigravity", "antigravity ide", "anti gravity", "anti-gravity"],
        "focus_titles": ["Antigravity IDE", "Antigravity"],
        "launch": None,
        "process_names": ["Antigravity.exe", "Antigravity IDE.exe"],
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
        "process_names": ["WhatsApp.exe", "WhatsApp.Root.exe"],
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
_START_MENU_CACHE: tuple[float, list[tuple[str, Path]]] | None = None

SW_RESTORE = 9
SW_MAXIMIZE = 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_OWN_PROCESS_ID = os.getpid()


def _normalize_app_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _get_start_menu_shortcuts() -> list[tuple[str, Path]]:
    global _START_MENU_CACHE
    now = time.monotonic()
    if _START_MENU_CACHE is not None and (now - _START_MENU_CACHE[0]) < 30.0:
        return _START_MENU_CACHE[1]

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
    _START_MENU_CACHE = (now, found)
    return found


def _query_process_exe_name(pid: int) -> str:
    if pid <= 0 or sys.platform != "win32":
        return ""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    except Exception:
        return ""
    finally:
        kernel32.CloseHandle(handle)
    return ""


def enumerate_app_windows() -> list[dict]:
    """List visible/minimized top-level application windows with title, exe name, and state."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    windows: list[dict] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in {"Program Manager", "VORTEX Desktop"}:
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == _OWN_PROCESS_ID:
            return True
        exe_name = _query_process_exe_name(pid.value)
        windows.append(
            {
                "hwnd": int(hwnd),
                "title": title,
                "pid": int(pid.value),
                "exe": exe_name,
                "is_minimized": bool(user32.IsIconic(hwnd)),
                "is_maximized": bool(user32.IsZoomed(hwnd)),
            }
        )
        return True

    user32.EnumWindows(_enum_cb, 0)
    return windows


def bring_window_to_front(hwnd: int, *, maximize: bool = False) -> tuple[bool, bool]:
    """Restore if minimized, maximize when requested, and transfer Windows foreground focus."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    was_minimized = bool(user32.IsIconic(hwnd))
    if was_minimized:
        user32.ShowWindow(hwnd, SW_RESTORE)
    if maximize:
        user32.ShowWindow(hwnd, SW_MAXIMIZE)

    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    cur_tid = kernel32.GetCurrentThreadId()
    attached = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    finally:
        if attached and fg_tid:
            try:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
            except Exception:
                pass
    time.sleep(0.05)
    return was_minimized, bool(user32.IsZoomed(hwnd))


def find_matching_window(
    *,
    aliases: list[str] | None = None,
    focus_titles: list[str] | None = None,
    process_names: list[str] | None = None,
    target_name: str = "",
) -> dict | None:
    """Find best matching open or minimized window by process name, title substring, or normalized form."""
    windows = enumerate_app_windows()
    if not windows:
        return None

    proc_targets = {p.lower() for p in (process_names or []) if p}
    proc_stems = {_normalize_app_token(Path(p).stem) for p in proc_targets}
    title_terms = [t.strip().lower() for t in [*(focus_titles or []), *(aliases or []), target_name] if t and t.strip()]
    norm_terms = [_normalize_app_token(t) for t in title_terms if len(_normalize_app_token(t)) >= 3]

    best_score = -1
    best_win: dict | None = None
    for win in windows:
        title_low = win["title"].lower()
        title_norm = _normalize_app_token(title_low)
        exe_low = (win.get("exe") or "").lower()
        exe_stem_norm = _normalize_app_token(Path(exe_low).stem) if exe_low else ""

        score = 0
        if exe_low and exe_low in proc_targets:
            score = max(score, 100)
        if exe_stem_norm and exe_stem_norm in proc_stems:
            score = max(score, 95)
        if exe_stem_norm and any(nt == exe_stem_norm or nt in exe_stem_norm for nt in norm_terms):
            score = max(score, 85)
        for term in title_terms:
            if term == title_low:
                score = max(score, 90)
            elif re.search(rf"\b{re.escape(term)}\b", title_low):
                score = max(score, 75)
            elif term in title_low:
                score = max(score, 65)
        for nt in norm_terms:
            if nt in title_norm:
                score = max(score, 55)

        if score <= 0:
            continue
        # Prefer minimized windows only slightly less? No, prioritize higher confidence, then non-empty title
        if score > best_score:
            best_score = score
            best_win = win

    return best_win


def get_installed_app_names(limit: int = 40) -> list[str]:
    """Collect installed Start Menu + Catalog app names for STT vocabulary priming and fuzzy recovery."""
    names: dict[str, str] = {}
    for app_key, cfg in APP_CATALOG.items():
        disp = (cfg.get("focus_titles") or [app_key.title()])[0]
        names[_normalize_app_token(disp)] = disp
    for stem, _path in _get_start_menu_shortcuts():
        if "uninstall" in stem or len(stem) < 2:
            continue
        cleaned = re.sub(r"\s+", " ", stem).strip()
        pretty = " ".join(w if w.isupper() else w.capitalize() for w in cleaned.split())
        names.setdefault(_normalize_app_token(cleaned), pretty)
    # Put high-signal developer & daily apps first cleanly
    ordered = sorted(names.values(), key=lambda n: (n.lower() not in {"antigravity", "antigravity ide", "chrome", "google chrome", "visual studio code", "brave", "discord", "spotify", "whatsapp"}, n.lower()))
    return ordered[:limit]


def resolve_known_app_name(target: str) -> str | None:
    """Resolve exact, normalized, or high-confidence fuzzy match against catalog, shortcuts, and windows."""
    cleaned = (target or "").strip(" ,.!?\"'")
    if not cleaned:
        return None
    low = cleaned.lower()
    norm = _normalize_app_token(low)
    if not norm:
        return None

    # 1. Exact/normalized catalog match (plus generic 'browser' -> chrome)
    for app_key, cfg in APP_CATALOG.items():
        for alias in cfg.get("aliases", []):
            if alias.lower() == low or _normalize_app_token(alias) == norm:
                return app_key
    if low in {"browser", "web browser", "internet browser"}:
        return "chrome"

    # 2. Running windows
    if find_matching_window(target_name=cleaned):
        return cleaned

    # 3. Start Menu shortcuts exact/normalized/substring
    shortcuts = _get_start_menu_shortcuts()
    for stem, _sc in shortcuts:
        if "uninstall" in stem:
            continue
        if stem == low or _normalize_app_token(stem) == norm:
            return stem
    if len(norm) >= 4:
        for stem, _sc in shortcuts:
            if "uninstall" in stem:
                continue
            if low in stem or norm in _normalize_app_token(stem):
                return stem

    # 4. High-confidence fuzzy match (only for plausible multi-char words)
    if len(norm) >= 5:
        best_ratio = 0.0
        best_match: str | None = None
        candidates = [(alias, app_key) for app_key, cfg in APP_CATALOG.items() for alias in cfg.get("aliases", [])]
        candidates.extend((stem, stem) for stem, _sc in shortcuts if "uninstall" not in stem)
        for cand_str, resolved in candidates:
            cn = _normalize_app_token(cand_str)
            if not cn:
                continue
            ratio = difflib.SequenceMatcher(None, norm, cn).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_match = resolved
        if best_ratio >= 0.78:
            return best_match

    return None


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
            return self._run_catalog_action(action, app_key, raw_query=lowered)

        target_name = self._extract_target_name(query, action)
        if not target_name or target_name.strip().lower() in {"it", "it again", "that", "that again", "this", "them"}:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Please specify the app name (for example, 'open Chrome' or 'close Chrome').",
                error="No unambiguous app, folder, or window name was specified.",
            )

        resolved_catalog = resolve_known_app_name(target_name)
        if resolved_catalog is not None and resolved_catalog in APP_CATALOG:
            return self._run_catalog_action(action, resolved_catalog, raw_query=lowered)

        if action == "open":
            return self._open_dynamic_target(target_name, raw_query=lowered)
        return self._close_dynamic_target(target_name)

    def _run_catalog_action(self, action: str, app_key: str, *, raw_query: str = "") -> ToolResult:
        app = APP_CATALOG[app_key]
        try:
            if action == "open":
                wants_new_instance = any(tok in raw_query for tok in ("new window", "new tab", "incognito", "private window"))
                if not wants_new_instance:
                    existing = find_matching_window(
                        aliases=app.get("aliases", []),
                        focus_titles=app.get("focus_titles", []),
                        process_names=app.get("process_names", []),
                        target_name=app_key,
                    )
                    if existing:
                        was_min, _ = bring_window_to_front(existing["hwnd"], maximize=True)
                        status_label = "maximized_existing" if was_min or not existing.get("is_maximized") else "focused_existing"
                        action_phrase = "Restored and maximized" if was_min else "Maximized and focused"
                        return ToolResult(
                            name=self.name,
                            success=True,
                            summary=f"{action_phrase} existing {app_key} window ({existing['title']}).",
                            data=[
                                {
                                    "action": "open",
                                    "app": app_key,
                                    "status": status_label,
                                    "was_minimized": was_min,
                                    "window_title": existing["title"],
                                }
                            ],
                        )

                if app.get("launch"):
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

                return self._open_dynamic_target(app_key, raw_query=raw_query, skip_existing_check=True)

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

    def _open_dynamic_target(
        self,
        target_name: str,
        *,
        raw_query: str = "",
        skip_existing_check: bool = False,
    ) -> ToolResult:
        cleaned = target_name.strip(" \"'.")
        lowered = cleaned.lower()
        norm_target = _normalize_app_token(lowered)

        # 0. Check already-open/minimized window first unless user explicitly asked for a new window
        wants_new = any(tok in raw_query for tok in ("new window", "new tab"))
        if not skip_existing_check and not wants_new:
            existing = find_matching_window(target_name=cleaned)
            if existing:
                was_min, _ = bring_window_to_front(existing["hwnd"], maximize=True)
                status_label = "maximized_existing" if was_min or not existing.get("is_maximized") else "focused_existing"
                action_phrase = "Restored and maximized" if was_min else "Maximized and focused"
                return ToolResult(
                    name=self.name,
                    success=True,
                    summary=f"{action_phrase} existing {cleaned} window ({existing['title']}).",
                    data=[
                        {
                            "action": "open",
                            "app": cleaned,
                            "status": status_label,
                            "was_minimized": was_min,
                            "window_title": existing["title"],
                        }
                    ],
                )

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

        # 2. Start Menu shortcut match (exact -> normalized -> substring -> fuzzy)
        shortcuts = _get_start_menu_shortcuts()
        best_shortcut: Path | None = None
        for stem, sc_path in shortcuts:
            if "uninstall" in stem:
                continue
            if stem == lowered or (norm_target and _normalize_app_token(stem) == norm_target):
                best_shortcut = sc_path
                break
        if best_shortcut is None:
            for stem, sc_path in shortcuts:
                if "uninstall" in stem:
                    continue
                if lowered in stem or (len(norm_target) >= 4 and norm_target in _normalize_app_token(stem)):
                    best_shortcut = sc_path
                    break
        if best_shortcut is None and len(norm_target) >= 5:
            best_ratio = 0.0
            for stem, sc_path in shortcuts:
                if "uninstall" in stem:
                    continue
                ratio = difflib.SequenceMatcher(None, norm_target, _normalize_app_token(stem)).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_shortcut = sc_path if ratio >= 0.78 else best_shortcut
            if best_ratio < 0.78:
                best_shortcut = None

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
        exe_path = shutil.which(lowered) or shutil.which(norm_target)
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
        matched_uwp_name = (
            next((name for name in uwp if name == lowered or _normalize_app_token(name) == norm_target), None)
            or next((name for name in uwp if lowered in name or (len(norm_target) >= 4 and norm_target in _normalize_app_token(name))), None)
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
        earliest_match = None
        for pat in patterns:
            m = re.search(rf"\b{pat}\b[\s,:;]+(?:the\s+|an\s+|a\s+|app\s+)?(?P<target>.+)$", query, re.IGNORECASE)
            if m and (earliest_match is None or m.start() < earliest_match.start()):
                earliest_match = m
        if earliest_match:
            candidate = earliest_match.group("target").strip(" ,.!?\"'")
            candidate = re.sub(r",?\s*(?:which|that)\s+is\s+(?:already\s+)?(?:open|running|minimized)\b.*$", "", candidate, flags=re.IGNORECASE)
            candidate = re.sub(r"\s+(?:\d+\s+times|once|twice)\b.*$", "", candidate, flags=re.IGNORECASE)
            stripped_browser = re.sub(r"\b(?:please|now|for me|app|application|browser|window)\b", "", candidate, flags=re.IGNORECASE)
            stripped_browser = re.sub(r"\s+", " ", stripped_browser).strip(" ,.!?\"'")
            if stripped_browser:
                return stripped_browser
            if re.search(r"\b(?:web\s+)?browser\b", candidate, flags=re.IGNORECASE):
                return "chrome"
        return ""

    def _detect_action(self, lowered: str) -> str | None:
        cleaned = re.sub(r",?\s*(?:which|that)\s+is\s+(?:already\s+)?open\b", "", lowered)
        earliest_pos: int | None = None
        earliest_action: str | None = None
        for action_name, pattern_list in (("close", CLOSE_PATTERNS), ("open", OPEN_PATTERNS)):
            for token in pattern_list:
                m = re.search(rf"\b{re.escape(token)}\b", cleaned)
                if m and (earliest_pos is None or m.start() < earliest_pos):
                    earliest_pos = m.start()
                    earliest_action = action_name
        return earliest_action

    def _detect_app(self, lowered: str) -> str | None:
        # Match longest alias first so "youtube music" matches before "youtube"
        cleaned = re.sub(r",?\s*(?:which|that)\s+is\s+(?:already\s+)?(?:open|running|minimized)\b", "", (lowered or "").lower())
        cleaned = re.sub(r"\s+(?:\d+\s+times|once|twice)\b.*$", "", cleaned, flags=re.IGNORECASE)
        norm_q = _normalize_app_token(cleaned)
        candidates: list[tuple[int, str, str]] = []
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                candidates.append((len(alias), alias, app_key))
        for _length, alias, app_key in sorted(candidates, reverse=True):
            if re.search(rf"\b{re.escape(alias)}\b", cleaned):
                return app_key
            na = _normalize_app_token(alias)
            if len(na) >= 6 and na in norm_q:
                return app_key
        if re.search(r"\b(?:web\s+)?browser\b", cleaned):
            return "chrome"
        return None
