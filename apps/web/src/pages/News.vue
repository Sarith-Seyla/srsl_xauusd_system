<template>
  <section class="grid two">
    <article class="card">
      <h2>Calendar</h2>
      <p class="muted">{{ calendar.summary || "Run an analysis to load the calendar." }}</p>
      <p>Risk: {{ calendar.risk || "unknown" }} · {{ calendar.status }}</p>
      <table v-if="calendar.events?.length">
        <thead><tr><th>Event</th><th>When (ICT)</th><th>Impact</th><th>Actual / forecast / previous</th></tr></thead>
        <tbody>
          <tr v-for="event in calendar.events" :key="event.time + event.name">
            <td>{{ event.name }}</td>
            <td>{{ ict(event.time) }}<br><span class="muted">{{ countdown(event.countdown_minutes) }}</span></td>
            <td>{{ event.impact }}</td>
            <td>{{ event.actual || "—" }} / {{ event.forecast || "—" }} / {{ event.previous || "—" }}</td>
          </tr>
        </tbody>
      </table>
    </article>
    <article class="card">
      <h2>News</h2>
      <p v-if="!articles.length" class="muted">{{ news.note || "No feed is configured, so no headlines are shown." }}</p>
      <ul>
        <li v-for="article in articles" :key="article.url">
          <a :href="article.url" target="_blank" rel="noreferrer">{{ article.title }}</a>
          <div class="muted">{{ article.published }}</div>
        </li>
      </ul>
    </article>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { request } from "../api";
import { ict } from "../format";
import type { CalendarEvent } from "../types";

const calendar = ref<{ summary?: string; risk?: string; status?: string; events?: CalendarEvent[] }>({});
const news = ref<{ note?: string; articles?: { title: string; url: string; published?: string }[] }>({});
const articles = ref<{ title: string; url: string; published?: string }[]>([]);

function countdown(minutes?: number) {
  if (minutes === undefined || minutes === null) return "";
  if (minutes >= 0) return `in ${minutes} min`;
  return `${Math.abs(minutes)} min ago`;
}

onMounted(async () => {
  calendar.value = await request("/api/v1/calendar");
  news.value = await request("/api/v1/news");
  articles.value = news.value.articles || [];
});
</script>
