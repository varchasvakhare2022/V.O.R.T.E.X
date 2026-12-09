from __future__ import annotations

import re
import subprocess

from django.conf import settings

from .base import BaseTool, ToolResult


URL_PATTERN = re.compile(r"(https?://[^\s]+)", re.IGNORECASE)


class BrowserAutomationTool(BaseTool):
    name = "browser_automation"

    def run(self, query: str) -> ToolResult:
        if not getattr(settings, "VORTEX_BROWSER_AUTOMATION_ENABLED", True):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Browser automation is disabled.",
                error="VORTEX_BROWSER_AUTOMATION_ENABLED is false.",
            )

        lowered = query.lower()
        url = self._extract_url(query)
        if url and any(token in lowered for token in ("open", "launch", "navigate", "go to", "visit")):
            return self._open_url(url, lowered)

        if any(token in lowered for token in ("click", "fill", "submit", "browser automation", "tab")):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Advanced browser automation is scaffolded but not fully implemented yet.",
                error="Phase 1 currently supports safe URL launch; DOM-level browser actions are the next step.",
            )

        return ToolResult(
            name=self.name,
            success=False,
            summary="No browser automation action was detected.",
            error="Supported Phase 1 action is opening a URL in a browser.",
        )

    def _extract_url(self, query: str) -> str | None:
        match = URL_PATTERN.search(query)
        if match:
            return match.group(1)

        domain_match = re.search(r"\b([a-z0-9-]+\.(?:com|org|net|io|ai|app))\b", query, re.IGNORECASE)
        if domain_match:
            return f"https://{domain_match.group(1)}"
        return None

    def _open_url(self, url: str, lowered: str) -> ToolResult:
        browser_hint = None
        if "chrome" in lowered:
            browser_hint = "chrome"
        elif "edge" in lowered:
            browser_hint = "msedge"

        command = ["cmd.exe", "/c", "start", ""]
        if browser_hint:
            command.append(browser_hint)
        command.append(url)

        try:
            subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
            return ToolResult(
                name=self.name,
                success=True,
                summary=f"Opened {url} in a browser.",
                data=[{"action": "open_url", "url": url, "browser_hint": browser_hint or "default"}],
                sources=[{"title": url, "url": url}],
            )
        except Exception as exc:
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Failed to open {url}.",
                error=str(exc),
            )
