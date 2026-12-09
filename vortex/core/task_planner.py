from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PlannedStep:
    tool_name: str
    instruction: str
    needs_confirmation: bool = False


@dataclass
class PlannedTask:
    goal: str
    steps: list[PlannedStep] = field(default_factory=list)


class TaskPlanner:
    """Simple container for future multi-step execution planning."""

    def plan(self, goal: str) -> PlannedTask:
        return PlannedTask(goal=goal, steps=[])
