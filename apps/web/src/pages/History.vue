<template>
  <section class="card">
    <h2>Saved reports</h2>
    <p v-if="!items.length" class="muted">No saved reports yet.</p>
    <table>
      <thead>
        <tr><th>Compare</th><th>Time (ICT)</th><th>State</th><th>Bias</th><th>Score</th><th>Price</th><th>Data</th></tr>
      </thead>
      <tbody>
        <tr v-for="item in items" :key="item.id">
          <td><input type="checkbox" :checked="selected.includes(item.id)" @change="toggle(item.id)" /></td>
          <td><a :href="`/api/v1/analysis/${item.id}`" target="_blank">{{ ict(item.created_at) }}</a></td>
          <td>{{ item.state.replaceAll("_", " ") }}</td>
          <td>{{ item.bias }}</td>
          <td>{{ item.score }}</td>
          <td>{{ px(item.price) }}</td>
          <td>{{ item.data_status }}</td>
        </tr>
      </tbody>
    </table>
    <div v-if="compared.length === 2" class="grid two" style="margin-top: 16px">
      <article v-for="item in compared" :key="item.id" class="card">
        <h2>{{ item.state }}</h2>
        <p>{{ ict(item.created_at) }}</p>
        <p>Score {{ item.score }} · {{ item.bias }} · {{ item.regime }}</p>
        <p class="muted">{{ item.provider }} {{ item.symbol }} at {{ px(item.price) }}</p>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { request } from "../api";
import { ict, px } from "../format";
import type { HistoryItem } from "../types";

const items = ref<HistoryItem[]>([]);
const selected = ref<string[]>([]);
const compared = computed(() => items.value.filter((item) => selected.value.includes(item.id)));

function toggle(id: string) {
  if (selected.value.includes(id)) selected.value = selected.value.filter((item) => item !== id);
  else selected.value = [...selected.value, id].slice(-2);
}

onMounted(async () => {
  const body = await request<{ items: HistoryItem[] }>("/api/v1/analysis/history?limit=40");
  items.value = body.items;
});
</script>
