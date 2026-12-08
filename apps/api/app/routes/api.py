from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from core.notifications.telegram import send_message
from core.reporting.export import to_html, to_text
from core.utils import iso
from core.version import APP_VERSION, DISCLAIMER

from apps.api.app.services.runner import (
    add_price_zone,
    candles_from_db,
    get_preferences,
    get_report,
    history,
    latest_report,
    list_alerts,
    load_market,
    run_cycle,
    update_preferences,
)

router = APIRouter(prefix="/api/v1")
TIMEFRAMES = {"M1", "M5", "M15", "H1", "H4", "D1"}


class PreferencePatch(BaseModel):
    min_score: int | None = Field(default=None, ge=0, le=100)
    min_rr: float | None = Field(default=None, ge=0, le=20)
    session_filter: str | None = None
    blackout_minutes: int | None = Field(default=None, ge=0, le=24 * 60)
    max_alerts_per_day: int | None = Field(default=None, ge=1, le=50)
    alert_before_entry: bool | None = None
    alert_setup_forming: bool | None = None
    alert_qualified: bool | None = None
    alert_entry_zone: bool | None = None
    alert_confirmation: bool | None = None
    alert_invalidated: bool | None = None
    alert_expired: bool | None = None
    alert_news: bool | None = None


class PriceZoneIn(BaseModel):
    low: float
    high: float
    label: str = "Price zone"


def _state(request: Request):
    return request.app.state.runtime


def _language_models(settings) -> list[dict]:
    from core.ai_orchestrator.panel import reviewers_from_settings

    return [{"id": item["id"], "label": item["label"], "configured": bool(item["api_key"])} for item in reviewers_from_settings(settings)]


def _any_language_model(settings) -> bool:
    return any(item["configured"] for item in _language_models(settings))


@router.get("/market/xauusd/tick")
def tick(request: Request):
    state = _state(request)
    live = state.tick
    if not live:
        detail = state.status.get("last_error") or "The 1-second MetaTrader feed has not produced a quote yet."
        raise HTTPException(status_code=503, detail=detail)
    return live


@router.get("/market/xauusd/quote")
def quote(request: Request):
    state = _state(request)
    try:
        payload = load_market(state, max_age_seconds=20)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    quote_row = payload.quote
    return {
        "instrument": "XAUUSD",
        "last": quote_row.last,
        "bid": quote_row.bid,
        "ask": quote_row.ask,
        "spread": quote_row.spread,
        "daily_change": quote_row.daily_change,
        "daily_change_pct": quote_row.daily_change_pct,
        "timestamp": iso(quote_row.timestamp),
        "provider": quote_row.provider,
        "symbol": quote_row.symbol,
        "warnings": payload.warnings,
        "sources": payload.sources,
    }


@router.get("/market/xauusd/candles")
def candles(request: Request, timeframe: str = "H1", limit: int = 300):
    if timeframe not in TIMEFRAMES:
        raise HTTPException(status_code=422, detail="Timeframe must be D1, H4, H1, M15, M5, or M1.")
    limit = max(20, min(limit, 1500))
    state = _state(request)
    source = "MetaTrader"
    symbol = None
    try:
        payload = load_market(state, max_age_seconds=30)
        rows = payload.candles.get(timeframe) or []
        symbol = payload.quote.symbol
        source = payload.quote.provider or source
        sliced = rows[-limit:]
        data = [
            {
                "time": int(candle.timestamp.timestamp()),
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
            }
            for candle in sliced
        ]
    except Exception:
        data = candles_from_db(state, timeframe, limit)
        source = "database"
        if not data:
            raise HTTPException(status_code=503, detail=state.status.get("last_error") or "Market data is unavailable.")
    return {"instrument": "XAUUSD", "timeframe": timeframe, "source": source, "symbol": symbol, "candles": data}


@router.get("/analysis/latest")
def latest(request: Request):
    report = latest_report(_state(request))
    if report is None:
        raise HTTPException(status_code=404, detail="No analysis has been saved yet.")
    return report


@router.post("/analysis/run")
def run(request: Request):
    try:
        return run_cycle(_state(request))
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/analysis/history")
def analysis_history(request: Request, limit: int = 30, offset: int = 0):
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    return {"items": history(_state(request), limit, offset)}


