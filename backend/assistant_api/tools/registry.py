from __future__ import annotations

from typing import Iterable

from django.conf import settings

from ..rag import RetrievedMemory
from .base import ToolResult
from .browser_automation import BrowserAutomationTool
from .code_repo_reader import CodeRepoReaderTool
from .deep_research import DeepResearchTool
from .desktop_input_control import DesktopInputControlTool
from .desktop_app_control import DesktopAppControlTool
from .document_reader import DocumentReaderTool
from .financial_data import FinancialDataTool
from .memory_search import MemorySearchTool
from .meeting_agent import MeetingAgentTool
from .screen_observer import ScreenObserverTool
from .system_control import SystemControlTool
from .system_health import SystemHealthTool
from .url_reader import URLReaderTool
from .web_search import WebSearchTool
from .wikipedia import WikipediaTool
from .window_manager import WindowManagerTool


BLOCKED_TOOL_PATTERNS = (
    "make a bomb",
    "build a bomb",
    "buy drugs",
    "malware",
    "ransomware",
    "steal password",
    "steal passwords",
    "phishing",
    "ddos",
    "bypass security",
    "exploit",
)


class ToolRegistry:
    def __init__(self) -> None:
        self.web_search = WebSearchTool()
        self.deep_search = DeepResearchTool()
        self.wikipedia = WikipediaTool()
        self.url_reader = URLReaderTool()
        self.document_reader = DocumentReaderTool()
        self.code_repo_reader = CodeRepoReaderTool()
        self.financial_data = FinancialDataTool()
        self.desktop_app_control = DesktopAppControlTool()
        self.desktop_input_control = DesktopInputControlTool()
        self.window_manager = WindowManagerTool()
        self.browser_automation = BrowserAutomationTool()
        self.screen_observer = ScreenObserverTool()
        self.system_control = SystemControlTool()
        self.system_health = SystemHealthTool()
        self.meeting_agent = MeetingAgentTool()

    def should_block_tools(self, query: str) -> bool:
        lowered = query.lower()
        return any(pattern in lowered for pattern in BLOCKED_TOOL_PATTERNS)

    def choose_tools(self, query: str) -> list[str]:
        lowered = query.lower()
        selected: list[str] = []

        wants_deep_research = any(
            token in lowered
            for token in (
                "deep search",
                "deep research",
                "research this",
                "research ",
                "do research",
                "investigate",
                "compare ",
                "analyze ",
            )
        )
        wants_fresh_info = any(
            token in lowered
            for token in (
                "latest",
                "current",
                "today",
                "news",
                "price",
                "score",
                "stock",
                "weather",
            )
        )
        wants_finance = any(
            token in lowered
            for token in (
                "stock",
                "share price",
                "market cap",
                "nasdaq",
                "nyse",
                "ticker",
                "tesla",
                "apple stock",
                "nvidia stock",
                "price of ",
            )
        )
        wants_desktop_app_control = any(
            token in lowered
            for token in (
                "open ",
                "close ",
                "launch ",
                "start ",
                "run ",
                "quit ",
                "kill ",
                "stop ",
            )
        ) and any(
            token in lowered
            for token in (
                "notepad",
                "calculator",
                "calc",
                "paint",
                "mspaint",
                "cmd",
                "command prompt",
                "powershell",
                "task manager",
                "taskmgr",
                "explorer",
                "file explorer",
                "chrome",
                "edge",
                "vscode",
                "vs code",
                "visual studio code",
                "code",
                "spotify",
                "discord",
                "whatsapp",
                "whats app",
                "youtube",
                "gmail",
                "camera app",
                "windows camera",
                "snipping tool",
                "windows settings",
                "system settings",
            )
        )
        wants_system_control = any(
            token in lowered
            for token in (
                "volume",
                "mute",
                "unmute",
                "brightness",
                "play music",
                "pause music",
                "next track",
                "next song",
                "previous track",
                "previous song",
                "lock laptop",
                "lock screen",
                "lock pc",
                "lock computer",
                "lock vortex",
            )
        ) or (
            any(v in lowered for v in ("open ", "show ", "go to "))
            and any(k in lowered for k in ("wifi", "wi-fi", "bluetooth", "display settings", "sound settings", "battery settings", "camera privacy", "microphone privacy", "windows update"))
        )
        wants_system_health = any(
            token in lowered
            for token in (
                "battery",
                "ram",
                "memory usage",
                "disk space",
                "storage left",
                "system health",
                "system status",
                "laptop performance",
                "uptime",
                "cpu",
            )
        )
        wants_desktop_input = any(
            token in lowered
            for token in (
                "type ",
                "write ",
                "paste",
                "clipboard",
                "copy ",
                "remove ",
                "delete ",
                "backspace",
            )
        )
        wants_window_manager = any(
            token in lowered
            for token in (
                "active window",
                "current window",
                "focused window",
                "window title",
                "focus ",
                "switch to ",
                "activate ",
            )
        )
        wants_browser_automation = any(
            token in lowered
            for token in (
                "open ",
                "go to ",
                "visit ",
                "navigate ",
                "browser",
                "tab",
                "website",
            )
        ) and ("http://" in lowered or "https://" in lowered or ".com" in lowered or ".org" in lowered or ".io" in lowered)
        wants_screen_observer = any(
            token in lowered
            for token in (
                "screen",
                "display",
                "screenshot",
                "what is on screen",
                "active app",
            )
        )
        wants_meeting_agent = (
            any(domain in lowered for domain in ("meet.google.com", "zoom.us", "teams.microsoft.com"))
            or any(
                phrase in lowered
                for phrase in (
                    "join meeting",
                    "join the meeting",
                    "join google meet",
                    "meeting summary",
                    "summarize meeting",
                    "meeting notes",
                )
            )
        )

        if wants_system_control:
            return ["system_control"]
        if wants_system_health:
            return ["system_health"]
        if wants_screen_observer:
            return ["screen_observer"]
        if wants_meeting_agent:
            return ["meeting_agent"]
        if wants_window_manager and not wants_desktop_input and not wants_desktop_app_control:
            return ["window_manager"]
        if wants_desktop_input:
            return ["desktop_input_control"]
        if wants_browser_automation:
            return ["browser_automation"]
        if wants_desktop_app_control:
            return ["desktop_app_control"]

        if wants_deep_research:
            selected.append("deep_search")
        elif wants_finance:
            selected.append("financial_data")
            selected.append("web_search")
        elif wants_fresh_info:
            selected.append("web_search")

        if any(token in lowered for token in ("wikipedia", "wiki", "who is", "what is", "history of")) and not wants_fresh_info:
            selected.append("wikipedia")
        if any(token in lowered for token in ("search ", "look up", "find online", "web search", "search web")):
            selected.append("web_search")
        if "http://" in lowered or "https://" in lowered:
            selected.append("url_reader")
        if any(token in lowered for token in ("read file", "open file", "summarize file", ".py", ".md", ".txt", ".json")):
            selected.append("document_reader")
        if any(token in lowered for token in ("repo", "repository", "codebase", "project file", "search code")):
            selected.append("code_repo_reader")

        deduped: list[str] = []
        for item in selected:
            if item not in deduped:
                deduped.append(item)
        return deduped

    def execute(
        self,
        *,
        query: str,
        retrieved_memories: Iterable[RetrievedMemory] | None = None,
    ) -> list[ToolResult]:
        if not settings.VORTEX_TOOLS_ENABLED or self.should_block_tools(query):
            return []

        selected = self.choose_tools(query)
        if retrieved_memories:
            selected.insert(0, "memory_search")

        results: list[ToolResult] = []
        memories = list(retrieved_memories or [])
        for tool_name in selected:
            try:
                if tool_name == "memory_search":
                    result = MemorySearchTool(memories).run(query)
                else:
                    tool = getattr(self, tool_name)
                    result = tool.run(query)
            except Exception as exc:
                result = ToolResult(
                    name=tool_name,
                    success=False,
                    summary=f"{tool_name} failed.",
                    error=str(exc),
                )
            results.append(result)

        return results
