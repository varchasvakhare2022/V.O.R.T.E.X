from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings

from .base import BaseTool, ToolResult


CODE_EXTENSIONS = {".py", ".js", ".ts", ".tsx", ".jsx", ".cjs", ".json", ".md", ".css", ".html"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "dist", "__pycache__", "migrations"}
STOP_WORDS = {"read", "inspect", "project", "context", "code", "repo", "repository", "codebase", "file", "files", "search", "the", "this", "what", "how"}


class CodeRepoReaderTool(BaseTool):
    name = "code_repo_reader"

    def run(self, query: str) -> ToolResult:
        tokens = [
            tok for tok in re.findall(r"[a-z0-9_.-]+", query.lower())
            if len(tok) > 2 and tok not in STOP_WORDS
        ]
        matches: list[dict] = []
        root = Path(settings.REPO_ROOT)

        candidates: list[Path] = []
        for path in root.rglob("*"):
            if any(part in SKIP_DIRS or part.startswith(".") for part in path.parts):
                continue
            if not path.is_file() or path.suffix.lower() not in CODE_EXTENSIONS:
                continue
            candidates.append(path)

        if not tokens:
            # Return README + key architecture files for general "inspect project context" requests
            preferred = [
                root / "README.md",
                root / "backend" / "assistant_api" / "security.py",
                root / "frontend" / "electron" / "main.cjs",
            ]
            selected = [p for p in preferred if p.is_file()] or candidates[: settings.VORTEX_DEEP_SEARCH_TOP_K]
        else:
            scored: list[tuple[int, Path]] = []
            for path in candidates:
                rel = str(path.relative_to(root)).lower()
                score = sum(1 for tok in tokens if tok in rel)
                if score > 0:
                    scored.append((score, path))
            scored.sort(key=lambda item: item[0], reverse=True)
            selected = [path for _, path in scored[: settings.VORTEX_DEEP_SEARCH_TOP_K]]

        for path in selected[: settings.VORTEX_DEEP_SEARCH_TOP_K]:
            snippet = path.read_text(encoding="utf-8", errors="ignore")[:2200]
            matches.append(
                {
                    "title": path.name,
                    "path": str(path),
                    "content": snippet,
                }
            )

        return ToolResult(
            name=self.name,
            success=True,
            summary="Repo reader found relevant project files." if matches else "Repo reader did not find a close file match.",
            data=matches,
            sources=[{"title": item["title"], "url": item["path"], "source": "repo"} for item in matches],
        )
