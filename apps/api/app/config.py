from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./data/analyst.db"
    market_provider: str = "yahoo"
    yahoo_symbol: str = "XAUUSD=X"
    yahoo_fallback_symbol: str = "GC=F"
    mt5_symbol: str = "XAUUSD"
    mt5_terminal_path: str = ""
    mt5_server_utc_offset_hours: float = 0
    twelvedata_api_key: str = ""
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_openai_api_key: str = ""
    llm_openai_model: str = ""
    llm_anthropic_api_key: str = ""
    llm_anthropic_model: str = "claude-sonnet-4-5"
    llm_gemini_api_key: str = ""
    llm_gemini_model: str = "gemini-3.5-flash"
    llm_xai_api_key: str = ""
    llm_xai_model: str = "grok-3-mini"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    api_key: str = ""
    enable_scheduler: bool = True
    analysis_interval_seconds: int = 60
    display_timezone: str = "Asia/Phnom_Penh"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080"
    news_rss_url: str = ""
    calendar_url: str = "https://showmytrades.com/api/public/calendar/v1?currency=USD&impact=high,medium,low&days=7"
    # Score only. The file is read and never refit. It does not place orders.
    clean_model_path: str = "D:/XAUUSD Model/xauusd-clean/artifacts/model.joblib"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


def get_settings() -> Settings:
    return Settings()
