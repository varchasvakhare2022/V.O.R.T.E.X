from __future__ import annotations

import re
from html import unescape

import requests
from django.conf import settings

from .base import BaseTool, ToolResult


class URLReaderTool(BaseTool):
    name = "url_reader"

    def run(self, query: str) -> ToolResult:
        url = query.strip()
        response = requests.get(
            url,
            timeout=settings.VORTEX_TOOL_TIMEOUT,
            headers={"User-Agent": "VORTEX/1.0"},
        )
        response.raise_for_status()
        html = response.text
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
        title = unescape(re.sub(r"\s+", " ", title_match.group(1))).strip() if title_match else url
        paragraph_matches = re.findall(r"<p[^>]*>(.*?)</p>", html, flags=re.IGNORECASE | re.DOTALL)
        paragraphs = [
            unescape(re.sub(r"<[^>]+>", " ", paragraph)).strip()
            for paragraph in paragraph_matches
        ]
        paragraphs = [paragraph for paragraph in paragraphs if paragraph]
        content = "\n".join(paragraphs[:8])[:4000]
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Fetched page content from {title}.",
            data=[{"title": title, "url": url, "content": content}],
            sources=[{"title": title, "url": url, "source": "web_page"}],
        )
