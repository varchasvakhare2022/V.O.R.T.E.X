from __future__ import annotations

import re
import time
from typing import Iterable

from django.conf import settings

from vortex.core.task_planner import TaskPlanner

from ..executor import AssistantExecutor, ToolExecutionRequest
from ..rag import RetrievedMemory
from .base import ToolResult
from .browser_automation import BrowserAutomationTool, QUICK_SITE_MAP
from .code_repo_reader import CodeRepoReaderTool
from .deep_research import DeepResearchTool
from .desktop_app_control import APP_CATALOG, DesktopAppControlTool
from .desktop_input_control import DesktopInputControlTool
from .document_reader import DocumentReaderTool
from .financial_data import FinancialDataTool
from .meeting_agent import MeetingAgentTool
from .memory_search import MemorySearchTool
from .screen_observer import ScreenObserverTool
from .system_control import SystemControlTool
from .system_health import SystemHealthTool
from .url_reader import URLReaderTool
from .visual_sketch import VisualSketchTool
from .web_search import WebSearchTool
from .wikipedia import WikipediaTool
from .window_manager import WindowManagerTool
from .workflow_tool import WorkflowTool
from .workspace_agent_tool import WorkspaceAgentTool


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

ACTION_TOOLS = {
    "system_control",
    "system_health",
    "desktop_app_control",
    "desktop_input_control",
    "window_manager",
    "browser_automation",
    "screen_observer",
    "meeting_agent",
    "workflow_engine",
    "visual_sketch",
    "workspace_agent",
}

LEADING_SPOKEN_FILLER_RE = re.compile(
    r"^(?:\s*(?:hey|hi|hello|vortex|listen(?:\s+up)?|excuse\s+me|sorry|please|pls|plz|kindly|ok(?:ay)?|alright|yo|bro|buddy|mate|dude|friend|sir|yaar|bhai|sun(?:o|iye)?|acha|accha|well|so|now|just|quickly|can\s+you|could\s+you|would\s+you|will\s+you|help\s+me|go\s+ahead(?:\s+and)?)\b[\s,]*)+",
    re.IGNORECASE,
)


