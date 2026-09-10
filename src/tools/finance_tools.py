from typing import Dict, List, Tuple

import yfinance as yf


def _fmt(value) -> str:
    """Large numbers are unreadable raw; percentages come back inconsistently."""
    if value is None or value == "N/A":
        return "N/A"
    if isinstance(value, (int, float)):
        if abs(value) >= 1_000_000_000:
            return f"{value / 1_000_000_000:,.2f}B"
        if abs(value) >= 1_000_000:
            return f"{value / 1_000_000:,.2f}M"
        return f"{value:,.2f}"
    return str(value)


def get_stock_info(ticker: str) -> Tuple[str, List[Dict[str, str]]]:
    """Key financial metrics for a ticker, plus the source to attribute them to."""
    try:
        stock = yf.Ticker(ticker)
        info = stock.info

        # An unknown ticker returns a near-empty dict rather than raising.
        if not info or not info.get("symbol") and not info.get("shortName"):
            return (
                f"No market data found for '{ticker}'. It may not be a valid ticker symbol.",
                [],
            )

        metrics = {
            "Company": info.get("shortName", ticker),
            "Sector": info.get("sector", "N/A"),
            "Current Price": _fmt(info.get("currentPrice") or info.get("regularMarketPrice")),
            "52 Week High": _fmt(info.get("fiftyTwoWeekHigh")),
            "52 Week Low": _fmt(info.get("fiftyTwoWeekLow")),
            "Market Cap": _fmt(info.get("marketCap")),
            "PE Ratio": _fmt(info.get("trailingPE")),
            "Forward PE": _fmt(info.get("forwardPE")),
            "Dividend Yield": _fmt(info.get("dividendYield")),
        }

        try:
            earnings = stock.quarterly_income_stmt.loc['Net Income'].dropna()
            if not earnings.empty:
                metrics["Recent Qtr Net Income"] = f"${earnings.iloc[0]:,.2f}"
        except Exception:
            metrics["Recent Qtr Net Income"] = "Data unavailable"

        result = f"Financial Metrics for {ticker}:\n"
        for key, value in metrics.items():
            result += f"- {key}: {value}\n"
        source = [{
            "title": f"{metrics['Company']} ({ticker}) - market data",
            "url": f"https://finance.yahoo.com/quote/{ticker}",
            "kind": "web",
        }]
        return result, source
    except Exception as e:
        return f"Error fetching stock info for {ticker}: {str(e)}", []


def _article_fields(article: dict) -> dict:
    """Normalise a yfinance news item across schema versions.

    Older yfinance returned flat keys (title/publisher/link). Newer versions
    nest everything under `content`, with the publisher at
    content.provider.displayName and the URL at content.canonicalUrl.url.
    Reading only the flat keys silently produced "Title: None" for every item.
    """
    content = article.get("content") or {}

    title = article.get("title") or content.get("title") or "Untitled"

    publisher = article.get("publisher")
    if not publisher:
        provider = content.get("provider") or {}
        publisher = provider.get("displayName") or "Unknown"

    link = article.get("link")
    if not link:
        canonical = content.get("canonicalUrl") or {}
        click = content.get("clickThroughUrl") or {}
        link = canonical.get("url") or click.get("url") or ""

    summary = content.get("summary") or article.get("summary") or ""

    return {"title": title, "publisher": publisher, "link": link, "summary": summary}


def get_stock_news(ticker: str) -> Tuple[str, List[Dict[str, str]]]:
    """Latest news for a ticker, plus each article's link for attribution.

    These are real, citable sources the analyst prompt reads -- previously they
    existed only inside the prompt string and the reader never saw them.
    """
    try:
        stock = yf.Ticker(ticker)
        news = stock.news

        if not news:
            return f"No recent news found for {ticker}.", []

        sources: List[Dict[str, str]] = []
        result = f"Recent News for {ticker}:\n"
        for article in news[:3]:
            fields = _article_fields(article)
            result += f"- Title: {fields['title']}\n"
            result += f"  Publisher: {fields['publisher']}\n"
            if fields["link"]:
                result += f"  Link: {fields['link']}\n"
                sources.append({
                    "title": fields["title"],
                    "url": fields["link"],
                    "kind": "web",
                })
            if fields["summary"]:
                result += f"  Summary: {fields['summary'][:300]}\n"
            result += "\n"
        return result, sources
    except Exception as e:
        return f"Error fetching news for {ticker}: {str(e)}", []
