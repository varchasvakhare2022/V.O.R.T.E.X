from __future__ import annotations

from django.conf import settings

from .base import BaseTool, ToolResult
from .url_reader import URLReaderTool
from .web_search import WebSearchTool
from .wikipedia import WikipediaTool


class DeepResearchTool(BaseTool):
    name = "deep_search"

    def __init__(self) -> None:
        self.web_search = WebSearchTool()
        self.wikipedia = WikipediaTool()
        self.url_reader = URLReaderTool()

    def run(self, query: str) -> ToolResult:
        web_result = self.web_search.run(query)
        wiki_result = self.wikipedia.run(query)

        page_results: list[dict] = []
        source_candidates = [*web_result.sources, *wiki_result.sources]
        for source in source_candidates[: settings.VORTEX_DEEP_SEARCH_TOP_K]:
            url = source.get("url") or ""
            if not url.startswith("http"):
                continue
            try:
                page_result = self.url_reader.run(url)
            except Exception:
                continue
            page_results.extend(page_result.data)

        return ToolResult(
            name=self.name,
            success=True,
            summary="Deep research gathered search, Wikipedia, and fetched page content.",
            data=[
                {"kind": "web_search", "items": web_result.data},
                {"kind": "wikipedia", "items": wiki_result.data},
                {"kind": "page_reader", "items": page_results},
            ],
            sources=[*web_result.sources, *wiki_result.sources][: settings.VORTEX_WEB_SEARCH_TOP_K + settings.VORTEX_DEEP_SEARCH_TOP_K],
        )
