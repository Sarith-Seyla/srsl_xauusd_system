<template>
  <section class="grid" style="gap: 14px">
    <article class="card">
      <div class="split">
        <button v-for="item in frames" :key="item" :class="item === timeframe ? 'primary' : 'ghost'" @click="timeframe = item">
          {{ item }}
        </button>
      </div>
      <p v-if="error" class="banner error">{{ error }}</p>
      <p class="muted">{{ symbol }} · {{ source }}<template v-if="liveBid != null"> · bid {{ px(liveBid) }}</template></p>
      <template v-if="timeframe !== 'S1'">
        <p v-for="(line, index) in lesson" :key="'h4-' + index" class="muted">{{ line }}</p>
        <p v-for="(line, index) in shortLesson" :key="'short-' + index" class="muted">{{ line }}</p>
      </template>
      <CandleChart :candles="candles" :lines="lines" :markers="markers" :live-price="liveBid" />
    </article>
    <div class="grid four">
      <article v-for="item in reads" :key="item.label" class="card">
        <p class="muted">{{ item.label }}</p>
        <p>{{ item.text }}</p>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ict, px } from "../format";
import { request } from "../api";
import CandleChart from "../components/CandleChart.vue";
import { useMarket } from "../stores/market";
import type { Candle } from "../types";

const frames = ["D1", "H4", "H1", "M15", "M5", "M1", "S1"];
const timeframe = ref("H1");
const candles = ref<Candle[]>([]);
const source = ref("");
const symbol = ref("");
const error = ref("");
const market = useMarket();

const report = computed(() => market.report);
const liveBid = computed(() => market.tick?.bid ?? market.tick?.last ?? report.value?.quote.bid ?? report.value?.quote.last ?? null);
const barSeconds: Record<string, number> = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400, D1: 86400 };
const brief = (text?: string) => (text ? text.split(". ")[0].replace(/\.$/, "") : "—");
const reads = computed(() => {
  const read = report.value?.chart_read;
  return [
    { label: "Pattern · H1 trend", text: brief(read?.pattern) },
    { label: "Location · H4 zone", text: brief(read?.location) },
    { label: "Volume · M15", text: brief(read?.volume) },
    { label: "Confirmation · M15", text: brief(read?.confirmation) },
  ];
});
const study = computed(() => {
  const current = report.value;
  if (!current) return null;
  const side = current.recommendation.direction;
  if (side === "bearish") return current.scenarios.bearish;
  if (side === "bullish") return current.scenarios.bullish;
  return null;
});
const trading = computed(() => {
  const side = report.value?.signal?.side;
  return side === "BUY" || side === "SELL";
});
const zoneNames: Record<string, string> = {
  h4_demand: "4-hour demand",
  h4_supply: "4-hour supply",
  h4_fvg: "4-hour fair value gap",
};

const levelNames: Record<string, string> = {
  bullish_order_block: "4-hour demand",
  bearish_order_block: "4-hour supply",
  bullish_fvg: "4-hour fair value gap",
  bearish_fvg: "4-hour fair value gap",
};

const layer = computed(() => {
  const current = report.value;
  const plan = study.value;
  const chosen = plan?.h4_zone || (plan?.entry_basis ? plan.entry_zone : null);
  if (chosen && plan?.entry_basis) {
    return {
      name: zoneNames[plan.entry_basis] || "4-hour zone",
      low: chosen.low,
      high: chosen.high,
      edge: plan.refined_edge ?? null,
      published: true,
    };
  }
  if (!current) return null;
  const bullish = current.recommendation.direction !== "bearish";
  const kinds = bullish
    ? ["bullish_order_block", "bullish_fvg"]
    : ["bearish_order_block", "bearish_fvg"];
  const last = current.quote.last;
  const candidates = (current.levels || []).filter((level) => {
    if (level.timeframe !== "H4" || level.price_low == null || level.price_high == null) return false;
    if (!kinds.includes(level.type || "")) return false;
    const low = Math.min(level.price_low, level.price_high);
    const high = Math.max(level.price_low, level.price_high);
    return bullish ? high <= last || (low <= last && last <= high) : low >= last || (low <= last && last <= high);
  });
  if (!candidates.length) return null;
  const nearest = candidates.reduce((best, level) => {
    const low = Math.min(level.price_low || 0, level.price_high || 0);
    const high = Math.max(level.price_low || 0, level.price_high || 0);
    const gap = last < low ? low - last : last > high ? last - high : 0;
    return gap < best.gap ? { level, gap, low, high } : best;
  }, { level: candidates[0], gap: Number.POSITIVE_INFINITY, low: 0, high: 0 });
  return {
    name: levelNames[nearest.level.type || ""] || "4-hour zone",
    low: nearest.low,
    high: nearest.high,
    edge: null as number | null,
    published: false,
  };
});

