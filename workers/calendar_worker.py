from core.macro_news.calendar import fetch_calendar

from apps.api.app.config import Settings


def fetch_once(settings: Settings | None = None) -> dict:
    settings = settings or Settings()
    return fetch_calendar(settings.calendar_url)
