from __future__ import annotations

import ctypes
from ctypes import wintypes
import re
import time

from django.conf import settings

from .base import BaseTool, ToolResult
from .desktop_app_control import APP_CATALOG, bring_window_to_front, find_matching_window
from .desktop_input_control import send_hotkey


SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
WM_CLOSE = 0x0010


def _list_visible_windows() -> list[tuple[int, str]]:
    user32 = ctypes.windll.user32
    items: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and title not in {"Program Manager", "Settings"}:
            items.append((hwnd, title))
        elif title == "Settings":
            items.append((hwnd, title))
        return True

    user32.EnumWindows(cb, 0)
    return items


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

        lowered = query.lower().strip()

        if any(token in lowered for token in ("list window", "list open window", "what windows are open", "show open windows")):
            windows = _list_visible_windows()
            titles = [title for _h, title in windows[:20]]
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Found {len(titles)} open windows.",
                data=[{"action": "list_windows", "windows": titles}],
            )

        if any(token in lowered for token in ("active window", "current window", "focused window", "window title")):
            title = self._get_active_window_title()
            return ToolResult(
                name=self.name,
                success=bool(title),
                summary="Read the active window title." if title else "Could not detect the active window title.",
                data=[{"action": "read_active_window", "title": title}],
                error=None if title else "No active window title was available.",
            )

        if "show desktop" in lowered or "minimize all" in lowered:
            send_hotkey("win", "d")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Toggled Windows desktop.",
                data=[{"action": "show_desktop"}],
            )

        if "snap left" in lowered:
            send_hotkey("win", "left")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Snapped active window to the left half.",
                data=[{"action": "snap_left"}],
            )

        if "snap right" in lowered:
            send_hotkey("win", "right")
            return ToolResult(
                name=self.name,
                success=True,
                summary="Snapped active window to the right half.",
                data=[{"action": "snap_right"}],
            )

        if any(token in lowered for token in ("minimize", "minimise")):
            return self._show_matching_window(lowered, "minimize", SW_MINIMIZE)

        if any(token in lowered for token in ("maximize", "maximise")):
            return self._show_matching_window(lowered, "maximize", SW_MAXIMIZE)

        if "restore" in lowered:
            return self._show_matching_window(lowered, "restore", SW_RESTORE)

        if any(token in lowered for token in ("focus ", "switch to ", "activate ", "bring up ")):
            target = self._extract_target(lowered)
            if not target:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary="No target window was specified.",
                    error="Tell me which open app or window to focus.",
                )
            return self._focus_target(target)

        return ToolResult(
            name=self.name,
            success=False,
            summary="No window management action was detected.",
            error="Supported window actions: list open windows, active window, focus/switch to <app>, minimize, maximize, snap left/right, show desktop.",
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

    def _extract_target(self, lowered: str) -> str:
        for prefix in ("focus ", "switch to ", "activate ", "bring up ", "minimize ", "minimise ", "maximize ", "maximise ", "restore "):
            if prefix in lowered:
                part = lowered.split(prefix, 1)[1].strip(" .!?\"'")
                part = re.sub(r"\b(?:window|app|please)\b", "", part).strip()
                return part
        return ""

    def _resolve_title_candidates(self, target: str) -> list[str]:
        for app_key, config in APP_CATALOG.items():
            for alias in config.get("aliases", []):
                if re.search(rf"\b{re.escape(alias)}\b", target):
                    return list(config.get("focus_titles", [])) + list(config.get("aliases", []))
        return [target]

    def _find_window(self, target: str) -> tuple[int, str] | None:
        candidates = self._resolve_title_candidates(target)
        windows = _list_visible_windows()
        for cand in candidates:
            c_low = cand.lower()
            for hwnd, title in windows:
                if c_low in title.lower():
                    return hwnd, title
        # Process-aware / normalized fallback when window title differs from app name
        win = find_matching_window(aliases=candidates, target_name=target)
        if win:
            return win["hwnd"], win["title"]
        return None

    def _show_matching_window(self, lowered: str, action_name: str, sw_cmd: int) -> ToolResult:
        user32 = ctypes.windll.user32
        target = self._extract_target(lowered)
        if target and target not in {"window", "this", "current", "active"}:
            match = self._find_window(target)
            if not match:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Could not find open window matching '{target}'.",
                    error=f"No open window matching '{target}' found.",
                )
            hwnd, title = match
        else:
            hwnd = user32.GetForegroundWindow()
            title = self._get_active_window_title() or "active window"

        if not hwnd:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No active window found.",
                error="GetForegroundWindow returned null.",
            )
        if sw_cmd == SW_MAXIMIZE:
            bring_window_to_front(hwnd, maximize=True)
        else:
            user32.ShowWindow(hwnd, sw_cmd)
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"{action_name.capitalize()}d {title}.",
            data=[{"action": action_name, "app": title}],
        )

    def _focus_target(self, target: str) -> ToolResult:
        user32 = ctypes.windll.user32
        match = self._find_window(target)
        if not match:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Could not focus {target}.",
                error=f"{target} was not found as an open window.",
                data=[{"action": "focus_app", "app": target}],
            )
        hwnd, title = match
        bring_window_to_front(hwnd, maximize=bool(user32.IsIconic(hwnd)))
        after = self._get_active_window_title() or title
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Focused {title}.",
            data=[{"action": "focus_app", "app": title, "title_after_focus": after}],
        )