const lesson = computed(() => {
  const zone = layer.value;
  const plan = study.value;
  if (!zone) return ["No 4-hour demand, supply, or fair value gap on this report."];
  const last = market.tick?.last ?? report.value?.quote.last;
  const place = last == null
    ? "Price position is unavailable"
    : last < zone.low
      ? "Price is below this zone"
      : last > zone.high
        ? "Price is above this zone"
        : "Price is inside this zone";
  const lines = [`${zone.name} ${px(zone.low)}–${px(zone.high)}`];
  if (!zone.published) lines.push("Not close enough to publish an entry.");
  if (zone.edge != null) lines.push(`15-minute edge ${px(zone.edge)}`);
  lines.push(place);
  if (plan?.confirmation && plan.confirmation_time) {
    lines.push(`15-minute reclaim: closed back out ${ict(new Date(plan.confirmation_time * 1000).toISOString())}`);
  } else {
    lines.push("15-minute reclaim: not yet");
  }
  const ratio = report.value?.recommendation.reward_ratio;
  if (ratio != null && ratio < 2) lines.push(`Plan hidden: reward is 1:${ratio.toFixed(2)}, under 1:2.`);
  return lines;
});

const shortLesson = computed(() => {
  if (!["M15", "M5", "M1"].includes(timeframe.value)) return [];
  const trade = report.value?.short_trade;
  if (!trade) return [];
  if (!trade.zone || !trade.name) return [trade.hide_reason || "No nearby 15-minute demand, supply, or fair value gap."];
  const place = trade.place === "above" ? "Price is above this 15-minute zone" : trade.place === "below" ? "Price is below this 15-minute zone" : "Price is inside this 15-minute zone";
  const lines = [`${trade.name} ${px(trade.zone.low)}–${px(trade.zone.high)}`, place];
  if (trade.reclaim && trade.reclaim_time) {
    lines.push(`M5 reclaim: closed back out ${ict(new Date(trade.reclaim_time * 1000).toISOString())}`);
  } else {
    lines.push("M5 reclaim: not yet");
  }
  if (timeframe.value === "M1") lines.push("1-minute chart shows the approach. The zone is the 15-minute location.");
  if (trade.hide_reason) lines.push(trade.hide_reason);
  const demand = trade.demand;
  if (demand?.zone && (demand.zone.low !== trade.zone.low || demand.zone.high !== trade.zone.high)) {
    const where = demand.place === "above" ? "Price is above this demand" : demand.place === "inside" ? "Price is inside this demand" : "Price is below this demand";
    lines.push(`M15 demand ${px(demand.zone.low)}–${px(demand.zone.high)}`);
    lines.push(where);
    if (demand.reclaim && demand.reclaim_time) {
      lines.push(`M5 reclaim: closed back above the demand ${ict(new Date(demand.reclaim_time * 1000).toISOString())}`);
    } else {
      lines.push("M5 reclaim: not yet");
    }
    if (demand.hide_reason) lines.push(demand.hide_reason);
  }
  return lines;
});

const lines = computed(() => {
  if (timeframe.value === "S1") return [];
  const rows: { price: number; title: string; color: string }[] = [];
  const showHigher = !["M5", "M1"].includes(timeframe.value);
  const zone = layer.value;
  if (showHigher && zone) {
    rows.push(
      { price: zone.low, title: `${zone.name} low`, color: "#e2b657" },
      { price: zone.high, title: `${zone.name} high`, color: "#e2b657" },
    );
    if (zone.edge != null && zone.edge !== zone.low && zone.edge !== zone.high) {
      rows.push({ price: zone.edge, title: "15-minute edge", color: "#f3efe4" });
    }
  }
  const trade = report.value?.short_trade;
  const shortFrames = ["M15", "M5", "M1"];
  if (trade?.zone && shortFrames.includes(timeframe.value)) {
    const color = trade.direction === "bearish" ? "#e07a6a" : "#7dcea0";
    rows.push(
      { price: trade.zone.low, title: `${trade.name} low`, color },
      { price: trade.zone.high, title: `${trade.name} high`, color },
    );
    if ((trade.signal === "BUY" || trade.signal === "SELL") && trade.stop != null) {
      rows.push({ price: trade.stop, title: "Stop", color: "#e07a6a" });
      for (const target of trade.targets || []) {
        if (target.price && (target.name === "TP1" || target.name === "TP2")) {
          rows.push({ price: target.price, title: target.name, color: "#8fb8d6" });
        }
      }
    }
    const demand = trade.demand;
    if (demand?.zone && (demand.zone.low !== trade.zone.low || demand.zone.high !== trade.zone.high)) {
      rows.push(
        { price: demand.zone.low, title: "M15 demand low", color: "#7dcea0" },
        { price: demand.zone.high, title: "M15 demand high", color: "#7dcea0" },
      );
      if (demand.signal === "BUY" && demand.stop != null) {
        rows.push({ price: demand.stop, title: "Stop", color: "#e07a6a" });
        for (const target of demand.targets || []) {
          if (target.price && (target.name === "TP1" || target.name === "TP2")) {
            rows.push({ price: target.price, title: target.name, color: "#8fb8d6" });
          }
        }
      }
    }
  }
  if (showHigher && trading.value) {
    const plan = study.value;
    if (plan?.stop) rows.push({ price: plan.stop, title: "Stop", color: "#e07a6a" });
    for (const target of plan?.targets || []) {
      if (target.price && (target.name === "TP1" || target.name === "TP2")) {
        rows.push({ price: target.price, title: target.name, color: "#8fb8d6" });
      }
    }
  }
  return rows;
});

