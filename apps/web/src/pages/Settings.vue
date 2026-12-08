<template>
  <section class="card" v-if="form">
    <h2>Alert preferences</h2>
    <p class="muted">Display timezone stays {{ meta.display_timezone }}. Provider: {{ meta.market_provider }}.</p>
    <form class="grid two" @submit.prevent="save">
      <label>Minimum score <input v-model.number="form.min_score" type="number" min="0" max="100" /></label>
      <label>Minimum TP2 reward/risk <input v-model.number="form.min_rr" type="number" min="0" step="0.1" /></label>
      <label>Session filter
        <select v-model="form.session_filter">
          <option value="all">All sessions</option>
          <option value="asian">Asian</option>
          <option value="london">London</option>
          <option value="new_york">New York</option>
          <option value="overlap">Overlap only</option>
        </select>
      </label>
      <label>News caution window (minutes) <input v-model.number="form.blackout_minutes" type="number" min="0" /></label>
      <label>Max Telegram alerts / day <input v-model.number="form.max_alerts_per_day" type="number" min="1" /></label>
      <label class="check"><input v-model="form.alert_setup_forming" type="checkbox" /> Notify when a setup is forming</label>
      <label class="check"><input v-model="form.alert_qualified" type="checkbox" /> Qualified setup</label>
      <label class="check"><input v-model="form.alert_entry_zone" type="checkbox" /> Entry zone reached</label>
      <label class="check"><input v-model="form.alert_confirmation" type="checkbox" /> Confirmation</label>
      <label class="check"><input v-model="form.alert_invalidated" type="checkbox" /> Invalidated</label>
      <label class="check"><input v-model="form.alert_news" type="checkbox" /> News caution</label>
      <button class="primary" type="submit">Save</button>
    </form>
    <p v-if="message" class="muted">{{ message }}</p>
    <p class="muted">{{ languageLine }} Telegram {{ meta.telegram_configured ? "is configured" : "is not configured" }}.</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { request } from "../api";

const form = ref<Record<string, string | number | boolean> | null>(null);
const meta = ref<{
  display_timezone: string;
  market_provider: string;
  llm_configured: boolean;
  telegram_configured: boolean;
  language_models?: { label: string; configured: boolean }[];
}>({ display_timezone: "Asia/Phnom_Penh", market_provider: "", llm_configured: false, telegram_configured: false });
const languageLine = computed(() => {
  const rows = meta.value.language_models || [];
  if (!rows.length) return meta.value.llm_configured ? "A language-model key is set." : "Language models are off until API keys are added in .env.";
  return rows.map((item) => `${item.label} ${item.configured ? "on" : "off"}`).join(" · ") + ".";
});
const message = ref("");

onMounted(async () => {
  const body = await request<{
    preferences: Record<string, string | number | boolean>;
    display_timezone: string;
    market_provider: string;
    llm_configured: boolean;
    telegram_configured: boolean;
    language_models?: { label: string; configured: boolean }[];
  }>("/api/v1/settings");
  form.value = body.preferences;
  meta.value = body;
});

async function save() {
  if (!form.value) return;
  const { price_zones: _zones, timezone: _zone, ...patch } = form.value;
  await request("/api/v1/settings", { method: "PATCH", body: JSON.stringify(patch) });
  message.value = "Preferences saved.";
}
</script>

<style scoped>
.check { display: flex; align-items: center; gap: 8px; }
</style>
