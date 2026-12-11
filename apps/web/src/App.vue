<template>
  <div class="shell">
    <aside class="rail">
      <div class="brand">
        <span>XAUUSD</span>
        <small>Market analyst</small>
      </div>
      <p class="rail-label">Desk sections</p>
      <nav>
        <RouterLink v-for="item in links" :key="item.to" :to="item.to">{{ item.label }}</RouterLink>
      </nav>
      <p class="aside-note">Analysis only. No orders. No broker connection.</p>
    </aside>
    <div class="workspace">
      <div class="main">
        <header class="top">
          <nav class="view-pills" aria-label="Main views">
            <RouterLink v-for="item in links" :key="item.to" :to="item.to" class="view-pill">{{ item.short }}</RouterLink>
          </nav>
          <button class="primary" :disabled="market.loading" @click="market.run()">
            {{ market.loading ? "Calculating…" : "Run analysis" }}
          </button>
        </header>
        <div class="page-head">
          <div>
            <p class="eyebrow">Asia/Phnom_Penh · ICT</p>
            <h1>{{ title }}</h1>
          </div>
        </div>
        <p v-if="market.error" class="banner error">{{ market.error }}</p>
        <p class="banner">Analysis only. You place any order yourself.</p>
        <RouterView v-slot="{ Component }">
          <Transition name="page" mode="out-in">
            <component :is="Component" />
          </Transition>
        </RouterView>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted } from "vue";
import { useRoute } from "vue-router";
import { useMarket } from "./stores/market";

const market = useMarket();
const route = useRoute();
const links = [
  { to: "/", label: "Desk", short: "Desk" },
  { to: "/analysis", label: "Detailed analysis", short: "Analysis" },
  { to: "/chart", label: "Chart lab", short: "Chart" },
  { to: "/news", label: "News and calendar", short: "News" },
  { to: "/history", label: "History", short: "History" },
  { to: "/alerts", label: "Alerts", short: "Alerts" },
  { to: "/settings", label: "Settings", short: "Settings" },
  { to: "/health", label: "System health", short: "Health" },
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
let timer = 0;
let ticks = 0;
onMounted(() => {
  market.loadLatest();
  market.pullTick();
  timer = window.setInterval(() => market.refresh(), 15000);
  ticks = window.setInterval(() => market.pullTick(), 1000);
});
onUnmounted(() => {
  window.clearInterval(timer);
  window.clearInterval(ticks);
});
</script>
