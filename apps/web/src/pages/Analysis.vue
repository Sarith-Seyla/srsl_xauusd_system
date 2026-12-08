<template>
  <section v-if="!report" class="card empty">Run an analysis to open the full report.</section>
  <section v-else class="grid" style="gap: 14px">
    <article class="card">
      <h2>Score components</h2>
      <div v-for="item in report.recommendation.components" :key="item.key" class="row">
        <span>{{ item.label }} · {{ item.score }}/{{ item.weight }}</span>
        <span class="muted">{{ item.evidence }}</span>
      </div>
      <p class="muted">{{ report.recommendation.disclaimer }}</p>
    </article>
    <div class="grid two">
      <article class="card">
        <h2>Bullish scenario</h2>
        <ScenarioBlock :scenario="report.scenarios.bullish" />
      </article>
      <article class="card">
        <h2>Bearish scenario</h2>
        <ScenarioBlock :scenario="report.scenarios.bearish" />
      </article>
    </div>
    <article class="card">
      <h2>Neutral</h2>
      <p>{{ report.scenarios.neutral.conditions }}</p>
      <h2>Evidence</h2>
      <ul><li v-for="item in report.recommendation.supporting_evidence" :key="item">{{ item }}</li></ul>
      <h2>Counter-evidence</h2>
      <ul><li v-for="item in report.recommendation.counter_evidence" :key="item">{{ item }}</li></ul>
      <h2>Uncertainty</h2>
      <p>{{ report.recommendation.uncertainty }}</p>
    </article>
    <article class="card">
      <h2>Levels and candidates</h2>
      <table>
        <thead><tr><th>Label</th><th>Price</th><th>Quality</th><th>Method</th></tr></thead>
        <tbody>
          <tr v-for="(level, index) in report.levels" :key="index">
            <td>{{ level.label || level.type }}</td>
            <td>{{ level.price != null ? px(level.price) : range(level) }}</td>
            <td>{{ level.quality || "rule" }}</td>
            <td class="muted">{{ level.method }}</td>
          </tr>
        </tbody>
      </table>
    </article>
    <article class="card">
      <p class="muted">Snapshot {{ report.snapshot_id }} · {{ ict(report.timestamp) }}</p>
      <a v-if="report.snapshot_id" class="ghost" :href="`/api/v1/analysis/${report.snapshot_id}/export`" target="_blank">Export text</a>
      <a v-if="report.snapshot_id" class="ghost" :href="`/api/v1/analysis/${report.snapshot_id}/export?format=html`" target="_blank">Printable HTML</a>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, defineComponent, h } from "vue";
import { ict, px } from "../format";
import { useMarket } from "../stores/market";
import type { Scenario } from "../types";

const market = useMarket();
const report = computed(() => market.report);
const range = (level: { price_low?: number; price_high?: number }) =>
  level.price_low != null ? `${px(level.price_low)} – ${px(level.price_high)}` : "—";

const ScenarioBlock = defineComponent({
  props: { scenario: { type: Object, required: true } },
  setup(props) {
    return () => {
      const scenario = props.scenario as Scenario;
      const zone = scenario.entry_zone ? `${px(scenario.entry_zone.low)} – ${px(scenario.entry_zone.high)}` : "—";
      return h("div", [
        h("div", { class: "row" }, [h("span", "Zone"), h("strong", zone)]),
        h("div", { class: "row" }, [h("span", "Stop"), h("strong", px(scenario.stop))]),
        h("p", (scenario.targets || []).filter((item) => item.price != null).map((item) => `${item.name} ${px(item.price)}`).join(" · ") || "No targets"),
        h("p", scenario.trigger || ""),
        h("p", { class: "muted" }, scenario.confirmation_detail || ""),
        h("p", { class: "muted" }, scenario.invalidation || ""),
      ]);
    };
  },
});
</script>
