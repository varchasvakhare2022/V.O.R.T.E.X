from __future__ import annotations

from dataclasses import dataclass, field

from .policy import Phase1Policy, PolicyDecision
from .tools.base import ToolResult


@dataclass(frozen=True)
class ToolExecutionRequest:
    tool_name: str
    query: str
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ToolExecutionOutcome:
    request: ToolExecutionRequest
    decision: PolicyDecision
    result: ToolResult


class AssistantExecutor:
    """Runs tool requests behind a confirmation-aware policy gate."""

    def __init__(self, policy: Phase1Policy | None = None) -> None:
        self.policy = policy or Phase1Policy()

    def execute(self, request: ToolExecutionRequest, runner, *, confirmed: bool = False) -> ToolExecutionOutcome:
        decision = self.policy.evaluate(query=request.query, tool_name=request.tool_name, confirmed=confirmed)
        if not decision.allowed:
            result = ToolResult(
                name=request.tool_name,
                success=False,
                summary="Action blocked by policy.",
                error="; ".join(decision.reasons),
                data=[{"policy_blocked": True, "reasons": decision.reasons}],
            )
            return ToolExecutionOutcome(request=request, decision=decision, result=result)

        if decision.requires_confirmation:
            result = ToolResult(
                name=request.tool_name,
                success=False,
                summary="Action requires confirmation before execution.",
                error="Confirmation required.",
                data=[{"needs_confirmation": True, "tool_name": request.tool_name, "query": request.query, "reasons": decision.reasons}],
            )
            return ToolExecutionOutcome(request=request, decision=decision, result=result)

        result = runner(request.query)
        return ToolExecutionOutcome(request=request, decision=decision, result=result)
