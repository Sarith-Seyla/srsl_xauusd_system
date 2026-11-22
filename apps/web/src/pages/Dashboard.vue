<template>
  <section v-if="!report" class="card empty">
    <p>No saved analysis yet. Run one to calculate the current XAUUSD scenarios.</p>
  </section>
  <section v-else class="grid" style="gap: 14px">
    <div class="grid four">
      <article class="card">
        <p class="muted">Last</p>
        <p class="price">{{ px(report.quote.last) }}</p>
        <p :class="changeClass">{{ signed(report.quote.daily_change) }} ({{ report.quote.daily_change_pct ?? "—" }}%)</p>
        <p class="muted">{{ report.quote.provider }} · {{ report.quote.symbol }}</p>
      </article>
      <article class="card">
        <p class="muted">State</p>
        <p><span class="pill" :class="pill">{{ report.recommendation.state.replaceAll("_", " ") }}</span></p>
        <p>{{ report.recommendation.direction }} · {{ report.regime.label }}</p>
        <p class="muted">{{ report.session.label }}</p>
      </article>
      <article class="card">
        <p class="muted">Confluence score</p>
        <p class="price">{{ report.recommendation.score }}</p>
        <div class="bar"><span :style="{ width: report.recommendation.score + '%' }"></span></div>
        <p class="muted">{{ report.recommendation.score_label }}</p>
      </article>
      <article class="card">
        <p class="muted">Freshness</p>
        <p>{{ report.data_status }}</p>
        <p class="muted">Quote {{ ict(report.quote.timestamp) }}</p>
        <p class="muted">Spread {{ report.quote.spread == null ? "unavailable" : px(report.quote.spread) }}</p>
      </article>
    </div>

    <div class="grid two">
      <article class="card">
        <h2>Primary scenario</h2>
        <p>{{ report.recommendation.state_reason }}</p>
        <div class="row"><span>Entry zone</span><strong>{{ zone }}</strong></div>
        <div class="row"><span>Stop reference</span><strong>{{ px(report.recommendation.stop_reference) }}</strong></div>
        <div v-for="target in report.recommendation.targets" :key="target.name" class="row">
          <span>{{ target.name }}</span>
          <strong>{{ px(target.price) }} · {{ target.risk_reward == null ? "n/a" : "1:" + target.risk_reward }}</strong>
        </div>
        <p class="muted">{{ report.recommendation.trigger }}</p>
      </article>
      <article class="card">
        <h2>Summary</h2>
        <p>{{ report.summary }}</p>
        <p class="muted">Explanation source: {{ report.explanation_source || "template" }}</p>
      </article>
    </div>

    <article class="card">
      <h2>Timeframes</h2>
      <table>
        <thead>
          <tr><th>TF</th><th>Bias</th><th>Structure</th><th>RSI</th><th>ADX</th><th>ATR</th><th>Close</th></tr>
        </thead>
        <tbody>
          <tr v-for="name in frames" :key="name">
            <td>{{ name }}</td>
            <td>{{ view(name)?.bias }}</td>
            <td>{{ view(name)?.structure }}</td>
            <td>{{ view(name)?.indicators.rsi14 ?? "—" }}</td>
            <td>{{ view(name)?.indicators.adx14 ?? "—" }}</td>
            <td>{{ view(name)?.indicators.atr14 ?? "—" }}</td>
            <td>{{ px(view(name)?.indicators.close) }}</td>
          </tr>
        </tbody>
      </table>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { ict, px, signed } from "../format";
import { useMarket } from "../stores/market";

const market = useMarket();
const report = computed(() => market.report);
const frames = ["D1", "H4", "H1", "M15", "M5"];
const view = (name: string) => report.value?.timeframes[name];
const zone = computed(() => {
  const entry = report.value?.recommendation.entry_zone;
  if (!entry) return "—";
  return `${px(entry.low)} – ${px(entry.high)}`;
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
