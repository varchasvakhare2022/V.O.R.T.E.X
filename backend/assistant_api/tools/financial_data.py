from __future__ import annotations

import re

import yfinance as yf

from .base import BaseTool, ToolResult


TICKER_MAP = {
    "tesla": "TSLA",
    "apple": "AAPL",
    "microsoft": "MSFT",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "amazon": "AMZN",
    "nvidia": "NVDA",
    "meta": "META",
}


class FinancialDataTool(BaseTool):
    name = "financial_data"

    def run(self, query: str) -> ToolResult:
        lowered = query.lower()
        symbol = self._extract_symbol(lowered)
        if not symbol:
            return ToolResult(
                name=self.name,
                success=False,
                summary="Finance lookup could not determine a ticker symbol.",
                error="No supported company or symbol was detected in the request.",
            )

        ticker = yf.Ticker(symbol)
        fast = ticker.fast_info or {}
        info = getattr(ticker, "info", {}) or {}

        price = fast.get("lastPrice") or fast.get("regularMarketPrice") or info.get("regularMarketPrice")
        previous_close = fast.get("previousClose") or info.get("regularMarketPreviousClose")
        currency = fast.get("currency") or info.get("currency") or "USD"
        exchange = info.get("exchange") or fast.get("exchange") or ""
        short_name = info.get("shortName") or info.get("longName") or symbol

        if price in (None, ""):
            return ToolResult(
                name=self.name,
                success=False,
                summary=f"Finance lookup for {symbol} returned no live price.",
                error="No current market price was returned by the data source.",
            )

        change = None
        change_pct = None
        if previous_close not in (None, "", 0):
            change = float(price) - float(previous_close)
            change_pct = (change / float(previous_close)) * 100

        item = {
            "title": short_name,
            "symbol": symbol,
            "price": round(float(price), 4),
            "currency": currency,
            "previous_close": round(float(previous_close), 4) if previous_close not in (None, "") else None,
            "change": round(change, 4) if change is not None else None,
            "change_percent": round(change_pct, 4) if change_pct is not None else None,
            "exchange": exchange,
            "source": "Yahoo Finance",
            "url": f"https://finance.yahoo.com/quote/{symbol}",
        }
        return ToolResult(
            name=self.name,
            success=True,
            summary=f"Retrieved current market data for {symbol}.",
            data=[item],
            sources=[{"title": f"{short_name} ({symbol})", "url": item["url"], "source": "Yahoo Finance"}],
        )

    def _extract_symbol(self, lowered_query: str) -> str | None:
        for name, symbol in TICKER_MAP.items():
            if name in lowered_query:
                return symbol

        match = re.search(r"\b[A-Z]{1,5}\b", lowered_query.upper())
        if match:
            return match.group(0)
        return None
