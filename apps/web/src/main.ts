import { createApp } from "vue";
import { createRouter, createWebHistory } from "vue-router";
import App from "./App.vue";
import { pinia } from "./stores/market";
import "./styles.css";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", component: () => import("./pages/Dashboard.vue") },
    { path: "/analysis", component: () => import("./pages/Analysis.vue") },
    { path: "/chart", component: () => import("./pages/ChartLab.vue") },
    { path: "/news", component: () => import("./pages/News.vue") },
    { path: "/history", component: () => import("./pages/History.vue") },
    { path: "/alerts", component: () => import("./pages/Alerts.vue") },
    { path: "/settings", component: () => import("./pages/Settings.vue") },
    { path: "/health", component: () => import("./pages/Health.vue") },
  ],
});

createApp(App).use(pinia).use(router).mount("#app");
