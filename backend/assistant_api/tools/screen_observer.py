from __future__ import annotations

import ctypes
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

from django.conf import settings

from .base import BaseTool, ToolResult


class ScreenObserverTool(BaseTool):
    name = "screen_observer"

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_SCREEN_OBSERVER_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Screen observer is disabled.",
                error="VORTEX_SCREEN_OBSERVER_ENABLED is false.",
            )

        lowered = query.lower()
        if any(token in lowered for token in ("screen", "display", "screenshot", "what is on screen", "active app")):
            return self._observe_screen()

        return ToolResult(
            name=self.name,
            success=False,
            summary="No screen observation action was detected.",
            error="Supported Phase 1 observation covers screen size and the active window title.",
        )

    def _observe_screen(self) -> ToolResult:
        user32 = ctypes.windll.user32
        width = user32.GetSystemMetrics(0)
        height = user32.GetSystemMetrics(1)
        handle = user32.GetForegroundWindow()
        title = ""
        if handle:
            length = user32.GetWindowTextLengthW(handle)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, buffer, length + 1)
            title = buffer.value.strip()

        screenshot_path = self._capture_screenshot()

        return ToolResult(
            name=self.name,
            success=True,
            summary="Observed the current screen state.",
            data=[
                {
                    "action": "observe_screen",
                    "screen_width": width,
                    "screen_height": height,
                    "active_window_title": title,
                    "screenshot_path": screenshot_path,
                }
            ],
            sources=[{"title": "latest_screen_capture", "url": screenshot_path}] if screenshot_path else [],
        )

    def _capture_screenshot(self) -> str:
        capture_dir = Path(settings.REPO_ROOT) / "data" / "screen_captures"
        capture_dir.mkdir(parents=True, exist_ok=True)
        filename = f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        target = capture_dir / filename
        image = ImageGrab.grab(all_screens=True)
        image.save(target)
        return str(target)
