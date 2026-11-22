export interface Target {
  name: string;
  price: number | null;
  rationale: string;
  risk_reward: number | null;
  available: boolean;
  method?: string;
}

export interface Scenario {
  direction?: string;
  entry_zone?: { low: number; high: number } | null;
  entry_reference?: number | null;
  stop?: number | null;
  stop_rationale?: string;
  targets?: Target[];
  trigger?: string;
  confirmation?: boolean;
  confirmation_detail?: string;
  invalidation?: string;
  zone_status?: string;
  distance_from_price?: number | null;
  entry_basis?: string | null;
}

export interface Report {
  instrument: string;
  timestamp: string;
  display_timezone?: string;
  data_status: string;
  data_notes?: string[];
  data_issues?: string[];
  sources?: { name?: string; symbol?: string; url?: string; note?: string; timeframe?: string }[];
  quote: {
    last: number;
    bid: number | null;
    ask: number | null;
    spread: number | null;
    daily_change: number | null;
    daily_change_pct: number | null;
    timestamp: string;
    provider: string;
    symbol: string;
  };
  session: {
    label: string;
    active: string[];
    overlap: boolean;
    sessions?: { id: string; label: string; active: boolean; timezone: string; window_start: string; window_end: string; high?: number | null; low?: number | null }[];
  };
  regime: { label: string; evidence?: string[] };
  timeframes: Record<string, {
    bias: string;
    strength: string;
    structure: string;
    evidence: string[];
    indicators: Record<string, number | null>;
  }>;
  levels: { type?: string; price?: number | null; price_low?: number; price_high?: number; label?: string; method?: string; quality?: string; timeframe?: string }[];
  macro: { status?: string; summary?: string; risk?: string; events?: CalendarEvent[]; sources?: { name?: string; url?: string }[] };
  scenarios: { bullish: Scenario; bearish: Scenario; neutral: { conditions?: string } };
  recommendation: {
    state: string;
    state_reason: string;
    direction: string;
    score: number;
    score_label: string;
    components: { key: string; label: string; weight: number; score: number; evidence: string }[];
    disclaimer: string;
    entry_zone: { low: number; high: number } | null;
    entry_reference: number | null;
    stop_reference: number | null;
    stop_rationale: string;
    targets: Target[];
    risk_reward: { target: string; ratio: number | null }[];
    confirmation: string[];
    supporting_evidence: string[];
    counter_evidence: string[];
    invalidation: string[];
    uncertainty: string;
    trigger: string;
  };
  alternative: Scenario;
  assumptions?: string[];
  summary: string;
  disclaimer: string;
  explanation_source?: string;
  snapshot_id: string | null;
  news?: { status: string; articles?: { title: string; url: string; published?: string }[]; note?: string };
  versions?: Record<string, string>;
  warnings?: string[];
}

export interface CalendarEvent {
  name: string;
  currency: string;
  impact: string;
  time: string;
  forecast?: string | null;
  previous?: string | null;
  actual?: string | null;
  countdown_minutes?: number;
  source?: string;
  url?: string;
}

export interface HistoryItem {
  id: string;
  created_at: string;
  data_status: string;
  bias: string;
  regime: string;
  score: number;
  state: string;
  price: number | null;
  symbol?: string;
  provider?: string;
}

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
}
