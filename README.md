# XAUUSD AI Market Analyst

Information-only analyst for XAUUSD. It calculates levels from market data, writes an explainable scenario, and can notify you. It does not place orders or connect to a broker.

The setup score is a confluence checklist, not a probability of profit.

## Run locally

```powershell
cd D:\Xauusd_project
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
# Optional, only for the offline logistic-regression experiment:
# pip install -e ".[research]"
Copy-Item .env.example .env
uvicorn apps.api.app.main:app --reload
```

In a second terminal:

```powershell
cd D:\Xauusd_project\apps\web
npm install
npm run dev
```

Open http://localhost:5173. The API is http://localhost:8000.

The default database is SQLite at `data/analyst.db`. Docker Compose switches that to PostgreSQL.

```powershell
docker compose up --build
```

The dashboard is then on http://localhost:8080.

## Data

`MARKET_PROVIDER=mt5` reads the bid from a local MetaTrader 5 terminal. Install the extra with `pip install -e ".[mt5]"`, open the desktop terminal, and log in to the same account as the phone. `MT5_SYMBOL` must be the exact name in Market Watch. The connected terminal uses `XAUUSD`. The app requests quotes and candles only. It does not send orders or read the account balance.

`MARKET_PROVIDER=yahoo` reads Yahoo Finance. `XAUUSD=X` is requested first. If that symbol is missing, the feed falls back to `GC=F` (COMEX gold futures) and the report says so. Those prices are the source's prices, not a broker quote.

`MARKET_PROVIDER=mock` generates a labeled synthetic series for offline development. It is not a market.

`MARKET_PROVIDER=twelvedata` needs `TWELVEDATA_API_KEY`.

Leave `NEWS_RSS_URL` empty until you have a feed you are allowed to use. The app will say news is unavailable instead of writing headlines.

## Optional LLM and Telegram

Set `LLM_API_KEY` to let a model rewrite the summary. The rewrite is kept only when every large number in it already exists in the calculated report. Otherwise the deterministic summary is shown.

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` to deliver alerts. Tokens stay in `.env`.

Set `API_KEY` to require the `X-API-Key` header on `/api` routes.

## Tests

```powershell
pytest
```

## What the live report uses

Indicators, structure, sessions, scenarios, and the score are deterministic rules. The model catalog lists XGBoost, sequence models, and forecasters as research candidates. They do not vote on a live report until a walk-forward model is promoted. The training harness in `ml/training` is for experiments only.
