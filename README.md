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

Indicators, structure, sessions, scenarios, and the confluence score are deterministic rules. The model catalog lists XGBoost, sequence models, and forecasters as research candidates. They do not vote on a live report until a walk-forward model is promoted. The training harness in `ml/training` is for experiments only.

## Five-session score

The dashboard shows one extra number beside the confluence score. It uses the saved model at `D:\XAUUSD Model\xauusd-clean\artifacts\model.joblib` (`model`, `scaler`, `feature_names`). That file was trained on GC=F and is not refit. The features are built from the same daily bars the desk already shows, which is MetaTrader XAUUSD when `MARKET_PROVIDER=mt5`. The row is scaled before `predict`. A score of 1 means the model expects that series' close five sessions ahead to be higher. A score of 0 means it does not.

The card states this in one line: trained on GC=F, and the number is analysis, not a promise of profit. The scored close is the latest finished daily bar, so it matches that series rather than a separate futures quote. A bar that is still open is left out. The holdout on 22 Sep 2021–10 Dec 2026 was +22% after 2 bps versus buy-and-hold +108%. The score does not change the scenario. Reading MetaTrader here is the same quote-and-candle feed the desk already uses. No order is sent.

Loading the file needs scikit-learn and xgboost (`pip install -e ".[research]"` already includes them). The desktop terminal has to be open and logged in, the same way the desk requires.

Print the latest score without starting the server:

```powershell
cd D:\Xauusd_project
python -m ml.clean_score
```

The same score is stored on each analysis as `clean_model`, written in the analysis log next to the confluence score, and included in the text export. `CLEAN_MODEL_PATH` overrides the model file.
