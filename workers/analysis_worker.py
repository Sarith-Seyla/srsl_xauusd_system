"""One analysis pass. The API scheduler calls the same cycle."""

from apps.api.app.config import Settings
from apps.api.app.main import create_app
from apps.api.app.services.runner import run_cycle


def run_once(settings: Settings | None = None) -> dict:
    application = create_app(settings or Settings())
    return run_cycle(application.state.runtime)
