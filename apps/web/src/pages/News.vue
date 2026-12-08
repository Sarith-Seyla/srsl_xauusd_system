<template>
  <section class="grid two">
    <article class="card">
      <h2>Forex calendar</h2>
      <p v-if="calendar.status !== 'available'" class="muted">{{ calendar.error || "The forex calendar feed failed, so no events are listed." }}</p>
      <p v-else-if="!today.length" class="muted">The feed returned no USD events for today in Asia/Bangkok.</p>
      <table v-if="calendar.events?.length">
        <thead><tr><th>Time (Asia/Bangkok)</th><th>Currency</th><th>Event</th><th>Impact</th><th>Actual / forecast / previous</th></tr></thead>
        <tbody>
          <tr v-for="event in calendar.events" :key="event.time + event.name">
            <td>{{ bangkok(event.time) }}<br><span class="muted">{{ countdown(event.countdown_minutes) }}</span></td>
            <td>{{ event.currency || "USD" }}</td>
            <td>{{ event.name }}</td>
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
import { computed, onMounted, ref } from "vue";
import { request } from "../api";
import type { CalendarEvent } from "../types";

const calendar = ref<{ summary?: string; risk?: string; status?: string; error?: string | null; events?: CalendarEvent[] }>({});
const news = ref<{ note?: string; articles?: { title: string; url: string; published?: string }[] }>({});
const articles = ref<{ title: string; url: string; published?: string }[]>([]);

function bangkok(value?: string) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Bangkok",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

const today = computed(() => {
  const events = calendar.value.events || [];
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Bangkok", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  return events.filter((event) => {
    const when = new Date(event.time);
    if (Number.isNaN(when.getTime())) return false;
    const local = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Bangkok", year: "numeric", month: "2-digit", day: "2-digit" }).format(when);
    return local === day;
  });
});

function countdown(minutes?: number) {
  if (minutes === undefined || minutes === null) return "";
  if (minutes >= 0) return `in ${minutes} min`;
  return `${Math.abs(minutes)} min ago`;
}

onMounted(async () => {
  try {
    calendar.value = await request("/api/v1/calendar");
    news.value = await request("/api/v1/news");
    articles.value = news.value.articles || [];
  } catch (reason) {
    news.value = { note: reason instanceof Error ? reason.message : "News and calendar could not be loaded." };
  }
});
</script>
