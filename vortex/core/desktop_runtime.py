from __future__ import annotations

from pathlib import Path

from .action_log import ActionLogger
from .permission_manager import PermissionManager


class DesktopRuntime:
    """Shared Phase 1 runtime surface for desktop automation."""

    def __init__(self, data_dir: Path) -> None:
        self.permissions = PermissionManager()
        self.action_log = ActionLogger(data_dir / "desktop_runtime")
