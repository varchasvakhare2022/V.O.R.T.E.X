from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

from .base import BaseTool, ToolResult


ALLOWED_TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".yml", ".yaml", ".js", ".ts", ".tsx", ".jsx", ".cjs"}


class DocumentReaderTool(BaseTool):
    name = "document_reader"

    def run(self, query: str) -> ToolResult:
        raw_path = self._extract_path(query)
        if not raw_path:
            return ToolResult(
                name=self.name,
                success=False,
                summary="No file path was detected in the request.",
                error="Specify a workspace file such as README.md or backend/manage.py.",
            )

        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = Path(settings.REPO_ROOT) / raw_path
        candidate = candidate.resolve()

        repo_root = Path(settings.REPO_ROOT).resolve()
        if repo_root not in candidate.parents and candidate != repo_root:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Document read was blocked.",
                error="Requested path is outside the project workspace.",
            )

        if not candidate.exists() or not candidate.is_file():
            # Fallback: find matching filename anywhere in workspace (excluding heavy dirs)
            matches = [
                p for p in repo_root.rglob(candidate.name)
                if p.is_file() and not any(part in {"node_modules", ".venv", ".git", "dist"} for part in p.parts)
            ]
            if matches:
                candidate = matches[0]
            else:
                return ToolResult(
                    name=self.name,
                    success=False,
                    summary=f"Document '{raw_path}' could not be found.",
                    error="File does not exist in the workspace.",
                )

        if candidate.suffix.lower() not in ALLOWED_TEXT_EXTENSIONS:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Document type is not supported yet.",
                error="Only text-like files are supported right now.",
            )

        content = candidate.read_text(encoding="utf-8", errors="ignore")[:5000]
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Read document {candidate.name}.",
            data=[{"title": candidate.name, "path": str(candidate), "content": content}],
            sources=[{"title": candidate.name, "url": str(candidate), "source": "local_file"}],
        )

    def _extract_path(self, query: str) -> str:
        match = re.search(
            r"([A-Za-z0-9_./\\-]+\.(?:txt|md|py|json|csv|ya?ml|jsx?|tsx?|cjs))\b",
            query,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip("\"' ")
        return ""
