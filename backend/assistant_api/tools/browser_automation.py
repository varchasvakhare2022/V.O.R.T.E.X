from __future__ import annotations

import re
import subprocess
from urllib.parse import quote_plus

from django.conf import settings

from .base import BaseTool, ToolResult
from .desktop_input_control import send_hotkey


URL_PATTERN = re.compile(r"(https?://[^\s]+)", re.IGNORECASE)

QUICK_SITE_MAP: dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "youtube music": "https://music.youtube.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com",
    "google drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "google meet": "https://meet.google.com",
    "whatsapp web": "https://web.whatsapp.com",
    "reddit": "https://www.reddit.com",
    "netflix": "https://www.netflix.com",
    "linkedin": "https://www.linkedin.com",
    "amazon": "https://www.amazon.in",
    "wikipedia": "https://www.wikipedia.org",
}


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

        lowered = query.lower().strip()

        # Browser tab / navigation shortcuts
        if any(tok in lowered for tok in ("new tab", "open a tab", "open tab")):
            send_hotkey("ctrl", "t")
            return ToolResult(name=self.name, success=True, summary="Opened a new browser tab.", data=[{"action": "new_tab"}])
        if any(tok in lowered for tok in ("close tab", "close this tab", "close current tab")):
            send_hotkey("ctrl", "w")
            return ToolResult(name=self.name, success=True, summary="Closed current tab.", data=[{"action": "close_tab"}])
        if any(tok in lowered for tok in ("reopen tab", "reopen closed tab")):
            send_hotkey("ctrl", "shift", "t")
            return ToolResult(name=self.name, success=True, summary="Reopened closed tab.", data=[{"action": "reopen_tab"}])
        if any(tok in lowered for tok in ("refresh", "reload")):
            send_hotkey("ctrl", "r")
            return ToolResult(name=self.name, success=True, summary="Refreshed current page.", data=[{"action": "refresh"}])

        # Search on YouTube or Google directly in browser
        yt_search = re.search(r"(?:search\s+(?:for\s+)?(?P<q1>.+?)\s+on\s+youtube|youtube\s+(?:and\s+)?search\s+(?:for\s+)?(?P<q2>.+))$", lowered)
        if yt_search:
            term = (yt_search.group("q1") or yt_search.group("q2") or "").strip()
            if term:
                return self._open_url(f"https://www.youtube.com/results?search_query={quote_plus(term)}", lowered)

        gg_search = re.search(r"(?:search\s+(?:for\s+)?(?P<q1>.+?)\s+on\s+google|google\s+(?P<q2>.+))$", lowered)
        if gg_search:
            term = (gg_search.group("q1") or gg_search.group("q2") or "").strip()
            if term and not term.startswith(("chrome", "meet", "drive", "docs", "maps")):
                return self._open_url(f"https://www.google.com/search?q={quote_plus(term)}", lowered)

        url = self._extract_url(query)
        if url:
            return self._open_url(url, lowered)

        if any(token in lowered for token in ("click", "fill", "submit", "browser automation")):
            return ToolResult(
                name=self.name,
                success=False,
                summary="Use desktop click or type commands inside the active browser window.",
                error="Specify 'click <button name>' or 'type <text>' to interact with the visible browser window.",
            )

        return ToolResult(
            name=self.name,
            success=False,
            summary="No browser automation action was detected.",
            error="Supported actions: open URL/site, search on Google/YouTube, open/close/reopen/refresh tab.",
        )

    def _extract_url(self, query: str) -> str | None:
        match = URL_PATTERN.search(query)
        if match:
            return match.group(1)

        domain_match = re.search(r"\b([a-z0-9-]+\.(?:com|org|net|io|ai|app|in|edu|gov|dev))\b", query, re.IGNORECASE)
        if domain_match:
            return f"https://{domain_match.group(1)}"

        lowered = query.lower()
        for site_name in sorted(QUICK_SITE_MAP.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(site_name)}\b", lowered) and any(
                v in lowered for v in ("open ", "go to ", "visit ", "launch ", "navigate ")
            ):
                return QUICK_SITE_MAP[site_name]
        return None

    def _open_url(self, url: str, lowered: str) -> ToolResult:
        browser_hint = None
        if "chrome" in lowered:
            browser_hint = "chrome"
        elif "edge" in lowered:
            browser_hint = "msedge"
        elif "brave" in lowered:
            browser_hint = "brave"
        elif "firefox" in lowered:
            browser_hint = "firefox"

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
