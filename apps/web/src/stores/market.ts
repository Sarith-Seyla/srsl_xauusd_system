import { createPinia, defineStore } from "pinia";
import { latest, request } from "../api";
import type { Candle, Report } from "../types";

export interface LiveTick {
  symbol: string;
  provider: string;
  last: number;
  bid: number;
  ask: number | null;
  spread: number | null;
  timestamp: string;
  seconds: Candle[];
}

export const pinia = createPinia();

export const useMarket = defineStore("market", {
  state: () => ({
    report: null as Report | null,
    tick: null as LiveTick | null,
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
    async refresh() {
      if (this.loading) return;
      try {
        const report = await latest();
        if (!report) return;
        if (!this.report || String(report.timestamp) > String(this.report.timestamp)) this.report = report;
      } catch {
        // Keep the report already on screen when a background refresh fails.
      }
    },
    async pullTick() {
      try {
        this.tick = await request<LiveTick>("/api/v1/market/xauusd/tick");
      } catch {
        // Keep the last second if this poll misses.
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
