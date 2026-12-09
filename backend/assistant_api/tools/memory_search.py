from __future__ import annotations

from .base import BaseTool, ToolResult
from ..rag import RetrievedMemory


class MemorySearchTool(BaseTool):
    name = "memory_search"

    def __init__(self, memories: list[RetrievedMemory]) -> None:
        self.memories = memories

    def run(self, query: str) -> ToolResult:
        items = [
            {
                "message_id": memory.message_id,
                "conversation_id": memory.conversation_id,
                "role": memory.role,
                "content": memory.content,
                "score": round(memory.score, 4),
                "created_at": memory.created_at,
            }
            for memory in self.memories
        ]
        return ToolResult(
            name=self.name,
            success=True,
            summary="Relevant memory was retrieved." if items else "No relevant stored memory was found.",
            data=items,
            sources=[],
        )
