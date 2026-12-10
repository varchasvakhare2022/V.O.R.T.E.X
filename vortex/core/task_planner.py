from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Callable, Optional


@dataclass
class PlannedStep:
    tool_name: str
    instruction: str
    needs_confirmation: bool = False


@dataclass
class PlannedTask:
    goal: str
    steps: list[PlannedStep] = field(default_factory=list)


ALLOWED_PLAN_TOOLS = (
    "system_control",
    "system_health",
    "desktop_app_control",
    "desktop_input_control",
    "window_manager",
    "browser_automation",
    "screen_observer",
    "meeting_agent",
    "workflow_engine",
    "web_search",
    "wikipedia",
    "financial_data",
    "document_reader",
    "code_repo_reader",
)


class TaskPlanner:
    """
    Hybrid deterministic + optional LLM JSON planner decomposing multi-step user goals
    into ordered tool invocations with policy confirmation tagging.
    """

    def plan(
        self,
        goal: str,
        *,
        choose_tools_fn: Optional[Callable[[str], list[str]]] = None,
        policy_eval_fn: Optional[Callable[[str, str], bool]] = None,
        llm_generate_fn: Optional[Callable[[str, str], str]] = None,
    ) -> PlannedTask:
        normalized = " ".join((goal or "").strip().split())
        if not normalized:
            return PlannedTask(goal=goal, steps=[])

        clauses = self._split_goal(normalized)
        steps: list[PlannedStep] = []

        if len(clauses) >= 2 and choose_tools_fn is not None:
            for clause in clauses[:5]:
                tools = choose_tools_fn(clause)
                if tools:
                    tname = tools[0]
                    needs_conf = bool(policy_eval_fn(clause, tname)) if policy_eval_fn else False
                    steps.append(PlannedStep(tool_name=tname, instruction=clause, needs_confirmation=needs_conf))

        # Optional LLM step planning when goal signals chaining but deterministic splitter couldn't separate
        if (
            not steps
            and llm_generate_fn is not None
            and any(tok in normalized.lower() for tok in (" and then ", " after that ", " then ", " and search ", " and open ", " and check "))
        ):
            llm_steps = self._llm_plan(normalized, llm_generate_fn, policy_eval_fn)
            if llm_steps:
                steps = llm_steps

        return PlannedTask(goal=normalized, steps=steps)

    @staticmethod
    def _split_goal(goal: str) -> list[str]:
        parts = re.split(r"\s*(?:;|->|\band then\b|\bafter that\b|\bthen\b)\s*", goal, flags=re.IGNORECASE)
        if len(parts) < 2 and re.search(r"\s+\band\b\s+", goal, re.IGNORECASE):
            if not re.match(r"^\s*(?:type|write|copy|check\s+battery\s+and\s+ram)\b", goal, re.IGNORECASE):
                parts = re.split(r"\s+\band\b\s+", goal, flags=re.IGNORECASE)
        return [p.strip() for p in parts if p and p.strip()]

    @staticmethod
    def _llm_plan(
        goal: str,
        llm_generate_fn: Callable[[str, str], str],
        policy_eval_fn: Optional[Callable[[str, str], bool]],
    ) -> list[PlannedStep]:
        sys_p = (
            "You decompose user laptop goals into a JSON array of at most 4 steps. "
            f"Allowed tool_name values: {', '.join(ALLOWED_PLAN_TOOLS)}. "
            'Return ONLY JSON like [{"tool_name":"...","instruction":"..."}].'
        )
        try:
            raw = llm_generate_fn(sys_p, goal)
            start = raw.find("[")
            end = raw.rfind("]")
            if start == -1 or end <= start:
                return []
            parsed = json.loads(raw[start : end + 1])
            if not isinstance(parsed, list):
                return []
            steps: list[PlannedStep] = []
            for row in parsed[:4]:
                if not isinstance(row, dict):
                    continue
                tname = str(row.get("tool_name") or "").strip()
                instr = str(row.get("instruction") or "").strip()
                if tname in ALLOWED_PLAN_TOOLS and instr:
                    needs_conf = bool(policy_eval_fn(instr, tname)) if policy_eval_fn else False
                    steps.append(PlannedStep(tool_name=tname, instruction=instr, needs_confirmation=needs_conf))
            return steps
        except Exception:
            return []