class ToolRegistry:
    def __init__(self) -> None:
        self.executor = AssistantExecutor()
        self.planner = TaskPlanner()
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
        self.workflow_engine = WorkflowTool()
        self.visual_sketch = VisualSketchTool()
        self.workspace_agent = WorkspaceAgentTool()

    def should_block_tools(self, query: str) -> bool:
        lowered = query.lower()
        return any(pattern in lowered for pattern in BLOCKED_TOOL_PATTERNS)

    @staticmethod
    def _is_conversational_feedback_or_question(lowered: str) -> bool:
        """Detect past-tense complaints, meta-questions, or casual chat that shouldn't fire desktop actions."""
        if re.match(
            r"^\s*(?:i\s+(?:told|asked|said|meant|wanted)|you\s+(?:open(?:ed)?|close(?:d)?|keep|didn'?t|don'?t|just|never)|why\s+(?:did|do|are|is|would|was|can'?t)|did\s+you|do\s+you|does\s+(?:it|this|vortex)|are\s+you|can\s+we\s+talk|when\s+(?:do|does|did)|how\s+(?:do|can|did)\s+(?:i|you)|tell\s+me\s+(?:a\s+joke|about\s+yourself))\b",
            lowered,
        ):
            return True
        if lowered.endswith("?"):
            core_q = LEADING_SPOKEN_FILLER_RE.sub("", lowered).strip()
            if not re.match(
                r"^(?:open|close|launch|start|focus|minimize|maximize|check|list|take|what(?:'s|\s+is)\s+on\s+(?:my\s+)?screen|what\s+windows)\b",
                core_q,
            ) and not re.match(
                r"^\s*(?:can|could|would|will)\s+you\s+(?:please\s+|just\s+|quickly\s+)?(?:open|close|launch|focus|minimize|maximize|check|list|take|what)\b|^\s*(?:what(?:'s|\s+is)\s+on\s+(?:my\s+)?screen|what\s+windows)\b",
                lowered,
            ):
                return True
        return False

    def choose_tools(self, query: str) -> list[str]:
        lowered = query.lower().strip()
        selected: list[str] = []
        is_feedback_or_meta = self._is_conversational_feedback_or_question(lowered)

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

        app_aliases = [alias for cfg in APP_CATALOG.values() for alias in cfg.get("aliases", [])]
        cleaned_for_verbs = re.sub(
            r"(?:,?\s*(?:which|that)\s+is\s+(?:already\s+)?open\b|\bopen\s+source\b|\bclose\s+enough\b|\brun\s+out\b)",
            "",
            lowered,
        )
        core_for_verbs = LEADING_SPOKEN_FILLER_RE.sub("", cleaned_for_verbs).strip()
        has_imperative_open_close = bool(
            re.match(
                r"^(?:open|close|launch|start|run|quit|kill|exit|stop)\b",
                core_for_verbs,
            )
            or re.search(
                r"(?:^|[;,]|\band\s+(?:then\s+)?|\bthen\s+)(?:open|close|launch|start|quit|kill|exit)\b",
                core_for_verbs,
            )
        )
        matches_catalog_app = any(re.search(rf"\b{re.escape(alias)}\b", cleaned_for_verbs) for alias in app_aliases)

        wants_whatsapp_chat = "whatsapp" in lowered and (
            any(tok in lowered for tok in ("chat", "send", "message", "reply", "text "))
            or bool(re.search(r"\bopen\s+.+\s+on\s+whatsapp\b", lowered))
        )
        wants_adaptive_ui = any(
            tok in lowered
            for tok in ("send message", "send a message", "send this message", "where do i click", "how do i send", "learn how to")
        ) or bool(
            re.search(
                r"\b(?:send|reply|dm|text|message)\s+(?:to\s+)?(?:him|her|them|this(?:\s+(?:chat|person|contact))?|that(?:\s+(?:chat|person|contact))?)\b|\b(?:send|reply)\s+(?:a\s+|an\s+|the\s+|some\s+)?(?:[a-z]+\s+)?(?:emoji|sticker|gif|hi|hy|hello|hey|message|msg|text|reply|chat)\b|\bsend\s+(?!me\b).+\s+(?:on|in)\s+(?:whatsapp|telegram|discord|slack|teams|chrome|edge|browser)\b",
                lowered,
            )
        ) and not re.match(r"^\s*send\s+me\s+(?:a\s+|the\s+)?(?:summary|details|info|link|explanation)\b", lowered)
        in_app_ui_target = bool(
            not is_feedback_or_meta
            and not matches_catalog_app
            and "file" not in lowered
            and "folder" not in lowered
            and "repo" not in lowered
            and not re.search(r"\b[a-z]\s*drive\b", lowered)
            and re.search(
                r"\b(?:open|select|choose|tap|hit|check)\s+(?:the\s+|this\s+|that\s+|a\s+|an\s+|my\s+)?(?:(?:first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|top|latest|last|unread)\b|\b(?:chat|chats|message|messages|thread|threads|conversation|conversations|dm|dms|channel|email|mail|notification|notifications|item|items|row|rows|result|results|link|links|card|cards|menu|option|button|dropdown|icon|checkbox|field|box|profile|reply)\b)",
                lowered,
            )
        )
        wants_desktop_input = bool(
            wants_whatsapp_chat
            or wants_adaptive_ui
            or in_app_ui_target
            or re.search(
                r"\b(?:type|write|paste|clipboard|backspace|click|double[\s-]?click|right[\s-]?click|middle[\s-]?click|left[\s-]?click|move\s+(?:the\s+)?mouse|scroll\s+(?:down|up|left|right)|press\s+|hit\s+|tap\s+|hotkey|shortcut|select all|undo|redo|save file|save this|find on page|zoom in|zoom out|reopen tab|next tab|previous tab|go back|go forward|alt[\s+]tab|alt[\s+]f4|delete line|delete word|clear all|delete from|last character)\b",
                lowered,
            )
            or re.match(r"^\s*copy\b", lowered)
            or ("tab" in lowered and any(v in lowered for v in ("new tab", "close tab", "open a tab", "open tab")))
        )

        wants_window_manager = any(
            token in lowered
            for token in (
                "active window",
                "current window",
                "focused window",
                "window title",
                "list window",
                "list open window",
                "what windows are open",
                "show open windows",
                "focus ",
                "switch to ",
                "switch back to ",
                "activate ",
                "bring up ",
                "pull up ",
                "minimize",
                "minimise",
                "maximize",
                "maximise",
                "restore ",
                "snap left",
                "snap right",
                "show desktop",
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

        wants_screen_observer = any(
            token in lowered
            for token in (
                "screen",
                "display",
                "screenshot",
                "what is on screen",
                "what is on my screen",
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

        has_url_or_site = (
            "http://" in lowered
            or "https://" in lowered
            or bool(re.search(r"\b[a-z0-9-]+\.(?:com|org|net|io|ai|app|in|dev)\b", lowered))
            or any(re.search(rf"\b{re.escape(site)}\b", lowered) for site in QUICK_SITE_MAP)
            or bool(re.search(r"\bon\s+(?:youtube|google)\b", lowered))
        )
        wants_browser_automation = (
            (has_url_or_site and any(v in lowered for v in ("open ", "go to ", "visit ", "navigate ", "launch ", "search ")))
            or any(tok in lowered for tok in ("refresh page", "reload page", "new tab", "close tab", "reopen tab"))
        )

        wants_visual_sketch = any(
            token in lowered
            for token in (
                "draw ",
                "sketch ",
                "diagram",
                "flowchart",
                "flow chart",
                "bar chart",
                "timeline",
                "3d model",
                "molecule",
                "quiz me",
                "visualize",
                "visualise",
                "point at",
                "ring ",
                "highlight ",
                "spotlight ",
                "where is the",
                "draw on screen",
            )
        )

        wants_workspace_agent = any(
            token in lowered
            for token in (
                "stop focus",
                "end focus",
                "cancel focus",
                "focus status",
                "deep focus",
                "focus session",
                "morning brief",
                "daily brief",
                "what's on today",
                "snooze",
                "save skill",
                "create skill",
                "learn skill",
                "list skill",
                "show skill",
                "remember how to",
                "background agent",
                "send an agent",
                "launch agent",
                "spawn agent",
                "list jobs",
                "list routines",
                "scheduled jobs",
                "schedule job",
                "schedule routine",
            )
        ) or ("focus mode" in lowered and any(k in lowered for k in ("min", "minute", "hour", "hr", " on ")))

        wants_workflow = (
            not wants_workspace_agent
            and any(
                token in lowered
                for token in (
                    "focus mode",
                    "study mode",
                    "break mode",
                    "list workflow",
                    "show workflow",
                    "workflows",
                    "workflow",
                )
            )
        )

        # Do not steal conversational complaints/questions ("I told you to close it, you open it again") or "list open windows"
        wants_desktop_app_control = (
            not is_feedback_or_meta
            and not wants_whatsapp_chat
            and has_imperative_open_close
            and (
                matches_catalog_app
                or (
                    not wants_window_manager
                    and not wants_desktop_input
                    and not wants_browser_automation
                    and not wants_system_control
                    and not wants_meeting_agent
                    and "file" not in lowered
                    and "repo" not in lowered
                )
            )
        )

        if not is_feedback_or_meta:
            if wants_whatsapp_chat:
                return ["desktop_input_control"]
            if wants_visual_sketch:
                return ["visual_sketch"]
            if wants_workspace_agent:
                return ["workspace_agent"]
            if wants_workflow:
                return ["workflow_engine"]
            if wants_system_control:
                return ["system_control"]
            if wants_system_health:
                return ["system_health"]
            if wants_screen_observer:
                return ["screen_observer"]
            if wants_meeting_agent:
                return ["meeting_agent"]
            if wants_window_manager and not wants_desktop_input and not (has_imperative_open_close and matches_catalog_app):
                return ["window_manager"]
            if wants_browser_automation and not wants_desktop_input:
                return ["browser_automation"]
            if wants_desktop_input and not wants_desktop_app_control:
                return ["desktop_input_control"]
            if wants_desktop_app_control:
                return ["desktop_app_control"]
            if wants_desktop_input:
                return ["desktop_input_control"]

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
        if any(
            token in lowered
            for token in (
                "read file",
                "open file",
                "summarize file",
                "read document",
                "summarize document",
                "read pdf",
                "summarize pdf",
                "downloads",
                "documents",
                "desktop/",
                "desktop\\",
                ".py",
                ".md",
                ".txt",
                ".json",
                ".pdf",
                ".docx",
            )
        ):
            selected.append("document_reader")
        if any(token in lowered for token in ("repo", "repository", "codebase", "project file", "search code")):
            selected.append("code_repo_reader")

        deduped: list[str] = []
        for item in selected:
            if item not in deduped:
                deduped.append(item)
        return deduped

    def _split_compound_actions(self, query: str) -> list[str]:
        # Keep single queries intact unless they clearly chain 2+ distinct automation actions
        lowered = query.lower().strip()
        if "whatsapp" in lowered:
            return []
        if re.search(r"\s+(?:and|then)\s+(?:press|hit)\s+enter\s*$", lowered):
            return []
        if re.search(r"(?:search\s+.+\s+on\s+(?:youtube|google)|youtube\s+and\s+search)", lowered):
            return []

        parts = re.split(r"\s*(?:;|->|\band then\b|\bthen\b)\s*", query.strip(), flags=re.IGNORECASE)
        if len(parts) < 2:
            # Split "open X and type Y" / "focus X and scroll down", while avoiding splitting inside "type X and Y"
            and_parts = re.split(r"\s+\band\b\s+", query.strip(), flags=re.IGNORECASE)
            if len(and_parts) >= 2 and not re.match(r"^\s*(?:type|write|copy)\b", and_parts[0], re.IGNORECASE):
                parts = and_parts

        cleaned = [p.strip() for p in parts if p and p.strip()]
        if len(cleaned) < 2 or len(cleaned) > 5:
            return []

        per_part_tools = [self.choose_tools(p) for p in cleaned]
        if all(tools and tools[0] in ACTION_TOOLS for tools in per_part_tools):
            return cleaned
        return []

    def _run_tool_guarded(self, tool_name: str, query: str, *, confirmed: bool = False, llm_generate_fn=None) -> ToolResult:
        tool = getattr(self, tool_name)
        runner = (
            (lambda q: tool.run(q, llm_generate_fn=llm_generate_fn))
            if tool_name in {"visual_sketch", "desktop_input_control"}
            else tool.run
        )
        outcome = self.executor.execute(
            ToolExecutionRequest(tool_name=tool_name, query=query),
            runner,
            confirmed=confirmed,
        )
        if (
            tool_name == "desktop_app_control"
            and not outcome.result.success
            and re.search(r"\b(?:open|launch|start)\b", query.lower())
            and "no matching app" in f"{outcome.result.summary} {outcome.result.error or ''}".lower()
        ):
            try:
                from ..adaptive_screen_agent import get_active_window_context

                win = get_active_window_context(prefer_non_vortex=True)
                if int(win.get("hwnd") or 0) > 0:
                    fb_outcome = self.executor.execute(
                        ToolExecutionRequest(tool_name="desktop_input_control", query=query),
                        lambda q: self.desktop_input_control._run_adaptive_fallback(q, llm_generate_fn=llm_generate_fn),
                        confirmed=confirmed,
                    )
                    if fb_outcome.result.success or any(
                        isinstance(d, dict) and d.get("needs_learning") for d in (fb_outcome.result.data or [])
                    ):
                        return fb_outcome.result
            except Exception:
                pass
        return outcome.result

    def execute_confirmed(self, *, tool_name: str, query: str) -> ToolResult:
        """Execute a previously confirmation-gated tool directly after explicit user confirmation."""
        if not hasattr(self, tool_name):
            return ToolResult(name=tool_name, success=False, summary="Unknown tool.", error=f"{tool_name} not found")
        tool = getattr(self, tool_name)
        return self.executor.execute(
            ToolExecutionRequest(tool_name=tool_name, query=query),
            lambda q: self._invoke_unconfirmed_inner(tool, q),
            confirmed=True,
        ).result

    @staticmethod
    def _invoke_unconfirmed_inner(tool, query: str) -> ToolResult:
        # Allow tool internal policy checks to proceed once explicit user approval is recorded
        if hasattr(tool, "policy"):
            orig_eval = tool.policy.evaluate
            tool.policy.evaluate = lambda *, query, tool_name, confirmed=False: orig_eval(
                query=query, tool_name=tool_name, confirmed=True
            )
            try:
                return tool.run(query)
            finally:
                tool.policy.evaluate = orig_eval
        return tool.run(query)

    _ACTIVITY_META = {
        "web_search": ("Searching the web", "search", "web"),
        "web_research": ("Searching the web", "search", "web"),
        "screen_vision": ("Inspecting screen", "search", "screen"),
        "screen_ocr": ("Reading screen text", "search", "screen"),
        "desktop_app_control": ("Driving desktop action", "reticle", "app"),
        "desktop_input_control": ("Controlling mouse & keyboard", "reticle", "app"),
        "window_manager": ("Managing windows", "reticle", "app"),
        "browser_automation": ("Automating browser", "reticle", "app"),
        "workflow_engine": ("Running workflow", "reticle", "app"),
        "system_health": ("Checking system vitals", "reticle", "system"),
        "device_control": ("Adjusting device control", "reticle", "system"),
        "memory_search": ("Searching memory bank", "search", "memory"),
        "document_reader": ("Reading document", "search", "file"),
        "proactive_reminder": ("Scheduling reminder", "sphere", "memory"),
        "visual_sketch": ("Drawing visual card", "sphere", "visual"),
        "workspace_agent": ("Running companion routine", "reticle", "agent"),
    }

    @classmethod
    def _activity_meta(cls, tool_name: str) -> tuple[str, str, str]:
        return cls._ACTIVITY_META.get(
            tool_name,
            (f"Running {tool_name.replace('_', ' ')}", "reticle", "tool"),
        )

    @staticmethod
    def _extract_sources(result: ToolResult) -> list[dict[str, str]]:
        sources: list[dict[str, str]] = []
        for item in result.data or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or item.get("link") or "").strip()
            title = str(item.get("title") or item.get("name") or url).strip()
            if url:
                sources.append({"title": title[:80], "url": url})
            if len(sources) >= 4:
                break
        return sources

    def execute_iter(
        self,
        *,
        query: str,
        retrieved_memories: Iterable[RetrievedMemory] | None = None,
        llm_generate_fn=None,
    ):
        """Yield live step/tool progress events followed by final {'type': 'results', 'results': [...]}."""
        if not settings.VORTEX_TOOLS_ENABLED or self.should_block_tools(query):
            yield {"type": "results", "results": []}
            return

        plan_items: list[tuple[str, str]] = []
        compound_clauses = self._split_compound_actions(query)
        if compound_clauses:
            for clause in compound_clauses:
                chosen = self.choose_tools(clause)
                if chosen:
                    plan_items.append((chosen[0], clause))
        else:
            selected = self.choose_tools(query)
            if not selected and llm_generate_fn is not None:
                planned = self.planner.plan(
                    query,
                    choose_tools_fn=self.choose_tools,
                    policy_eval_fn=lambda q, t: self.executor.policy.evaluate(query=q, tool_name=t).requires_confirmation,
                    llm_generate_fn=llm_generate_fn,
                )
                if planned.steps:
                    plan_items = [(step.tool_name, step.instruction) for step in planned.steps]
            if not plan_items:
                if retrieved_memories:
                    selected.insert(0, "memory_search")
                plan_items = [(tool_name, query) for tool_name in selected]

        if not plan_items:
            yield {"type": "results", "results": []}
            return

        total = len(plan_items)
        yield {
            "type": "activity",
            "phase": "plan",
            "total": total,
            "steps": [
                {
                    "index": idx,
                    "tool": tool_name,
                    "label": self._activity_meta(tool_name)[0],
                    "detail": step_query[:120],
                    "form": self._activity_meta(tool_name)[1],
                    "kind": self._activity_meta(tool_name)[2],
                }
                for idx, (tool_name, step_query) in enumerate(plan_items)
            ],
        }

        results: list[ToolResult] = []
        memories = list(retrieved_memories or [])
        for idx, (tool_name, step_query) in enumerate(plan_items):
            label, form, kind = self._activity_meta(tool_name)
            yield {
                "type": "activity",
                "phase": "tool_start",
                "step_index": idx,
                "total": total,
                "tool": tool_name,
                "label": label,
                "detail": step_query[:140],
                "form": form,
                "kind": kind,
            }
            try:
                if tool_name == "memory_search" and not compound_clauses:
                    result = MemorySearchTool(memories).run(step_query)
                else:
                    result = self._run_tool_guarded(tool_name, step_query, llm_generate_fn=llm_generate_fn)
            except Exception as exc:
                result = ToolResult(
                    name=tool_name,
                    success=False,
                    summary=f"{tool_name} failed.",
                    error=str(exc),
                )
            results.append(result)
            needs_learning = any(isinstance(d, dict) and d.get("needs_learning") for d in (result.data or []))
            yield {
                "type": "activity",
                "phase": "tool_done",
                "step_index": idx,
                "total": total,
                "tool": tool_name,
                "success": bool(result.success),
                "needs_learning": needs_learning,
                "summary": (result.summary or result.error or "")[:180],
                "sources": self._extract_sources(result),
                "form": form,
                "kind": kind,
            }
            if (
                compound_clauses
                and idx + 1 < total
                and tool_name in {"desktop_app_control", "window_manager", "browser_automation", "workflow_engine"}
            ):
                time.sleep(0.55)

        yield {"type": "results", "results": results}

    def execute(
        self,
        *,
        query: str,
        retrieved_memories: Iterable[RetrievedMemory] | None = None,
        llm_generate_fn=None,
    ) -> list[ToolResult]:
        results: list[ToolResult] = []
        for event in self.execute_iter(
            query=query,
            retrieved_memories=retrieved_memories,
            llm_generate_fn=llm_generate_fn,
        ):
            if event.get("type") == "results":
                results = event.get("results") or []
        return results
