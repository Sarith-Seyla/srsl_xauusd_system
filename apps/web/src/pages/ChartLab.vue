<template>
  <section class="card">
    <div class="split">
      <button v-for="item in frames" :key="item" :class="item === timeframe ? 'primary' : 'ghost'" @click="timeframe = item">
        {{ item }}
      </button>
    </div>
    <p v-if="error" class="banner error">{{ error }}</p>
    <p class="muted">{{ symbol }} · {{ source }}</p>
    <CandleChart :candles="candles" :lines="lines" />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { request } from "../api";
import CandleChart from "../components/CandleChart.vue";
import { useMarket } from "../stores/market";
import type { Candle } from "../types";

const frames = ["D1", "H4", "H1", "M15", "M5"];
const timeframe = ref("H1");
const candles = ref<Candle[]>([]);
const source = ref("");
const symbol = ref("");
const error = ref("");
const market = useMarket();

const lines = computed(() => {
  const report = market.report;
  if (!report) return [];
  const recommendation = report.recommendation;
  const rows = [];
  if (recommendation.entry_reference) rows.push({ price: recommendation.entry_reference, title: "Entry", color: "#e2b657" });
  if (recommendation.stop_reference) rows.push({ price: recommendation.stop_reference, title: "Stop", color: "#e07a6a" });
  for (const target of recommendation.targets) {
    if (target.price) rows.push({ price: target.price, title: target.name, color: "#8fb8d6" });
  }
  return rows;
});

async function load() {
  error.value = "";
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
</script>
