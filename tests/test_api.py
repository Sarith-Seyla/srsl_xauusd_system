from fastapi.testclient import TestClient

from apps.api.app.config import Settings
from apps.api.app.main import create_app


def _client(tmp_path) -> TestClient:
    settings = Settings(
        database_url="sqlite:///" + (tmp_path / "analyst.db").as_posix(),
        market_provider="mock",
        enable_scheduler=False,
        calendar_url="",
        news_rss_url="",
        llm_api_key="",
        telegram_bot_token="",
        telegram_chat_id="",
        api_key="test-key",
    )
    return TestClient(create_app(settings))


def test_api_analysis_cycle_and_safety(tmp_path):
    with _client(tmp_path) as client:
        denied = client.get("/api/v1/system/health")
        assert denied.status_code == 401
        headers = {"X-API-Key": "test-key"}
        health = client.get("/api/v1/system/health", headers=headers)
        assert health.status_code == 200
        assert health.json()["database_ok"] is True
        missing = client.get("/api/v1/analysis/latest", headers=headers)
        assert missing.status_code == 404
        created = client.post("/api/v1/analysis/run", headers=headers)
        assert created.status_code == 200, created.text
        report = created.json()
        assert report["instrument"] == "XAUUSD"
        assert report["snapshot_id"]
        recommendation = report["recommendation"]
        assert recommendation["score"] == sum(item["score"] for item in recommendation["components"])
        if report["data_status"] != "valid":
            assert recommendation["state"] == "NO_CLEAR_SETUP"
        assert "model_plan" in report
        if report["model_plan"]["available"]:
            assert report["model_plan"]["direction"] in {"bullish", "bearish"}
            assert report["model_plan"]["entry_zone"]["low"] <= report["model_plan"]["entry_zone"]["high"]
        latest = client.get("/api/v1/analysis/latest", headers=headers)
        assert latest.status_code == 200
        history = client.get("/api/v1/analysis/history", headers=headers)
        assert history.json()["items"][0]["id"] == report["snapshot_id"]
        exported = client.get(f"/api/v1/analysis/{report['snapshot_id']}/export", headers=headers)
        assert exported.status_code == 200
        assert "XAUUSD AI MARKET ANALYSIS" in exported.text
        clean = report["clean_model"]
        assert clean["places_orders"] is False
        assert clean["affects_scenario"] is False
        assert clean["score"] in (0, 1, None)
        assert "5-session score" in exported.text
        assert clean["trained_on"] == "GC=F"
        assert "not a promise of profit" in clean["card_line"]
        assert clean["symbol"] == "XAUUSD-MOCK"
        candles = client.get("/api/v1/market/xauusd/candles?timeframe=H1&limit=50", headers=headers)
        assert candles.status_code == 200
        assert len(candles.json()["candles"]) == 50
        paths = client.get("/openapi.json").json()["paths"]
        joined = " ".join(paths)
        assert "/api/v1/analysis/run" in paths
        assert "order" not in joined
        assert "broker" not in joined
        assert "execute" not in joined
