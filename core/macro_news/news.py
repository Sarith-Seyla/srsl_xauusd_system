from __future__ import annotations

import hashlib
from xml.etree import ElementTree

import httpx


def fetch_news(url: str) -> dict:
    if not url:
        return {
            "status": "unavailable",
            "articles": [],
            "note": "No news feed is configured. The app does not invent headlines.",
        }
    try:
        response = httpx.get(url, timeout=20, headers={"User-Agent": "xauusd-ai-analyst/1.0"})
        response.raise_for_status()
        root = ElementTree.fromstring(response.text)
    except Exception as exc:
        return {"status": "unavailable", "articles": [], "note": str(exc)}
    articles = []
    for item in root.findall(".//item")[:15]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        published = (item.findtext("pubDate") or "").strip()
        if not title or not link:
            continue
        articles.append(
            {
                "title": title,
                "url": link,
                "published": published,
                "source": url,
                "hash": hashlib.sha256(f"{title}|{link}".encode()).hexdigest()[:16],
                "fact": title,
                "interpretation": None,
            }
        )
    return {
        "status": "available" if articles else "unavailable",
        "articles": articles,
        "note": "Titles are source text. Interpretation is left empty unless a grounded explainer is enabled.",
    }
