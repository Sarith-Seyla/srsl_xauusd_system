from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from core.macro_news.calendar import fetch_calendar
from core.macro_news.news import fetch_news
from core.market_data.factory import build_provider
from core.notifications.scanner import scan
from core.notifications.telegram import format_alert, send_message
from core.ai_orchestrator.panel import apply_language_panel
from core.pipeline import analyze
from ml.clean_score import closes_from_candles, latest_clean_score
from ml.ensemble import evaluate
from core.utils import ensure_utc, iso, utcnow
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
        _hold_plan(db, report, payload.candles.get("M15") or [], now)
        report["track_record"] = _track_record(db, report, payload.candles.get("M5") or [])
        report["models"] = evaluate(payload.candles.get("H1") or [])
        _apply_model_gate(report)
        apply_language_panel(report, settings)
        daily = payload.candles.get("D1") or []
        clean_model = latest_clean_score(
            settings.clean_model_path,
            closes_from_candles(daily),
            symbol=payload.quote.symbol,
            source=f"{payload.quote.provider} {payload.quote.symbol} daily",
            display_timezone=settings.display_timezone,
        )
        report["clean_model"] = clean_model
        state.status["clean_model_score"] = clean_model.get("score")
        state.status["clean_model_close"] = clean_model.get("close")
        state.status["clean_model_session"] = clean_model.get("session")
        logger.info(
            "analysis state=%s score=%s clean_model=%s close=%s session=%s",
            report["recommendation"]["state"],
            report["recommendation"]["score"],
            clean_model.get("score"),
            clean_model.get("close"),
            clean_model.get("session"),
        )
        snapshot_id = str(uuid.uuid4())
        report["snapshot_id"] = snapshot_id
        report["news"] = news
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


def _track_record(db, report: dict, candles: list) -> dict:
    from core.tracking.outcomes import track_record

    rows = db.query(AnalysisSnapshot).order_by(AnalysisSnapshot.created_at.desc()).limit(400).all()
    older = [row.report for row in reversed(rows) if row.report]
    return track_record(older + [report], candles)


def _recent_trade(db, now: datetime) -> dict | None:
    rows = db.query(AnalysisSnapshot).order_by(AnalysisSnapshot.created_at.desc()).limit(40).all()
    for row in rows:
        stamp = row.created_at
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if now - stamp > timedelta(minutes=30):
            return None
        saved = row.report or {}
        plan = saved.get("recommendation") or {}
        if plan.get("state") in {"BUY_SCENARIO", "SELL_SCENARIO"} and plan.get("entry_zone") and plan.get("stop_reference") is not None:
            return saved
    return None


def _held_until(saved: dict, plan: dict) -> datetime:
    """The hold ends 30 minutes after the plan was first published. Later analyses keep that clock."""
    raw = plan.get("held_until")
    if raw:
        stamp = datetime.fromisoformat(raw)
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    started = saved.get("timestamp")
    origin = datetime.fromisoformat(started) if started else datetime.now(timezone.utc)
    if origin.tzinfo is None:
        origin = origin.replace(tzinfo=timezone.utc)
    return origin + timedelta(minutes=30)


