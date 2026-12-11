<template>
  <section class="grid two" v-if="health">
    <article class="card">
      <h2>Services</h2>
      <div class="row"><span>Database</span><strong>{{ health.database_ok ? "connected" : "error" }}</strong></div>
      <div class="row"><span>Saved analyses</span><strong>{{ health.snapshots }}</strong></div>
      <div class="row"><span>Scheduler</span><strong>{{ health.scheduler ? `every ${health.interval_seconds}s` : "off" }}</strong></div>
      <div class="row"><span>Provider</span><strong>{{ health.market_provider }}</strong></div>
      <div class="row"><span>Last fetch</span><strong>{{ stamp(health.status.last_fetch) }}</strong></div>
      <div class="row"><span>Last analysis</span><strong>{{ stamp(health.status.last_success) }}</strong></div>
      <div class="row"><span>Last state</span><strong>{{ health.status.last_state || "—" }} / {{ health.status.last_score ?? "—" }}</strong></div>
      <div class="row"><span>XAUUSD 5-session</span><strong>{{ health.status.clean_model_score ?? "—" }} · {{ health.status.clean_model_close ?? "—" }}</strong></div>
      <div class="row"><span>Calendar</span><strong>{{ health.status.calendar_status || "—" }}</strong></div>
      <div class="row"><span>News</span><strong>{{ health.status.news_status || "—" }}</strong></div>
      <p v-if="health.status.last_error" class="down">{{ health.status.last_error }}</p>
    </article>
    <article class="card">
      <h2>Model catalog</h2>
      <p>{{ models.statement }}</p>
      <table>
        <thead><tr><th>Model</th><th>Status</th><th>Call</th><th>Test accuracy</th><th>Note</th></tr></thead>
        <tbody>
          <tr v-for="item in models.models || []" :key="item.id">
            <td>{{ item.id }}</td>
            <td>{{ item.status }}</td>
            <td>{{ item.direction || "—" }}</td>
            <td>{{ item.balanced_accuracy ?? "—" }}</td>
            <td class="muted">{{ item.note }}</td>
          </tr>
        </tbody>
      </table>
    </article>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { request } from "../api";
import { ict } from "../format";

const health = ref<{
  database_ok?: boolean;
  snapshots?: number;
  scheduler?: boolean;
  interval_seconds?: number;
  market_provider?: string;
  status?: { last_fetch?: string | null; last_success?: string | null; last_state?: string | null; last_score?: number | null; clean_model_score?: number | null; clean_model_close?: number | null; clean_model_session?: string | null; calendar_status?: string | null; news_status?: string | null; last_error?: string | null };
} | null>(null);
function stamp(value?: string | null) {
  if (!value) return "—";
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? value : ict(value);
}
const models = ref<{ statement?: string; models?: { id: string; status: string; note: string }[] }>({});

onMounted(async () => {
  health.value = await request("/api/v1/system/health");
  models.value = await request("/api/v1/models");
});
</script>