const markers = computed(() => {
  if (timeframe.value === "S1") return [];
  const marks: { time: number; text: string; color: string; position: "aboveBar" | "belowBar" }[] = [];
  const plan = study.value;
  if (plan?.confirmation && plan.confirmation_time && !["M5", "M1"].includes(timeframe.value)) {
    const bearish = plan.direction === "bearish";
    marks.push({
      time: plan.confirmation_time,
      text: "Reclaim",
      color: "#e2b657",
      position: bearish ? "aboveBar" : "belowBar",
    });
  }
  const trade = report.value?.short_trade;
  if (trade?.reclaim && trade.reclaim_time && ["M5", "M1", "M15"].includes(timeframe.value)) {
    const bearish = trade.direction === "bearish";
    marks.push({
      time: trade.reclaim_time,
      text: timeframe.value === "M1" ? "Trigger" : "M5 reclaim",
      color: "#f3efe4",
      position: bearish ? "aboveBar" : "belowBar",
    });
  }
  const demand = trade?.demand;
  if (demand?.reclaim && demand.reclaim_time && demand.reclaim_time !== trade?.reclaim_time && ["M5", "M1", "M15"].includes(timeframe.value)) {
    marks.push({
      time: demand.reclaim_time,
      text: "M5 reclaim",
      color: "#7dcea0",
      position: "belowBar",
    });
  }
  return marks;
});

async function load() {
  error.value = "";
  if (timeframe.value === "S1") {
    await market.pullTick();
    candles.value = market.tick?.seconds || [];
    source.value = market.tick ? "1-second bid" : "";
    symbol.value = market.tick?.symbol || "";
    if (!candles.value.length) error.value = "No 1-second bars yet. Keep MetaTrader open.";
    return;
  }
  try {
    const body = await request<{ candles: Candle[]; source: string; symbol: string | null }>(
      `/api/v1/market/xauusd/candles?timeframe=${timeframe.value}&limit=400`,
    );
    candles.value = body.candles;
    source.value = body.source;
    symbol.value = body.symbol || "";
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : "Chart data is unavailable.";
  }
}

onMounted(load);
watch(timeframe, load);
watch(() => market.report?.timestamp, () => {
  if (timeframe.value !== "S1") load();
});
function applyLiveBid() {
  const tick = market.tick;
  if (!tick) return;
  const bid = tick.bid ?? tick.last;
  if (timeframe.value === "S1") {
    candles.value = tick.seconds || [];
    source.value = "1-second bid";
    symbol.value = tick.symbol;
    return;
  }
  const step = barSeconds[timeframe.value];
  if (!step || bid == null || !candles.value.length) return;
  const tickSec = Math.floor(Date.parse(tick.timestamp) / 1000);
  if (!Number.isFinite(tickSec)) return;
  const next = candles.value.slice();
  const last = next[next.length - 1];
  if (tickSec < last.time) return;
  if (tickSec < last.time + step) {
    next[next.length - 1] = {
      ...last,
      high: Math.max(last.high, bid),
      low: Math.min(last.low, bid),
      close: bid,
    };
  } else {
    const open = tickSec - ((tickSec - last.time) % step);
    next.push({ time: open, open: bid, high: bid, low: bid, close: bid });
  }
  candles.value = next;
}
watch(() => market.tick?.timestamp, applyLiveBid);
</script>