@router.get("/analysis/{snapshot_id}")
def analysis_detail(snapshot_id: str, request: Request):
    report = get_report(_state(request), snapshot_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return report


@router.get("/analysis/{snapshot_id}/export")
def analysis_export(snapshot_id: str, request: Request, format: str = "text"):
    report = get_report(_state(request), snapshot_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    from fastapi.responses import HTMLResponse, PlainTextResponse

    if format == "html":
        return HTMLResponse(to_html(report))
    return PlainTextResponse(to_text(report))


@router.get("/levels")
def levels(request: Request):
    report = latest_report(_state(request))
    if report is None:
        return {"items": [], "note": "Run an analysis to calculate levels."}
    return {"snapshot_id": report.get("snapshot_id"), "items": report.get("levels") or []}


@router.get("/calendar")
def calendar(request: Request):
    from datetime import datetime, timezone

    from core.macro_news.calendar import fetch_calendar

    payload = fetch_calendar(_state(request).settings.calendar_url)
    now = datetime.now(timezone.utc)
    events = []
    for event in payload.get("events") or []:
        when = event.get("time")
        if hasattr(when, "isoformat"):
            stamp = when
            event = {**event, "time": stamp.isoformat()}
        else:
            stamp = None
        if stamp is not None:
            event["countdown_minutes"] = int((stamp - now).total_seconds() // 60)
        events.append(event)
    return {
        "status": payload.get("status"),
        "events": events,
        "summary": None,
        "risk": None,
        "sources": payload.get("sources") or [],
        "error": payload.get("error"),
    }


@router.get("/news")
def news(request: Request):
    report = latest_report(_state(request))
    payload = (report or {}).get("news") or {
        "status": "unavailable",
        "articles": [],
        "note": "Run an analysis after configuring NEWS_RSS_URL. Headlines are not invented.",
    }
    return payload


@router.get("/alerts")
def alerts(request: Request, limit: int = 50):
    return {"items": list_alerts(_state(request), max(1, min(limit, 200)))}


@router.post("/alerts")
def create_alert(body: PriceZoneIn, request: Request):
    if body.low == body.high:
        raise HTTPException(status_code=422, detail="The zone needs a high and a low.")
    return add_price_zone(_state(request), body.low, body.high, body.label)


@router.post("/alerts/test")
def test_alert(request: Request):
    settings = _state(request).settings
    text = (
        "XAUUSD AI ALERT — TEST\n"
        "This is a delivery test from the analyst. It is not a trade setup and not an order.\n"
        "Analysis only."
    )
    result = send_message(settings.telegram_bot_token, settings.telegram_chat_id, text)
    return result


@router.get("/settings")
def read_settings(request: Request):
    state = _state(request)
    return {
        "preferences": get_preferences(state),
        "display_timezone": state.settings.display_timezone,
        "market_provider": state.settings.market_provider,
        "llm_configured": _any_language_model(state.settings),
        "language_models": _language_models(state.settings),
        "telegram_configured": bool(state.settings.telegram_bot_token and state.settings.telegram_chat_id),
    }


@router.patch("/settings")
def patch_settings(body: PreferencePatch, request: Request):
    return update_preferences(_state(request), body.model_dump(exclude_none=True))


@router.get("/system/health")
def health(request: Request):
    state = _state(request)
    db_ok = True
    snapshots = 0
    try:
        from apps.api.app.models import AnalysisSnapshot

        db = state.session_factory()
        try:
            snapshots = db.query(AnalysisSnapshot).count()
        finally:
            db.close()
    except Exception as exc:
        db_ok = False
        state.status["last_error"] = str(exc)
    return {
        "app": "xauusd-ai-analyst",
        "version": APP_VERSION,
        "database_ok": db_ok,
        "snapshots": snapshots,
        "scheduler": state.settings.enable_scheduler,
        "interval_seconds": state.settings.analysis_interval_seconds,
        "market_provider": state.settings.market_provider,
        "llm_configured": _any_language_model(state.settings),
        "language_models": _language_models(state.settings),
        "telegram_configured": bool(state.settings.telegram_bot_token and state.settings.telegram_chat_id),
        "status": state.status,
        "disclaimer": DISCLAIMER,
    }


@router.get("/models")
def models():
    from ml.ensemble import current_report
    from ml.registry import registry

    return current_report() or registry()
