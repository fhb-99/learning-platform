<script setup lang="ts">
const paths = {
  book: 'M12 6C9 4 6 4 2 5v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1Zm0 0v14 M17 4.4v7l2-1.6 2 1.6V5',
  practice: 'M14 4H5a2 2 0 0 0-2 2v13a1 1 0 0 0 1 1h13a2 2 0 0 0 2-2v-7 M9 15l1-4 9-9 3 3-9 9z',
  review: 'M4 10a8 8 0 1 1 2 8 M4 4v6h6 M12 8v5l3 2',
  history: 'M6 3h13v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z M8 3v18 M11.5 8H16 M11.5 12H15',
  summary: 'M3 20h18 M6 16V9 M12 16V4 M18 16v-5',
  export: 'M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4',
  admin: 'm3 7 9-4 9 4-9 4z M3 12l9 4 9-4 M3 17l9 4 9-4',
  more: 'M4 12h.5 M12 12h.5 M20 12h.5',
  close: 'm6 6 12 12 M6 18 18 6',
  down: 'm6 9 6 6 6-6',
  refresh: 'M4 5v5h5 M20 19v-5h-5 M4.3 10a8 8 0 0 1 15-2 M19.7 14a8 8 0 0 1-15 2',
  check: 'm4 12 5 5L20 6',
  back: 'm10 6-6 6 6 6 M4 12h16',
  show: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  hide: 'M3 3l18 18 M10 5.3a11 11 0 0 1 12 6.7 13 13 0 0 1-3.2 4 M6 6.5a14 14 0 0 0-4 5.5s4 7 10 7a10 10 0 0 0 4-.9 M9.9 9.9a3 3 0 0 0 4.2 4.2',
}
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"
    :stroke-width="name === 'more' ? 3 : 1.7" stroke-linecap="round" stroke-linejoin="round">
    <path :d="paths[name]" />
  </svg>
</template>