def _hold_plan(db, report: dict, candles: list, now: datetime) -> None:
    """Keep the last buy or sell prices for 30 minutes unless price trades through the stop."""
    fresh = report.get("recommendation") or {}
    if report.get("data_status") != "valid" or fresh.get("state") == "EVENT_CAUTION":
        return
    direction = fresh.get("direction")
    if direction not in ("bullish", "bearish"):
        return
    saved = _recent_trade(db, now)
    if not saved:
        return
    held_basis = ((saved.get("scenarios") or {}).get(direction) or {}).get("entry_basis")
    if held_basis not in {"h4_demand", "h4_supply", "h4_fvg"}:
        return
    plan = saved["recommendation"]
    if plan.get("direction") != direction:
        return
    held_until = _held_until(saved, plan)
    if ensure_utc(now) >= held_until:
        return
    price = report["quote"]["last"]
    stop = plan["stop_reference"]
    if direction == "bearish" and price > stop:
        return
    if direction == "bullish" and price < stop:
        return
    zone = plan["entry_zone"]
    for key in ("entry_zone", "entry_reference", "stop_reference", "stop_rationale", "targets", "risk_reward", "trigger", "confirmation", "invalidation"):
        fresh[key] = plan.get(key)
    atr = ((report.get("timeframes") or {}).get("M15") or {}).get("indicators", {}).get("atr14") or 1
    from core.scenario_engine.generator import _placement, estimate_entry_match
    from core.scoring.score import apply_scored_reward, decide_state, hide_unpublished_plan

    status, _distance, distance_atr = _placement(direction, price, zone["low"], zone["high"], stop, float(atr))
    fresh["zone_status"] = status
    rr = apply_scored_reward(fresh)
    state, reason = decide_state(
        data_status=report["data_status"],
        conflict=bool(fresh.get("htf_conflict")),
        direction=direction,
        score=fresh.get("score") or 0,
        event_soon=False,
        zone_status=status,
        distance_atr=distance_atr,
        confirmed=bool(plan.get("confirmation")),
        rr_tp2=rr,
        conflict_reason=fresh.get("htf_conflict_reason"),
    )
    fresh["state"] = state
    fresh["state_reason"] = reason
    hide_unpublished_plan(fresh)
    fresh["entry_match"] = estimate_entry_match(direction, price, zone, candles, now)
    fresh["held_until"] = iso(held_until)
    scenarios = report.setdefault("scenarios", {})
    side = scenarios.setdefault(direction, {})
    previous = (saved.get("scenarios") or {}).get(direction) or {}
    for key in ("entry_zone", "stop", "targets", "entry_reference", "confirmation", "confirmation_detail", "confirmation_time", "trigger", "h4_zone", "refined_edge", "entry_basis", "entry_refined"):
        if key in previous:
            side[key] = previous[key]
    side["zone_status"] = status
    _sync_held_read(report, previous)


def _sync_held_read(report: dict, previous: dict) -> None:
    """The 30-minute hold keeps the published zone, so the chart lines have to name that zone."""
    read = report.get("chart_read") or {}
    zone = previous.get("entry_zone") or {}
    if zone.get("low") is None or zone.get("high") is None:
        return
    labels = {
        "h4_demand": "H4 demand",
        "h4_supply": "H4 supply",
        "h4_fvg": "H4 fair-value gap",
        "h4_discount": "H4 discount array",
        "h4_premium": "H4 premium array",
        "support_cluster": "M15 swing cluster",
        "resistance_cluster": "M15 swing cluster",
    }
    name = labels.get(previous.get("entry_basis") or "", "Held entry zone")
    location = f"{name} {zone['low']:,.2f}-{zone['high']:,.2f}"
    if previous.get("entry_refined"):
        location += ", refined on the 15-minute chart"
    fresh = read.get("location") or ""
    marker = "Price is "
    if marker in fresh:
        tail = fresh[fresh.index(marker):]
        location = f"{location}. {tail if tail.endswith('.') else tail + '.'}"
    read["location"] = location
    if not (report.get("recommendation") or {}).get("htf_conflict") and previous.get("confirmation_detail"):
        read["confirmation"] = previous["confirmation_detail"]
    report["chart_read"] = read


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


def _apply_model_gate(report: dict) -> None:
    vote = (report.get("models") or {}).get("vote")
    recommendation = report["recommendation"]
    report["model_plan"] = _model_plan(report, vote)
    if not vote or not vote.get("strong"):
        recommendation["counter_evidence"].append(
            "The trained models did not clear the quality bar, so they do not add a second plan."
        )
    else:
        direction = recommendation["direction"]
        model_direction = vote["direction"]
        if direction in ("bullish", "bearish") and model_direction != direction:
            if recommendation["state"] in {"BUY_SCENARIO", "SELL_SCENARIO"}:
                recommendation["state"] = "WAIT"
                recommendation["state_reason"] = (
                    "Models that cleared the quality bar disagree with the 1-hour direction, so the scenario stays on wait."
                )
            recommendation["counter_evidence"].append(report["models"]["statement"])
        elif direction == model_direction:
            recommendation["supporting_evidence"].append(report["models"]["statement"])
    report["signal"] = _signal(report, vote)


