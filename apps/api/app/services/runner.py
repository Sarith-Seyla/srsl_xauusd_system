from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from core.macro_news.calendar import fetch_calendar
from core.macro_news.news import fetch_news
from core.market_data.factory import build_provider
from core.notifications.scanner import scan
from core.notifications.telegram import format_alert, send_message
from core.pipeline import analyze
from core.quant_models import registry
from core.utils import iso, utcnow
from core.version import APP_VERSION

from apps.api.app.models import AlertRecord, AnalysisSnapshot, MarketCandle, Preference

logger = logging.getLogger(__name__)


def ensure_preferences(db, defaults: dict) -> dict:
    row = db.get(Preference, 1)
    if row is None:
        row = Preference(id=1, data=dict(defaults))
        db.add(row)
        db.flush()
    merged = dict(defaults)
    merged.update(row.data or {})
    row.data = merged
    return merged


def load_market(state, max_age_seconds: int = 0):
    cached = state.cache
    now = utcnow()
    if cached and (now - cached["at"]).total_seconds() <= max_age_seconds:
        return cached["payload"]
    provider = build_provider(state.settings.market_provider, state.settings)
    payload = provider.fetch()
    state.cache = {"at": now, "payload": payload}
    state.status["provider_ok"] = True
    state.status["last_fetch"] = iso(now)
    state.status["provider"] = payload.quote.provider
    state.status["symbol"] = payload.quote.symbol
    state.status["last_error"] = None
    return payload


def run_cycle(state) -> dict:
    if not state.lock.acquire(blocking=False):
        latest = latest_report(state)
        if latest:
            latest = dict(latest)
            latest["note"] = "An analysis is already running. Showing the saved report."
            return latest
        raise RuntimeError("An analysis is already running.")
    try:
        return _run_cycle(state)
    except Exception as exc:
        state.status["last_error"] = str(exc)
        state.status["provider_ok"] = False
        logger.exception("analysis cycle failed")
        raise
    finally:
        state.lock.release()


def _run_cycle(state) -> dict:
    settings = state.settings
    payload = load_market(state, max_age_seconds=0)
    calendar = fetch_calendar(settings.calendar_url)
    news = fetch_news(settings.news_rss_url)
    state.status["calendar_status"] = calendar.get("status")
    state.status["news_status"] = news.get("status")
    now = utcnow()
    db = state.session_factory()
    try:
        preferences = ensure_preferences(db, state.defaults)
        bundle = {
            "now": now,
            "quote": payload.quote,
            "candles": payload.candles,
            "sources": payload.sources,
            "warnings": list(payload.warnings),
            "events": calendar.get("events") or [],
            "calendar_status": calendar.get("status"),
            "calendar_sources": calendar.get("sources") or [],
            "display_timezone": settings.display_timezone,
            "blackout_minutes": preferences.get("blackout_minutes") or 60,
            "llm": _llm(settings),
        }
        if calendar.get("error"):
            bundle["warnings"].append(f"Calendar unavailable: {calendar['error']}")
        report = analyze(bundle)
        snapshot_id = str(uuid.uuid4())
        report["snapshot_id"] = snapshot_id
        report["news"] = news
        report["models"] = registry()
        report["app_version"] = APP_VERSION
        versions = report.get("versions") or {}
        row = AnalysisSnapshot(
            id=snapshot_id,
            created_at=now,
            data_status=report["data_status"],
            feature_version=versions.get("features", ""),
            model_version=versions.get("rules_model", ""),
            input_fingerprint=versions.get("input_fingerprint", ""),
            bias=report["recommendation"]["direction"],
            regime=report["regime"]["label"],
            score=int(report["recommendation"]["score"]),
            state=report["recommendation"]["state"],
            report=report,
        )
        db.add(row)
        _store_candles(db, payload)
        _store_alerts(db, report, preferences, now, settings)
        db.commit()
        state.status["last_success"] = iso(now)
        state.status["last_state"] = report["recommendation"]["state"]
        state.status["last_score"] = report["recommendation"]["score"]
        return report
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def latest_report(state) -> dict | None:
    db = state.session_factory()
    try:
        row = db.query(AnalysisSnapshot).order_by(AnalysisSnapshot.created_at.desc()).first()
        return None if row is None else row.report
    finally:
        db.close()


