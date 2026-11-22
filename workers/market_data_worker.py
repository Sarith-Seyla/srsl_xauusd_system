from apps.api.app.config import Settings
from apps.api.app.main import create_app
from apps.api.app.services.runner import load_market


def fetch_once(settings: Settings | None = None):
    application = create_app(settings or Settings())
    return load_market(application.state.runtime, max_age_seconds=0)
