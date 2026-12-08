<template>
  <div ref="host" class="chart"></div>
</template>

<script setup lang="ts">
import { createChart, type IChartApi, type IPriceLine, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { Candle } from "../types";

const props = defineProps<{
  candles: Candle[];
  lines?: { price: number; title: string; color: string }[];
  markers?: { time: number; text: string; color: string; position: "aboveBar" | "belowBar" }[];
}>();

const host = ref<HTMLElement | null>(null);
let chart: IChartApi | null = null;
let series: ISeriesApi<"Candlestick"> | null = null;
let priceLines: IPriceLine[] = [];

function render() {
  if (!series) return;
  series.setData(
    props.candles.map((candle) => ({
      time: candle.time as UTCTimestamp,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
    })),
  );
  for (const line of priceLines) series.removePriceLine(line);
  priceLines = (props.lines || []).map((line) =>
    series!.createPriceLine({
      price: line.price,
      title: line.title,
      color: line.color,
      lineWidth: 1,
      lineStyle: 2,
      axisLabelVisible: true,
    }),
  );
  const times = new Set(props.candles.map((candle) => candle.time));
  const guidePrices = (props.lines || []).map((line) => line.price).filter((price) => Number.isFinite(price));
  series.applyOptions({
    autoscaleInfoProvider: (original) => {
      const base = original();
      if (!guidePrices.length) return base;
      const low = Math.min(...guidePrices);
      const high = Math.max(...guidePrices);
      if (!base?.priceRange) return { priceRange: { minValue: low, maxValue: high } };
      return {
        priceRange: {
          minValue: Math.min(base.priceRange.minValue, low),
          maxValue: Math.max(base.priceRange.maxValue, high),
        },
      };
    },
  });
  series.setMarkers(
    (props.markers || [])
      .filter((marker) => times.has(marker.time))
      .map((marker) => ({
        time: marker.time as UTCTimestamp,
        position: marker.position,
        color: marker.color,
        shape: marker.position === "aboveBar" ? "arrowDown" : "arrowUp",
        text: marker.text,
      })),
  );
}

onMounted(() => {
  if (!host.value) return;
  chart = createChart(host.value, {
    layout: { background: { color: "#1c1a16" }, textColor: "#f3efe4" },
    grid: { vertLines: { color: "#2c281f" }, horzLines: { color: "#2c281f" } },
    rightPriceScale: { borderColor: "#3a3428" },
    timeScale: { borderColor: "#3a3428", timeVisible: true },
    crosshair: { mode: 0 },
    autoSize: true,
  });
  series = chart.addCandlestickSeries({
    upColor: "#7dcea0",
    downColor: "#e07a6a",
    borderVisible: false,
    wickUpColor: "#7dcea0",
    wickDownColor: "#e07a6a",
  });
  render();
});

watch(() => [props.candles, props.lines, props.markers], render, { deep: true });
onBeforeUnmount(() => chart?.remove());
</script>
