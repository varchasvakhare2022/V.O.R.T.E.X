from __future__ import annotations

import requests
from bs4 import BeautifulSoup
from django.conf import settings

from .base import BaseTool, ToolResult


class WebSearchTool(BaseTool):
    name = "web_search"

    def run(self, query: str) -> ToolResult:
        items: list[dict] = []
        sources: list[dict] = []
        self._add_instant_results(query, items, sources)
        self._add_html_results(query, items, sources)

        return ToolResult(
            name=self.name,
            success=True,
            summary="Web search found public results." if items else "No strong web search results were found.",
            data=items,
            sources=sources,
        )

    def _add_instant_results(self, query: str, items: list[dict], sources: list[dict]) -> None:
        response = requests.get(
            "https://api.duckduckgo.com/",
            params={
                "q": query,
                "format": "json",
                "no_html": 1,
                "skip_disambig": 1,
                "no_redirect": 1,
            },
            timeout=settings.VORTEX_TOOL_TIMEOUT,
            headers={"User-Agent": "VORTEX/1.0"},
        )
        response.raise_for_status()
        payload = response.json()

        abstract = (payload.get("AbstractText") or "").strip()
        if abstract:
            title = payload.get("Heading") or "Instant answer"
            url = payload.get("AbstractURL") or ""
            source = payload.get("AbstractSource") or "DuckDuckGo"
            items.append({"title": title, "snippet": abstract, "url": url, "source": source})
            if url:
                sources.append({"title": title, "url": url, "source": source})

    def _add_html_results(self, query: str, items: list[dict], sources: list[dict]) -> None:
        if len(items) >= settings.VORTEX_WEB_SEARCH_TOP_K:
            return

        response = requests.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            timeout=settings.VORTEX_TOOL_TIMEOUT,
            headers={"User-Agent": "VORTEX/1.0"},
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        results = soup.select(".result")
        existing_urls = {item.get("url") for item in items}

        for result in results:
            if len(items) >= settings.VORTEX_WEB_SEARCH_TOP_K:
                break
            title_link = result.select_one(".result__title a")
            snippet_node = result.select_one(".result__snippet")
            if not title_link:
                continue
            title = title_link.get_text(" ", strip=True)
            url = title_link.get("href") or ""
            snippet = snippet_node.get_text(" ", strip=True) if snippet_node else ""
            if not title or not url or url in existing_urls:
                continue
            entry = {
                "title": title,
                "snippet": snippet,
                "url": url,
                "source": "DuckDuckGo HTML",
            }
            items.append(entry)
            sources.append({"title": title, "url": url, "source": "DuckDuckGo HTML"})
            existing_urls.add(url)
