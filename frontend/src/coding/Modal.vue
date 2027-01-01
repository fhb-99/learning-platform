<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { X } from '@lucide/vue'
defineProps<{ title: string; wide?: boolean }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())
</script>

<template>
  <dialog ref="dialog" class="wb-modal" :class="{ wide }" :aria-label="title" @cancel.prevent="emit('close')">
    <header><h2>{{ title }}</h2><button class="wb-icon" aria-label="关闭" @click="emit('close')"><X /></button></header>
    <section><slot /></section>
    <footer v-if="$slots.actions"><slot name="actions" /></footer>
  </dialog>
</template>

<style scoped>
.wb-modal { padding: 0; width: min(490px, 94vw); max-width: 96vw; max-height: 88dvh; overflow: hidden; color: var(--wb-ink); background: white; border-radius: 16px; border: 1px solid var(--wb-line); box-shadow: 0 20px 90px #072e222b; }
.wb-modal[open] { display: flex; flex-direction: column; }
.wb-modal::backdrop { background: rgb(13 31 29 / 38%); }
.wb-modal.wide { width: min(840px, 94vw); }
header, footer { display: flex; align-items: center; padding: 13px 22px; gap: 10px; flex-wrap: wrap; }
header { justify-content: space-between; border-bottom: 1px solid var(--wb-line); }
h2 { font-size: 17px; margin: 0; }
footer { justify-content: flex-end; border-top: 1px solid var(--wb-line); }
section { padding: 19px 22px; line-height: 1.75; overflow: auto; overscroll-behavior: contain; overflow-wrap: anywhere; }
section :deep(p:first-child) { margin-top: 0; }
section :deep(p:last-child) { margin-bottom: 0; }
@media (max-width: 560px) { section, header, footer { padding: 13px; } }
</style>
