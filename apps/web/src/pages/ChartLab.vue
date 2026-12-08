<template>
  <section class="grid" style="gap: 14px">
    <article class="card">
      <div class="split">
        <button v-for="item in frames" :key="item" :class="item === timeframe ? 'primary' : 'ghost'" @click="timeframe = item">
          {{ item }}
        </button>
      </div>
      <p v-if="error" class="banner error">{{ error }}</p>
      <p class="muted">{{ symbol }} · {{ source }}</p>
      <p class="muted">{{ entryMatch }}</p>
      <CandleChart :candles="candles" :lines="lines" :markers="markers" />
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
import { ict } from "../format";
import { request } from "../api";
import CandleChart from "../components/CandleChart.vue";
import { useMarket } from "../stores/market";
import type { Candle } from "../types";

const frames = ["D1", "H4", "H1", "M15", "M5", "S1"];
const timeframe = ref("H1");
const candles = ref<Candle[]>([]);
const source = ref("");
const symbol = ref("");
const error = ref("");
const market = useMarket();

const report = computed(() => market.report);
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
const scenario = computed(() => {
  const current = report.value;
  if (!current?.recommendation.entry_zone) return null;
  const side = current.recommendation.direction;
  if (side === "bearish") return current.scenarios.bearish;
  if (side === "bullish") return current.scenarios.bullish;
  return null;
});

const lines = computed(() => {
  const plan = scenario.value;
  if (!plan?.entry_zone) return [];
  const rows = [
    { price: plan.entry_zone.low, title: "Zone low", color: "#e2b657" },
    { price: plan.entry_zone.high, title: "Zone high", color: "#e2b657" },
  ];
  if (plan.stop) rows.push({ price: plan.stop, title: "Stop", color: "#e07a6a" });
  for (const target of plan.targets || []) {
    if (target.price && (target.name === "TP1" || target.name === "TP2")) {
      rows.push({ price: target.price, title: target.name, color: "#8fb8d6" });
    }
  }
  return rows;
});

const markers = computed(() => {
  const plan = scenario.value;
  if (!plan?.confirmation || !plan.confirmation_time) return [];
  const bearish = plan.direction === "bearish";
  return [{
    time: plan.confirmation_time,
    text: bearish ? "Sell" : "Buy",
    color: bearish ? "#e07a6a" : "#7dcea0",
    position: bearish ? "aboveBar" as const : "belowBar" as const,
  }];
});

const entryMatch = computed(() => {
  const match = market.report?.recommendation.entry_match;
  if (match?.status === "inside") return "In the zone";
  if (match?.status === "estimated" && match.eta) return ict(match.eta);
  return "No entry time";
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
watch(() => market.tick?.timestamp, () => {
  if (timeframe.value === "S1" && market.tick) {
    candles.value = market.tick.seconds;
    source.value = "1-second bid";
    symbol.value = market.tick.symbol;
  }
});
</script>
