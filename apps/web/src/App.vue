<template>
  <div class="shell">
    <aside>
      <div class="brand">
        <span>XAUUSD</span>
        <small>Market analyst</small>
      </div>
      <nav>
        <RouterLink v-for="item in links" :key="item.to" :to="item.to">{{ item.label }}</RouterLink>
      </nav>
      <p class="aside-note">Analysis only. No orders. No broker connection.</p>
    </aside>
    <div class="main">
      <header class="top">
        <div>
          <p class="eyebrow">Asia/Phnom_Penh · ICT</p>
          <h1>{{ title }}</h1>
        </div>
        <button class="primary" :disabled="market.loading" @click="market.run()">
          {{ market.loading ? "Calculating…" : "Run analysis" }}
        </button>
      </header>
      <p v-if="market.error" class="banner error">{{ market.error }}</p>
      <p class="banner">{{ market.report?.disclaimer || "Levels are hypothetical. You decide whether to trade them." }}</p>
      <RouterView />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";
import { useMarket } from "./stores/market";

const market = useMarket();
const route = useRoute();
const links = [
  { to: "/", label: "Dashboard" },
  { to: "/analysis", label: "Detailed analysis" },
  { to: "/chart", label: "Chart lab" },
  { to: "/news", label: "News & calendar" },
  { to: "/history", label: "History" },
  { to: "/alerts", label: "Alerts" },
  { to: "/settings", label: "Settings" },
  { to: "/health", label: "System health" },
];
const titles: Record<string, string> = {
  "/": "Desk",
  "/analysis": "Detailed analysis",
  "/chart": "Chart lab",
  "/news": "News and calendar",
  "/history": "Analysis history",
  "/alerts": "Alerts",
  "/settings": "Settings",
  "/health": "System health",
};
const title = computed(() => titles[route.path] || "XAUUSD");
onMounted(() => market.loadLatest());
</script>
