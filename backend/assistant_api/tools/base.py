from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class ToolResult:
    name: str
    success: bool
    summary: str
    data: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class BaseTool:
    name = "base"

    def run(self, query: str) -> ToolResult:
        raise NotImplementedError
