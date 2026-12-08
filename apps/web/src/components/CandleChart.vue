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
  livePrice?: number | null;
}>();

const host = ref<HTMLElement | null>(null);
let chart: IChartApi | null = null;
let series: ISeriesApi<"Candlestick"> | null = null;
let priceLines: IPriceLine[] = [];
let painted = "";
let guideKey = "";
const view = { following: true };
const guides = { prices: [] as number[] };

function bars() {
  return props.candles
    .filter((candle) => Number.isFinite(candle.time))
    .map((candle) => ({
      time: candle.time as UTCTimestamp,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
    }));
}

function paintCandles() {
  if (!series) return;
  const data = bars();
  if (!data.length) {
    series.setData([]);
    painted = "";
    return;
  }
  const key = `${data[0].time}:${data.length}:${data[data.length - 1].time}`;
  if (painted === key) {
    series.update(data[data.length - 1]);
  } else {
    series.setData(data);
  }
  painted = key;
}

function paintGuides() {
  if (!series) return;
  const nextKey = JSON.stringify(props.lines || []) + JSON.stringify(props.markers || []);
  guides.prices = (props.lines || []).map((line) => line.price).filter((price) => Number.isFinite(price));
  if (nextKey === guideKey) return;
  guideKey = nextKey;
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

function livePrice() {
  if (props.livePrice != null && Number.isFinite(props.livePrice)) return props.livePrice;
  const last = props.candles[props.candles.length - 1];
  return last?.close;
}

function priceLeftPane(price: number) {
  if (!series || !host.value) return false;
  const height = host.value.clientHeight;
  if (height < 20) return false;
  const top = series.coordinateToPrice(0);
  const bottom = series.coordinateToPrice(height);
  if (top == null || bottom == null) return false;
  const high = Math.max(top, bottom);
  const low = Math.min(top, bottom);
  return price > high || price < low;
}

function follow() {
  if (!chart) return;
  const price = livePrice();
  if (!view.following && price != null && priceLeftPane(price)) view.following = true;
  if (!view.following) return;
  chart.priceScale("right").applyOptions({ autoScale: true });
  chart.timeScale().scrollToRealTime();
}

function render() {
  paintCandles();
  paintGuides();
  follow();
}

function rememberGesture(event: Event) {
  if (event.type === "dblclick") {
    view.following = true;
    follow();
    return;
  }
  view.following = false;
}

let dragOrigin = 0;
function onPointerDown(event: PointerEvent) {
  dragOrigin = event.clientX + event.clientY;
}
function onPointerMove(event: PointerEvent) {
  if (event.buttons === 0) return;
  if (Math.abs(event.clientX + event.clientY - dragOrigin) > 6) view.following = false;
}

onMounted(() => {
  if (!host.value) return;
  chart = createChart(host.value, {
    layout: { background: { color: "#1c1a16" }, textColor: "#f3efe4" },
    grid: { vertLines: { color: "#2c281f" }, horzLines: { color: "#2c281f" } },
    rightPriceScale: { borderColor: "#3a3428", autoScale: true },
    timeScale: { borderColor: "#3a3428", timeVisible: true, shiftVisibleRangeOnNewBar: false },
    crosshair: { mode: 0 },
    autoSize: true,
  });
  series = chart.addCandlestickSeries({
    upColor: "#7dcea0",
    downColor: "#e07a6a",
    borderVisible: false,
    wickUpColor: "#7dcea0",
    wickDownColor: "#e07a6a",
    priceLineVisible: true,
    lastValueVisible: true,
    autoscaleInfoProvider: (original) => {
      const base = original();
      if (!view.following || !guides.prices.length) return base;
      const low = Math.min(...guides.prices);
      const high = Math.max(...guides.prices);
      const live = livePrice();
      const minValue = Math.min(low, live ?? low);
      const maxValue = Math.max(high, live ?? high);
      if (!base?.priceRange) return { priceRange: { minValue, maxValue } };
      return {
        priceRange: {
          minValue: Math.min(base.priceRange.minValue, minValue),
          maxValue: Math.max(base.priceRange.maxValue, maxValue),
        },
      };
    },
  });
  host.value.addEventListener("wheel", rememberGesture, { passive: true });
  host.value.addEventListener("dblclick", rememberGesture);
  host.value.addEventListener("pointerdown", onPointerDown);
  host.value.addEventListener("pointermove", onPointerMove);
  render();
});

watch(() => [props.candles, props.lines, props.markers, props.livePrice], render, { deep: true });
onBeforeUnmount(() => {
  host.value?.removeEventListener("wheel", rememberGesture);
  host.value?.removeEventListener("dblclick", rememberGesture);
  host.value?.removeEventListener("pointerdown", onPointerDown);
  host.value?.removeEventListener("pointermove", onPointerMove);
  chart?.remove();
});
</script>
