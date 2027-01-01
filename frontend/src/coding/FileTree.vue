<script setup lang="ts">
import { computed } from 'vue'
import { FileCode2, FileText, FlaskConical, FolderOpen, LockKeyhole, PencilLine } from '@lucide/vue'
import { fileName, type Files, type TaskPackage } from './model'

const props = defineProps<{ info: TaskPackage; files: Files; path: string; readonly: boolean }>()
const emit = defineEmits<{ open: [path: string] }>()
const folders = computed(() => {
  const groups = new Map<string, string[]>()
  for (const path of Object.keys(props.info.files).sort()) {
    const parent = path.slice(0, Math.max(0, path.lastIndexOf('/')))
    if (!groups.has(parent)) groups.set(parent, [])
    groups.get(parent)!.push(path)
  }
  return [...groups].sort(([a], [b]) => !a ? 1 : !b ? -1 : a.localeCompare(b))
})
const editable = (path: string) => !props.readonly && props.info.editable_paths.includes(path)
</script>

<template>
  <div class="project-tree">
    <div class="tree-title wb-wrap">起始工程 <span class="wb-tag">{{ Object.keys(info.files).length }} 个文件</span></div>
    <p class="wb-note">圆点表示与起始工程不同。选择文件即可查看。</p>
    <details v-for="[folder, items] in folders" :key="folder" open>
      <summary><span><FolderOpen />{{ folder || '根目录' }}</span></summary>
      <button v-for="name in items" :key="name" :data-file="name"
        :aria-current="name === path ? 'true' : undefined" :title="name" @click="emit('open', name)">
        <FileCode2 v-if="/\.(cpp|h)$/.test(name)" /><FileText v-else />
        <span>{{ fileName(name) }}<i v-if="name in files && info.files[name] !== files[name]" aria-label="已修改"></i></span>
        <small v-if="!editable(name)"><LockKeyhole />只读</small>
        <small v-else-if="name.startsWith('tests/')" class="allowed"><FlaskConical />补测</small>
        <small v-else class="allowed"><PencilLine />可编辑</small>
      </button>
    </details>
  </div>
</template>
<style scoped>
.project-tree { padding: 19px 15px 32px; }
.tree-title { justify-content: space-between; font-weight: 600; margin: 0 5px; }
p { margin: 5px 5px 12px; }
summary { padding: 7px; cursor: pointer; font: 600 14px var(--wb-mono); }
summary span { display: inline-flex; gap: 6px; align-items: center; vertical-align: middle; }
summary svg { color: #a77628; }
.project-tree button { width: 100%; padding: 9px 6px 9px 22px; text-align: left; border-radius: 6px; display: flex; gap: 7px; align-items: center; font: 13px/1.6 var(--wb-mono); color: #3a5148; }
button span { flex: 1; overflow-wrap: anywhere; }
button:hover, button[aria-current] { background: var(--wb-soft); color: #145b49; }
button small { font: 12px sans-serif; color: var(--wb-dim); display: flex; align-items: center; gap: 3px; }
small.allowed { color: var(--wb-green); }
button small svg { width: 13px; height: 13px; }
i { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #bf7118; margin: 0 0 2px 5px; }
@media(max-width: 840px) { .project-tree button, summary { min-height: 44px; } }
</style>
