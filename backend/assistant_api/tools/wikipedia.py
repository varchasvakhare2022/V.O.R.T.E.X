from __future__ import annotations

import re
from html import unescape
from urllib.parse import quote_plus

import requests
from django.conf import settings

from .base import BaseTool, ToolResult


class WikipediaTool(BaseTool):
    name = "wikipedia"

    def _clean_search_query(self, query: str) -> str:
        cleaned = (query or "").strip()
        cleaned = re.sub(
            r"^(?:please\s+|can you\s+|could you\s+)?(?:reply in [^:]+:\s*|answer in [^:]+:\s*)?",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"^(?:who\s+is|who\s+was|who\s+were|what\s+is\s+the|what\s+is|what\s+are\s+the|what\s+was\s+the|tell\s+me\s+about|history\s+of|wikipedia\s+(?:for|of|on)?|wiki\s+)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = cleaned.strip(" ?.!\"'")
        return cleaned or (query or "").strip()

    def run(self, query: str) -> ToolResult:
        search_term = self._clean_search_query(query)
        response = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": search_term,
                "format": "json",
                "utf8": 1,
                "srlimit": settings.VORTEX_WEB_SEARCH_TOP_K,
            },
            timeout=settings.VORTEX_TOOL_TIMEOUT,
            headers={"User-Agent": "VORTEX/1.0"},
        )
        response.raise_for_status()
        payload = response.json()
        results = (payload.get("query") or {}).get("search") or []

        items: list[dict] = []
        sources: list[dict] = []
        for result in results[: settings.VORTEX_WEB_SEARCH_TOP_K]:
            title = result.get("title") or "Wikipedia result"
            snippet = unescape(re.sub(r"<[^>]+>", " ", result.get("snippet") or "")).strip()
            url = f"https://en.wikipedia.org/wiki/{quote_plus(title.replace(' ', '_'))}"
            items.append({"title": title, "snippet": snippet, "url": url, "source": "Wikipedia"})
            sources.append({"title": title, "url": url, "source": "Wikipedia"})

        return ToolResult(
            name=self.name,
            success=True,
            summary="Wikipedia returned reference material." if items else "Wikipedia did not return a matching article.",
            data=items,
            sources=sources,
        )
