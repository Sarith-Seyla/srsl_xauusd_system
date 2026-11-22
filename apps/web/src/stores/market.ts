import { createPinia, defineStore } from "pinia";
import { latest, request } from "../api";
import type { Report } from "../types";

export const pinia = createPinia();

export const useMarket = defineStore("market", {
  state: () => ({
    report: null as Report | null,
    loading: false,
    error: "",
  }),
  actions: {
    async loadLatest() {
      this.error = "";
      try {
        this.report = await latest();
      } catch (error) {
        this.error = error instanceof Error ? error.message : "Could not load the analysis.";
      }
    },
    async run() {
      this.loading = true;
      this.error = "";
      try {
        this.report = await request<Report>("/api/v1/analysis/run", { method: "POST" });
      } catch (error) {
        this.error = error instanceof Error ? error.message : "Analysis failed.";
      } finally {
        this.loading = false;
      }
    },
  },
});
