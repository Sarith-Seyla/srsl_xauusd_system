CREATE TABLE IF NOT EXISTS user_preferences (
    id INTEGER PRIMARY KEY,
    data JSON NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_snapshots (
    id VARCHAR(36) PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    data_status VARCHAR(32) NOT NULL,
    feature_version VARCHAR(64) NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    input_fingerprint VARCHAR(64) NOT NULL,
    bias VARCHAR(16) NOT NULL,
    regime VARCHAR(32) NOT NULL,
    score INTEGER NOT NULL,
    state VARCHAR(32) NOT NULL,
    report JSON NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id SERIAL PRIMARY KEY,
    setup_id VARCHAR(120) NOT NULL,
    lifecycle VARCHAR(40) NOT NULL,
    dedupe_key VARCHAR(160) NOT NULL UNIQUE,
    status VARCHAR(32) NOT NULL,
    direction VARCHAR(16) NOT NULL DEFAULT '',
    score INTEGER,
    delivery TEXT NOT NULL DEFAULT '',
    payload JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS market_candles (
    id SERIAL PRIMARY KEY,
    instrument VARCHAR(16) NOT NULL DEFAULT 'XAUUSD',
    timeframe VARCHAR(8) NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    open DOUBLE PRECISION NOT NULL,
    high DOUBLE PRECISION NOT NULL,
    low DOUBLE PRECISION NOT NULL,
    close DOUBLE PRECISION NOT NULL,
    volume DOUBLE PRECISION,
    source VARCHAR(64) NOT NULL DEFAULT '',
    UNIQUE (instrument, timeframe, timestamp)
);
