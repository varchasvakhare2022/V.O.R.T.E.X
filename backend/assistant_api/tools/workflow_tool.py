from __future__ import annotations

from pathlib import Path
import re
import time

from django.conf import settings

from vortex.core.memory import MemoryManager
from vortex.core.workflow_engine import WorkflowEngine

from .base import BaseTool, ToolResult
from .browser_automation import BrowserAutomationTool
from .desktop_app_control import DesktopAppControlTool
from .system_control import SystemControlTool
from .system_health import SystemHealthTool


class _WorkflowControllerAdapter:
    """Bridges WorkflowEngine step primitives directly onto live backend VORTEX tools."""

    def __init__(self, *, data_dir: Path) -> None:
        self.memory = MemoryManager(data_dir=data_dir, logger=None)
        self.app_tool = DesktopAppControlTool()
        self.system_tool = SystemControlTool()
        self.browser_tool = BrowserAutomationTool()
        self.health_tool = SystemHealthTool()
        self.spoken_messages: list[str] = []

    def _emit_system_message(self, text: str, speak: bool = False) -> None:
        if speak and text:
            self.spoken_messages.append(text)

    def _handle_open_app(self, app: str, _msg: str = "", uses_context: bool = False) -> None:
        self.app_tool.run(f"open {app}")

    def _handle_close_app(self, app: str, _msg: str = "", uses_context: bool = False) -> None:
        self.app_tool.run(f"close {app}")

    def _handle_system_action(self, command: str) -> str:
        res = self.system_tool.run(command)
        return res.summary or ""

    def _handle_open_url(self, url: str) -> str:
        res = self.browser_tool.run(f"open {url}")
        return res.summary or ""

    def _handle_health_check(self) -> str:
        res = self.health_tool.run("system health")
        return res.summary or ""

    def _refresh_memory_panel(self) -> None:
        pass


class WorkflowTool(BaseTool):
    name = "workflow_engine"

    def run(self, query: str) -> ToolResult:
        data_dir = Path(settings.REPO_ROOT) / "data"
        controller = _WorkflowControllerAdapter(data_dir=data_dir)
        engine = WorkflowEngine(controller=controller, data_dir=data_dir)
        workflows = engine.list_workflows()
        lowered = (query or "").lower().strip()

        if any(tok in lowered for tok in ("list workflow", "show workflow", "available workflow", "what workflow")):
            names = [f"{w.name} ({w.description})" if w.description else w.name for w in workflows]
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Found {len(workflows)} workflows: {', '.join(w.name for w in workflows)}.",
                data=[{"action": "list_workflows", "workflows": [{"name": w.name, "description": w.description} for w in workflows], "items": names}],
            )

        target_wf = None
        for wf in workflows:
            spaced = wf.name.replace("_", " ").lower()
            if wf.name.lower() in lowered or spaced in lowered:
                target_wf = wf
                break

        if target_wf is None:
            match = re.search(r"\b(?:start|run|activate|trigger)\s+(?:the\s+)?([a-z0-9_ ]+?)(?:\s+workflow)?$", lowered)
            if match:
                guess = match.group(1).strip().replace(" ", "_")
                for wf in workflows:
                    if guess in wf.name.lower():
                        target_wf = wf
                        break

        if target_wf is None:
            avail = ", ".join(w.name.replace("_", " ") for w in workflows) or "focus mode"
            return ToolResult(
                name=self.name,
                success=False,
                summary="Could not match a workflow name.",
                error=f"Available workflows: {avail}. Try 'start focus mode' or 'list workflows'.",
            )

        ok, logs = engine.run_workflow_sync(target_wf.name)
        if not ok:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Workflow '{target_wf.name}' failed to start.",
                error="Workflow not found.",
            )

        if controller.spoken_messages:
            try:
                from ..proactive import get_proactive_engine

                pe = get_proactive_engine()
                pe._emit_event(
                    "workflow_done",
                    f"Workflow: {target_wf.name}",
                    " · ".join(logs) if logs else f"Completed {target_wf.name}",
                    controller.spoken_messages[-1],
                    time.time(),
                )
            except Exception:
                pass
        if target_wf.name in {"focus_mode", "study_mode"}:
            try:
                from ..proactive import get_proactive_engine

                get_proactive_engine().start_focus_block(
                    minutes=25.0,
                    task=target_wf.name.replace("_", " ").title(),
                )
            except Exception:
                pass

        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Executed workflow '{target_wf.name}'. Steps: {'; '.join(logs) if logs else 'completed'}.",
            data=[
                {
                    "action": "run_workflow",
                    "workflow": target_wf.name,
                    "steps": logs,
                }
            ],
        )