def history(state, limit: int, offset: int) -> list[dict]:
    db = state.session_factory()
    try:
        rows = (
            db.query(AnalysisSnapshot)
            .order_by(AnalysisSnapshot.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        items = []
        for row in rows:
            quote = (row.report or {}).get("quote") or {}
            items.append(
                {
                    "id": row.id,
                    "created_at": iso(row.created_at),
                    "data_status": row.data_status,
                    "bias": row.bias,
                    "regime": row.regime,
                    "score": row.score,
                    "state": row.state,
                    "price": quote.get("last"),
                    "symbol": quote.get("symbol"),
                    "provider": quote.get("provider"),
                }
            )
        return items
    finally:
        db.close()


def get_report(state, snapshot_id: str) -> dict | None:
    db = state.session_factory()
    try:
        row = db.get(AnalysisSnapshot, snapshot_id)
        return None if row is None else row.report
    finally:
        db.close()


def list_alerts(state, limit: int) -> list[dict]:
    db = state.session_factory()
    try:
        rows = db.query(AlertRecord).order_by(AlertRecord.created_at.desc()).limit(limit).all()
        return [_alert_view(row) for row in rows]
    finally:
        db.close()


def get_preferences(state) -> dict:
    db = state.session_factory()
    try:
        prefs = ensure_preferences(db, state.defaults)
        db.commit()
        return prefs
    finally:
        db.close()


def update_preferences(state, patch: dict) -> dict:
    allowed = set(state.defaults) - {"price_zones"}
    db = state.session_factory()
    try:
        current = ensure_preferences(db, state.defaults)
        allowed_sessions = {"all", "asian", "london", "new_york", "overlap"}
        for key, value in patch.items():
            if key not in allowed or value is None:
                continue
            if key == "session_filter" and value not in allowed_sessions:
                continue
            current[key] = value
        row = db.get(Preference, 1)
        row.data = dict(current)
        db.commit()
        return dict(current)
    finally:
        db.close()


def add_price_zone(state, low: float, high: float, label: str) -> dict:
    db = state.session_factory()
    try:
        current = ensure_preferences(db, state.defaults)
        zones = list(current.get("price_zones") or [])
        zones.append({"low": round(min(low, high), 2), "high": round(max(low, high), 2), "label": label or "Price zone"})
        current["price_zones"] = zones[-20:]
        db.get(Preference, 1).data = dict(current)
        db.commit()
        return dict(current)
    finally:
        db.close()


def candles_from_db(state, timeframe: str, limit: int) -> list[dict]:
    db = state.session_factory()
    try:
        rows = (
            db.query(MarketCandle)
            .filter(MarketCandle.timeframe == timeframe)
            .order_by(MarketCandle.timestamp.desc())
            .limit(limit)
            .all()
        )
        rows.reverse()
        return [_candle_view(row) for row in rows]
    finally:
        db.close()


def _store_candles(db, payload) -> None:
    db.query(MarketCandle).delete()
    symbol = payload.quote.symbol
    rows = []
    for timeframe, candles in payload.candles.items():
        for candle in candles[-1500:]:
            rows.append(
                MarketCandle(
                    instrument="XAUUSD",
                    timeframe=timeframe,
                    timestamp=candle.timestamp,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=candle.close,
                    volume=candle.volume,
                    source=symbol,
                )
            )
    db.add_all(rows)


def _store_alerts(db, report: dict, preferences: dict, now: datetime, settings) -> None:
    previous = [
        {
            "setup_id": row.setup_id,
            "status": row.status,
            "lifecycle": row.lifecycle,
            "created_at": iso(row.created_at),
        }
        for row in db.query(AlertRecord).order_by(AlertRecord.created_at.desc()).limit(200)
    ]
    drafts = scan(report, preferences, previous, now)
    drafts.extend(_zone_alerts(report, preferences, now))
    sent_today = (
        db.query(AlertRecord)
        .filter(AlertRecord.created_at >= now - timedelta(days=1), AlertRecord.status == "sent")
        .count()
    )
    cap = int(preferences.get("max_alerts_per_day") or 8)
    for draft in drafts:
        if db.query(AlertRecord).filter(AlertRecord.dedupe_key == draft["dedupe_key"]).first():
            continue
        if sent_today >= cap and draft["lifecycle"] not in {"invalidated", "expired", "news_caution"}:
            continue
        text = format_alert(draft, report)
        delivery = send_message(settings.telegram_bot_token, settings.telegram_chat_id, text)
        status = "sent" if delivery.get("ok") else "stored"
        if delivery.get("ok"):
            sent_today += 1
        db.add(
            AlertRecord(
                setup_id=draft["setup_id"],
                lifecycle=draft["lifecycle"],
                dedupe_key=draft["dedupe_key"],
                status=status,
                direction=draft.get("direction") or "",
                score=draft.get("score"),
                delivery=delivery.get("detail") or delivery.get("status") or "",
                payload={"text": text, "delivery": delivery, "reason": draft.get("reason")},
                created_at=now,
            )
        )


def _zone_alerts(report: dict, preferences: dict, now: datetime) -> list[dict]:
    price = (report.get("quote") or {}).get("last")
    if price is None or report.get("data_status") != "valid":
        return []
    found = []
    for zone in preferences.get("price_zones") or []:
        low, high = zone.get("low"), zone.get("high")
        if low is None or high is None or not (low <= price <= high):
            continue
        found.append(
            {
                "setup_id": f"zone:{low}:{high}",
                "lifecycle": "entry_zone_reached",
                "direction": "neutral",
                "reason": f"Price is inside the watched zone {zone.get('label') or ''} ({low}–{high}).".strip(),
                "dedupe_key": f"zone:{low}:{high}:{now.date().isoformat()}",
                "score": report["recommendation"]["score"],
                "risk_reward": None,
            }
        )
    return found


def _llm(settings) -> dict | None:
    if not settings.llm_api_key:
        return None
    return {"api_key": settings.llm_api_key, "base_url": settings.llm_base_url, "model": settings.llm_model}


def _alert_view(row: AlertRecord) -> dict:
    return {
        "id": row.id,
        "setup_id": row.setup_id,
        "lifecycle": row.lifecycle,
        "status": row.status,
        "direction": row.direction,
        "score": row.score,
        "delivery": row.delivery,
        "text": (row.payload or {}).get("text"),
        "created_at": iso(row.created_at),
    }


def _candle_view(row: MarketCandle) -> dict:
    stamp = row.timestamp
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return {
        "time": int(stamp.timestamp()),
        "open": row.open,
        "high": row.high,
        "low": row.low,
        "close": row.close,
        "volume": row.volume,
    }
