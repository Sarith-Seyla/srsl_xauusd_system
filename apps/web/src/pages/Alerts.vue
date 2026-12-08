<template>
  <section class="grid two">
    <article class="card">
      <h2>Notifications</h2>
      <p v-if="!items.length" class="muted">No alerts stored yet. Qualified setups are recorded after an analysis run.</p>
      <article v-for="item in items" :key="item.id" class="row">
        <div>
          <strong>{{ item.lifecycle.replaceAll("_", " ") }}</strong>
          <div class="muted">{{ ict(item.created_at) }} · {{ item.status }} · {{ item.delivery }}</div>
        </div>
        <span>{{ item.score ?? "—" }}</span>
      </article>
      <pre v-if="items[0]?.text" class="card">{{ items[0].text }}</pre>
    </article>
    <article class="card">
      <h2>Watch a price zone</h2>
      <form class="grid" @submit.prevent="addZone">
        <label>Low <input v-model.number="low" type="number" step="0.01" required /></label>
        <label>High <input v-model.number="high" type="number" step="0.01" required /></label>
        <label>Label <input v-model="label" type="text" /></label>
        <button class="primary" type="submit">Save zone</button>
      </form>
      <p v-if="message" class="muted">{{ message }}</p>
      <p v-if="zones.length" class="muted">Watching {{ zones.map((zone) => `${zone.label || "Zone"} ${zone.low}–${zone.high}`).join(", ") }}.</p>
      <button class="ghost" @click="testTelegram">Send Telegram test</button>
      <p class="muted">A test message contains no prices and no setup.</p>
    </article>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { request } from "../api";
import { ict } from "../format";

const items = ref<{ id: number; lifecycle: string; created_at: string; status: string; delivery: string; score: number | null; text?: string }[]>([]);
const low = ref<number | null>(null);
const high = ref<number | null>(null);
const label = ref("Watch");
const message = ref("");
const zones = ref<{ low: number; high: number; label?: string }[]>([]);

async function load() {
  const [alerts, settings] = await Promise.all([
    request<{ items: typeof items.value }>("/api/v1/alerts"),
    request<{ preferences?: { price_zones?: { low: number; high: number; label?: string }[] } }>("/api/v1/settings"),
  ]);
  items.value = alerts.items;
  zones.value = settings.preferences?.price_zones || [];
}

async function addZone() {
  if (low.value == null || high.value == null) return;
  await request("/api/v1/alerts", { method: "POST", body: JSON.stringify({ low: low.value, high: high.value, label: label.value }) });
  message.value = "Zone saved. The next analysis checks whether price is inside it.";
  await load();
}

async function testTelegram() {
  const result = await request<{ status: string; detail: string }>("/api/v1/alerts/test", { method: "POST" });
  message.value = `${result.status}: ${result.detail}`;
}

onMounted(load);
</script>
