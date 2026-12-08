from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core.version import APP_VERSION, DISCLAIMER

from apps.api.app.config import Settings
from apps.api.app.db import make_engine, make_session_factory
from apps.api.app.models import DEFAULT_PREFERENCES, Base
from apps.api.app.routes.api import router
from apps.api.app.services.runner import ensure_preferences

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("xauusd")


class Runtime:
    def __init__(self, settings: Settings, session_factory):
        self.settings = settings
        self.session_factory = session_factory
        self.defaults = dict(DEFAULT_PREFERENCES)
        self.defaults["timezone"] = settings.display_timezone
        self.lock = threading.Lock()
        self.cache = None
        self.tick = None
        self.stop_tick = threading.Event()
        self.status = {
            "provider_ok": None,
            "last_error": None,
            "last_fetch": None,
            "last_success": None,
            "last_state": None,
            "last_score": None,
            "provider": None,
            "symbol": None,
            "calendar_status": None,
            "news_status": None,
        }


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(engine)
        db = session_factory()
        try:
            ensure_preferences(db, app.state.runtime.defaults)
            db.commit()
        finally:
            db.close()
        scheduler = None
        tick_thread = None
        if settings.market_provider == "mt5":
            tick_thread = threading.Thread(target=_tick_loop, args=(app.state.runtime, settings), daemon=True)
            tick_thread.start()
        if settings.enable_scheduler:
            from apscheduler.schedulers.background import BackgroundScheduler

            from apps.api.app.services.runner import run_cycle

            scheduler = BackgroundScheduler(daemon=True)
            scheduler.add_job(
                lambda: _safe_cycle(app.state.runtime),
                "interval",
                seconds=max(30, settings.analysis_interval_seconds),
                id="analysis",
                max_instances=1,
                coalesce=True,
                next_run_time=datetime.now() + timedelta(seconds=5),
            )
            scheduler.start()
            logger.info("scheduler started every %s seconds", settings.analysis_interval_seconds)
        yield
        app.state.runtime.stop_tick.set()
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        from core.market_data.mt5_feed import close_mt5

        close_mt5()

    app = FastAPI(
        title="XAUUSD AI Market Analyst",
        version=APP_VERSION,
        description=DISCLAIMER,
        lifespan=lifespan,
    )
    origins = [item.strip() for item in settings.cors_origins.split(",") if item.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.runtime = Runtime(settings, session_factory)
    app.state.engine = engine

    @app.middleware("http")
    async def require_api_key(request, call_next):
        if settings.api_key and request.url.path.startswith("/api/"):
            if request.headers.get("x-api-key") != settings.api_key:
                return JSONResponse(status_code=401, content={"detail": "Missing or invalid X-API-Key."})
        return await call_next(request)

    @app.get("/")
    def root():
        return {
            "name": "XAUUSD AI Market Analyst",
            "version": APP_VERSION,
            "instrument": "XAUUSD",
            "execution": False,
            "disclaimer": DISCLAIMER,
        }

    app.include_router(router)
    return app


def _tick_loop(state: Runtime, settings) -> None:
    from core.market_data.mt5_feed import MetaTraderProvider

    provider = MetaTraderProvider(settings.mt5_symbol, settings.mt5_terminal_path, settings.mt5_server_utc_offset_hours)
    while not state.stop_tick.wait(1):
        try:
            state.tick = provider.read_live()
            state.status["last_error"] = None
        except Exception as exc:
            state.status["last_error"] = str(exc)
            logger.warning("1-second quote failed: %s", exc)


def _safe_cycle(state: Runtime) -> None:
    from apps.api.app.services.runner import run_cycle

    try:
        run_cycle(state)
    except Exception:
        logger.exception("scheduled analysis failed")


app = create_app()
