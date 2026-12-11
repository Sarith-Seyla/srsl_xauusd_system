<template>
  <section class="desk">
    <div class="desk-center grid">
    <section v-if="!report" class="card empty">
      <p>No saved analysis yet. Run one to calculate the current XAUUSD scenarios.</p>
    </section>
    <template v-else>
    <div class="desk-lead">
      <article class="card quote-card">
        <p class="kicker">Last</p>
        <p class="price" :class="priceFlash">{{ px(liveLast) }}</p>
        <p class="quote-change" :class="changeClass">{{ signed(report.quote.daily_change) }} ({{ report.quote.daily_change_pct ?? "—" }}%)</p>
        <p class="muted">{{ report.quote.provider }} · {{ report.quote.symbol }}</p>
      </article>
      <article v-if="report.signal" class="card signal" :class="pill">
        <p class="kicker">Signal {{ ict(report.timestamp) }}</p>
        <h2 class="signal-title">{{ headline }}</h2>
        <template v-if="levels">
          <div class="row"><span>Entry</span><strong>{{ zone }}</strong></div>
          <div class="row"><span>Stop</span><strong>{{ px(report.recommendation.stop_reference) }}</strong></div>
          <div v-for="target in liveTargets" :key="target.name" class="row">
            <span>{{ target.name }}</span>
            <strong>
              {{ px(target.price) }} · 1:{{ target.risk_reward }}
              <HitTick v-if="liveHit(target.price)" :label="target.name + ' hit'" />
            </strong>
          </div>
          <p v-if="report.recommendation.held_until" class="muted">Held until {{ ict(report.recommendation.held_until) }}</p>
        </template>
      </article>
    </div>
    <div class="desk-metrics">
      <article class="card metric-card">
        <p class="kicker">State</p>
        <p><span class="pill" :class="pill">{{ report.recommendation.state.replaceAll("_", " ") }}</span></p>
        <p>{{ report.recommendation.direction }} · {{ report.regime.label }}</p>
        <p class="muted">{{ report.recommendation.state_reason }}</p>
        <p class="muted">{{ report.session.label }}</p>
      </article>
      <article class="card metric-card">
        <p class="kicker">Confluence score</p>
        <p class="price">{{ report.recommendation.score }}</p>
        <div class="bar"><span :style="{ width: report.recommendation.score + '%' }"></span></div>
        <p class="muted">{{ report.recommendation.score_label }}</p>
      </article>
      <article class="card metric-card">
        <p class="kicker">{{ report.clean_model?.symbol || "XAUUSD" }} 5-session score</p>
        <p class="price">{{ cleanScore }}</p>
        <p>{{ cleanHeadline }}</p>
        <p class="muted">{{ cleanMeta }}</p>
        <p class="muted">{{ report.clean_model?.card_line || "Trained on GC=F. Analysis, not a promise of profit." }}</p>
        <p v-if="report.clean_model?.forming_note" class="muted">{{ report.clean_model.forming_note }}</p>
      </article>
      <article class="card metric-card">
        <p class="kicker">Freshness</p>
        <p>{{ report.data_status }}</p>
        <p class="muted"><span class="live-dot"></span>Quote {{ ict(liveStamp) }}</p>
        <p class="muted">Spread {{ liveSpread == null ? "unavailable" : px(liveSpread) }} · 1-second bid</p>
      </article>
    </div>

    <article v-if="report.track_record" class="card">
      <p class="kicker">Win rate · valid signals only</p>
      <p class="stat">{{ report.track_record.win_rate == null ? "—" : report.track_record.win_rate + "%" }}</p>
      <p class="muted">{{ dayLine }}</p>
      <p class="muted"><span class="chip win">Valid {{ report.track_record.valid }}</span> · <span class="chip loss">Invalid {{ report.track_record.invalid }}</span></p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Time</th><th>Side</th><th>Entry</th><th>SL</th>
              <th>TP1</th><th>TP2</th><th>TP3</th><th>Closed</th><th>Result</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in rows" :key="item.key + item.time">
              <td>{{ ict(item.time) }}</td>
              <td>{{ item.side }}</td>
              <td>{{ px(item.entry_low) }}–{{ px(item.entry_high) }}</td>
              <td>{{ levelText(item.stop, item.valid, item.sl_hit) }}</td>
              <td>{{ targetPrice(item, "TP1") }} <HitTick v-if="targetHit(item, 'TP1')" label="TP1 hit" /></td>
              <td>{{ targetPrice(item, "TP2") }} <HitTick v-if="targetHit(item, 'TP2')" label="TP2 hit" /></td>
              <td>{{ targetPrice(item, "TP3") }} <HitTick v-if="targetHit(item, 'TP3')" label="TP3 hit" /></td>
              <td>{{ closedText(item) }}</td>
              <td>{{ item.valid ? "Valid" : "Invalid" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>

    <article class="card">
      <div class="bias-row">
        <span v-for="name in frames" :key="name">{{ name }} {{ view(name)?.bias || "—" }}</span>
        <span>Models {{ report.model_plan?.available ? report.model_plan.direction : "off" }}</span>
      </div>
    </article>
    </template>
    </div>
    <aside class="reading">
      <article class="card">
        <p class="kicker">{{ cautious ? "Caution" : "This step" }}</p>
        <h2 class="step-title">{{ stepTitle }}</h2>
        <p>{{ stepBody }}</p>
      </article>
      <article class="card">
        <p class="kicker">Next</p>
        <p>{{ nextAction }}</p>
      </article>
      <article class="card">
        <p class="kicker">What this reading means</p>
        <ul class="check">
          <li v-for="item in checklist" :key="item">{{ item }}</li>
        </ul>
      </article>
    </aside>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import HitTick from "../components/HitTick.vue";
import { request } from "../api";
import { ict, px, signed } from "../format";
import { useMarket } from "../stores/market";
import type { Candle, Report } from "../types";

type Signal = NonNullable<Report["track_record"]>["signals"][number];

const market = useMarket();
const report = computed(() => market.report);
const bars = ref<Candle[]>([]);
const loadBars = async () => {
  try {
    const body = await request<{ candles: Candle[] }>("/api/v1/market/xauusd/candles?timeframe=M5&limit=1500");
    bars.value = body.candles || [];
  } catch {
    bars.value = [];
  }
};
onMounted(loadBars);
watch(() => report.value?.snapshot_id, loadBars);
const liveLast = computed(() => market.tick?.last ?? report.value?.quote.last);
const priceFlash = ref("");
let flashTimer = 0;
watch(liveLast, (next, prev) => {
  if (prev == null || next == null || next === prev) return;
  priceFlash.value = next > prev ? "flash-up" : "flash-down";
  window.clearTimeout(flashTimer);
  flashTimer = window.setTimeout(() => {
    priceFlash.value = "";
  }, 560);
});
const liveStamp = computed(() => market.tick?.timestamp || report.value?.quote.timestamp || "");
const liveSpread = computed(() => market.tick?.spread ?? report.value?.quote.spread);
const cleanScore = computed(() => (report.value?.clean_model?.available ? String(report.value.clean_model.score) : "—"));
const cleanHeadline = computed(() => {
  const row = report.value?.clean_model;
  if (!row?.available) return row?.label || "Five-session score on this series. Score only, no orders.";
  return row.expects_higher ? "Higher close five sessions ahead" : "Not a higher close five sessions ahead";
});
const cleanMeta = computed(() => {
  const row = report.value?.clean_model;
  if (!row?.available) return "Score only, no orders.";
  const close = row.close == null ? "" : ` · ${px(row.close)}`;
  return `${row.session || "—"}${close} · score only, no orders`;
});
const cautious = computed(() => {
  const state = report.value?.recommendation.state || "";
  return !report.value || report.value.data_status !== "valid" || state === "WAIT" || state === "EVENT_CAUTION" || state === "NO_CLEAR_SETUP";
});
const stepTitle = computed(() => report.value?.recommendation.state.replaceAll("_", " ") || "No reading yet");
const stepBody = computed(() => {
  const current = report.value;
  if (!current) return "Run an analysis to calculate the current XAUUSD reading.";
  if (current.data_status !== "valid") return "The feed is not valid, so this step is caution, not a trade.";
  return current.signal?.engines || current.recommendation.state_reason;
});
const nextAction = computed(() => {
  const current = report.value;
  if (!current) return "Run analysis.";
  if (current.signal?.side === "BUY" || current.signal?.side === "SELL") return current.signal.engines || current.recommendation.trigger;
  return current.recommendation.trigger || current.recommendation.state_reason;
});
const checklist = computed(() => {
  const current = report.value;
  if (!current) return ["Analysis only. No orders are sent."];
  const clean = current.clean_model;
  return [
    `Confluence ${current.recommendation.score}/100. ${current.recommendation.score_label}`,
    clean?.label || "The five-session score is not on this reading yet.",
    clean?.card_line || "Analysis, not a promise of profit.",
    `Direction ${current.recommendation.direction}. Data ${current.data_status}.`,
    current.recommendation.disclaimer,
    clean?.forming_note || "",
  ].filter(Boolean);
});
const frames = ["D1", "H4", "H1", "M15", "M5"];
const view = (name: string) => report.value?.timeframes[name];
const zone = computed(() => {
  const entry = report.value?.recommendation.entry_zone;
  if (!entry) return "—";
  return `${px(entry.low)} – ${px(entry.high)}`;
});
const entryMatch = computed(() => {
  liveStamp.value;
  const match = report.value?.recommendation.entry_match;
  if (match?.status === "inside") return "In the zone";
  if (match?.status === "estimated" && match.eta) return ict(match.eta);
  if (report.value?.signal?.late) return "Late";
  if (report.value?.signal?.side === "WAIT") return "Wait";
  return "Outside";
});
const levels = computed(() => Boolean(report.value?.recommendation.entry_zone));
const liveTargets = computed(() => (report.value?.recommendation.targets || []).filter((item) => item.available && item.price != null).slice(0, 3));
const withTargets = (item: Signal, candles: Candle[]): Signal => {
  if (item.targets?.length || !candles.length) return item;
  const start = Date.parse(item.time) / 1000;
  const sell = item.side === "SELL";
  const levels: [string, number | null | undefined][] = [
    ["tp1", item.tp1],
    ["tp2", item.tp2],
    ["tp3", item.tp3],
    ["stop", item.stop],
  ];
  const hit: Record<string, boolean> = {};
  let filled = false;
  let closed: number | null = null;
  for (const bar of candles) {
    if (bar.time < start) continue;
    if (!filled) {
      if (bar.low > item.entry_high || bar.high < item.entry_low) continue;
      filled = true;
    }
    for (const [name, price] of levels) {
      if (price == null || hit[name]) continue;
      if (name !== "stop" && (sell ? price >= item.entry_low : price <= item.entry_high)) continue;
      const reached = name === "stop" ? (sell ? bar.high >= price : bar.low <= price) : sell ? bar.low <= price : bar.high >= price;
      if (!reached) continue;
      hit[name] = true;
      if (closed == null) closed = bar.time;
    }
    if (hit.stop) break;
  }
  const targets = (["tp1", "tp2", "tp3"] as const)
    .filter((name) => item[name] != null)
    .map((name) => ({ name: name.toUpperCase(), price: item[name] ?? null, hit: Boolean(filled && hit[name]) }));
  return {
    ...item,
    targets,
    closed_at: item.closed_at || (filled && closed != null ? new Date(closed * 1000).toISOString() : null),
  };
};
const rows = computed(() => (report.value?.track_record?.signals || []).map((item) => withTargets(item, bars.value)));
const firstClose = computed(() => {
  const direction = report.value?.recommendation.direction;
  if (direction !== "bearish" && direction !== "bullish") return "";
  const sell = direction === "bearish";
  const started = Date.parse(report.value?.timestamp || "");
  const zone = report.value?.recommendation.entry_zone;
  const levels = [
    ...liveTargets.value.map((target) => ({ name: target.name, price: target.price as number, target: true })),
    { name: "Stop", price: report.value?.recommendation.stop_reference as number, target: false },
  ].filter((level) => level.price != null && (!level.target || !zone || (sell ? level.price < zone.low : level.price > zone.high)));
  const seen = [
    ...(market.tick?.seconds || []),
    ...bars.value,
    ...(liveLast.value == null ? [] : [{ time: Date.parse(liveStamp.value) / 1000 || Date.now() / 1000, low: liveLast.value, high: liveLast.value }]),
  ].sort((a, b) => a.time - b.time);
  for (const bar of seen) {
    if (!Number.isNaN(started) && bar.time * 1000 < started) continue;
    const hit = levels.filter((level) =>
      sell ? (level.target ? bar.low <= level.price : bar.high >= level.price) : level.target ? bar.high >= level.price : bar.low <= level.price,
    );
    if (!hit.length) continue;
    if (hit.some((level) => level.target) && hit.some((level) => !level.target)) return "Closed · same bar";
    return `Closed · ${hit[0].name}`;
  }
  return "";
});
const headline = computed(() => {
  if (firstClose.value) return firstClose.value;
  const side = report.value?.signal?.late ? "LATE" : report.value?.signal?.side || "WAIT";
  if (side === "WAIT") return `WAIT · ${report.value?.recommendation.state_reason || "No published entry"}`;
  return `${side} · ${entryMatch.value}`;
});
const liveHit = (price: number | null) => {
  const direction = report.value?.recommendation.direction;
  if (price == null || (direction !== "bearish" && direction !== "bullish")) return false;
  const sell = direction === "bearish";
  const started = Date.parse(report.value?.timestamp || "");
  const zone = report.value?.recommendation.entry_zone;
  if (zone && (sell ? price >= zone.low : price <= zone.high)) return false;
  const touched = (low: number, high: number) => (sell ? low <= price : high >= price);
  const last = liveLast.value;
  if (last != null && touched(last, last)) return true;
  const since = (bar: Candle) => Number.isNaN(started) || bar.time * 1000 >= started;
  if ((market.tick?.seconds || []).some((bar) => since(bar) && touched(bar.low, bar.high))) return true;
  return bars.value.some((bar) => since(bar) && touched(bar.low, bar.high));
};
const levelText = (price: number | null | undefined, valid: boolean, hit: boolean | null) => {
  if (price == null) return "—";
  if (!valid || hit == null) return px(price);
  return `${px(price)} · ${hit ? "Yes" : "No"}`;
};
const shownTarget = (item: Signal, name: string) => item.targets?.find((row) => row.name === name);
const targetPrice = (item: Signal, name: string) => {
  const target = shownTarget(item, name);
  return target?.price == null ? "—" : px(target.price);
};
const targetHit = (item: Signal, name: string) => Boolean(item.valid && shownTarget(item, name)?.hit);
const closedText = (item: { valid: boolean; result?: string; closed_at?: string | null; result_time?: string | null }) => {
  if (item.closed_at) return ict(item.closed_at);
  if (item.result_time && item.result && item.result !== "open" && item.result !== "missed") return ict(item.result_time);
  if (item.valid && item.result === "open") return "Open";
  return "—";
};
const dayLine = computed(() => {
  const days = report.value?.track_record?.per_day || [];
  if (!days.length) return "No signal yet";
  return days.map((item) => `${item.day} · ${item.count}`).join("  ·  ");
});
const changeClass = computed(() => ((report.value?.quote.daily_change || 0) >= 0 ? "up" : "down"));
const pill = computed(() => {
  const state = report.value?.recommendation.state || "";
  if (state.startsWith("BUY")) return "buy";
  if (state.startsWith("SELL")) return "sell";
  if (state === "EVENT_CAUTION") return "caution";
  return "wait";
});
</script>