def _signal(report: dict, vote: dict | None) -> dict:
    """One 15-minute card. Active when H1 and the M15 trigger are ready, unless a strong model vote disagrees."""
    recommendation = report["recommendation"]
    direction = recommendation.get("direction")
    h1 = ((report.get("timeframes") or {}).get("H1") or {}).get("bias")
    strong = bool(vote and vote.get("strong"))
    agrees = strong and vote.get("direction") == direction
    status = recommendation.get("zone_status")
    inside = status == "inside"
    near = status in {"inside", "approaching"}
    ratio = recommendation.get("reward_ratio")
    published = ratio is not None and ratio >= 2 and recommendation.get("state") in {"BUY_SCENARIO", "SELL_SCENARIO"}
    late = status == "extended" and published
    active = published and near and not inside and (not strong or agrees)
    targets = [item for item in recommendation.get("targets") or [] if item.get("available")]
    tp1 = next((item for item in targets if item["name"] == "TP1"), None)
    tp2 = next((item for item in targets if item["name"] == "TP2"), None)
    if late:
        engines = "The 15-minute trigger already happened and price has left the entry zone. This is late, not a new order."
    elif active and inside and agrees:
        engines = "Rules and models agree. Price is inside the entry zone."
    elif active and inside:
        engines = "Price is inside the entry zone. Rules only, because no model cleared the quality bar."
    elif active:
        engines = "Price is outside the entry zone. The current price is not the entry."
    elif strong and vote and vote.get("direction") != direction:
        engines = "Models disagree with the 1-hour bias, so this is not a trade."
    elif recommendation.get("htf_conflict"):
        engines = "No trade. Daily or 4-hour bias opposes the 1-hour direction."
    else:
        engines = recommendation.get("state_reason") or "No trade. The 1-hour bias and the 15-minute trigger are not both ready."
    show_levels = active or late
    return {
        "active": active,
        "late": late,
        "side": ("BUY" if direction == "bullish" else "SELL") if active else "WAIT",
        "h1_bias": h1,
        "entry_zone": recommendation.get("entry_zone") if show_levels else None,
        "stop": recommendation.get("stop_reference") if show_levels else None,
        "tp1": tp1 if show_levels else None,
        "tp2": tp2 if show_levels else None,
        "engines": engines,
        "reason": recommendation.get("state_reason"),
        "entry_match": recommendation.get("entry_match"),
        "valid_minutes": 30,
    }


def _model_plan(report: dict, vote: dict | None) -> dict:
    """Models choose a direction. Prices stay on the structural scenario for that direction."""
    if not vote or not vote.get("strong"):
        return {
            "available": False,
            "direction": None,
            "entry_zone": None,
            "entry_reference": None,
            "stop_reference": None,
            "targets": [],
            "trigger": None,
            "reason": (report.get("models") or {}).get("statement")
            or "The model vote is not strong enough to publish a plan.",
        }
    direction = vote["direction"]
    scenario = (report.get("scenarios") or {}).get(direction) or {}
    zone = scenario.get("entry_zone")
    return {
        "available": bool(zone),
        "direction": direction,
        "eligible": vote.get("eligible"),
        "agreement": (report.get("models") or {}).get("agreement"),
        "weight": vote.get("weight"),
        "entry_zone": zone,
        "entry_reference": scenario.get("entry_reference"),
        "stop_reference": scenario.get("stop"),
        "targets": scenario.get("targets") or [],
        "trigger": scenario.get("trigger"),
        "reason": (
            "The models choose only the direction. Entry, stop, and targets are the structural levels "
            "for that direction, not a price the models forecast."
        ),
    }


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
