<template>
  <span class="tick" role="img" :aria-label="label">
    <svg viewBox="0 0 24 24">
      <circle class="ring" cx="12" cy="12" r="9" />
      <path class="mark" d="M7 12.5l3 3.2 7-7.4" />
    </svg>
  </span>
</template>

<script setup lang="ts">
defineProps<{ label?: string }>();
</script>

<style scoped>
.tick {
  display: inline-flex;
  width: 18px;
  height: 18px;
  margin-left: 8px;
  vertical-align: -4px;
  color: var(--up);
  animation: pop 0.55s cubic-bezier(0.2, 1.6, 0.4, 1) both, glow 1.2s 0.4s ease-out;
}
svg { width: 100%; height: 100%; overflow: visible; }
.ring, .mark {
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.ring {
  stroke-width: 1.6;
  stroke-dasharray: 58;
  stroke-dashoffset: 58;
  animation: draw 0.4s ease forwards;
}
.mark {
  stroke-width: 2.6;
  stroke-dasharray: 18;
  stroke-dashoffset: 18;
  animation: draw 0.32s 0.22s ease forwards;
}
@keyframes pop {
  0% { transform: scale(0.2) rotate(-12deg); opacity: 0; }
  60% { transform: scale(1.18) rotate(4deg); opacity: 1; }
  100% { transform: scale(1) rotate(0deg); }
}
@keyframes draw {
  to { stroke-dashoffset: 0; }
}
@keyframes glow {
  0% { filter: drop-shadow(0 0 0 transparent); }
  35% { filter: drop-shadow(0 0 6px var(--up)); }
  100% { filter: drop-shadow(0 0 0 transparent); }
}
@media (prefers-reduced-motion: reduce) {
  .tick, .ring, .mark { animation: none; stroke-dashoffset: 0; }
}
</style>
