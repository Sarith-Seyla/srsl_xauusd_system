from core.macro_news.news import fetch_news

from apps.api.app.config import Settings


def fetch_once(settings: Settings | None = None) -> dict:
    settings = settings or Settings()
    return fetch_news(settings.news_rss_url)
