<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compartment, EditorState } from '@codemirror/state'
import {
  drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter,
  highlightSpecialChars, keymap, lineNumbers, rectangularSelection,
} from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab, redo, undo, redoDepth, undoDepth } from '@codemirror/commands'
import { bracketMatching, HighlightStyle, indentOnInput, indentUnit, syntaxHighlighting } from '@codemirror/language'
import { closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete'
import { highlightSelectionMatches, openSearchPanel, search, searchKeymap } from '@codemirror/search'
import { cpp } from '@codemirror/lang-cpp'
import { tags as t } from '@lezer/highlight'

const props = defineProps<{ path: string; text: string; readonly: boolean; generation: number }>()
const emit = defineEmits<{
  edit: [path: string, text: string]
  position: [line: number, column: number, canUndo: boolean, canRedo: boolean]
}>()
const mount = ref<HTMLElement>()
let view: EditorView | undefined
const access = new Compartment()
const buffers = new Map<string, { state: EditorState; scroll: ReturnType<EditorView['scrollSnapshot']> }>()
const colors = HighlightStyle.define([
  { tag: [t.keyword, t.modifier, t.operatorKeyword], color: '#8d428a' },
  { tag: [t.typeName, t.className, t.namespace], color: '#146e70' },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], color: '#2458a6' },
  { tag: [t.string, t.special(t.string)], color: '#976022' },
  { tag: [t.number, t.bool, t.null], color: '#ab4d39' },
  { tag: [t.meta, t.processingInstruction, t.macroName], color: '#855a29' },
  { tag: t.comment, color: '#516b5f' },
])
const phrases = EditorState.phrases.of({
  Find: '查找', Replace: '替换', next: '下一个', previous: '上一个', all: '全部',
  'match case': '区分大小写', regexp: '正则', 'by word': '全词', replace: '替换',
  'replace all': '全部替换', close: '关闭', 'Go to line': '跳到行', go: '跳转',
  'current match': '当前匹配', 'on line': '所在行', 'replace panel': '替换面板',
})
function mode() {
  return [
    EditorState.readOnly.of(props.readonly), EditorView.editable.of(!props.readonly),
    EditorView.contentAttributes.of({
      'aria-label': props.path + (props.readonly ? ' 只读' : ' 代码编辑器'),
      'aria-readonly': String(props.readonly), tabindex: '0', spellcheck: 'false',
      autocorrect: 'off', autocapitalize: 'off', translate: 'no',
    }),
  ]
}

function inform(state: EditorState) {
  const head = state.selection.main.head
  const line = state.doc.lineAt(head)
  emit('position', line.number, head - line.from + 1, undoDepth(state) > 0, redoDepth(state) > 0)
}
function create(path: string) {
  return EditorState.create({
    doc: props.text,
    extensions: [
      access.of(mode()), phrases, lineNumbers(), highlightActiveLineGutter(), highlightSpecialChars(),
      history(), drawSelection(), highlightActiveLine(), rectangularSelection(), indentUnit.of('    '),
      search({ top: true }), highlightSelectionMatches(),
      /\.(cpp|h)$/.test(path) ? [cpp(), syntaxHighlighting(colors), bracketMatching(), indentOnInput(), closeBrackets()] : EditorView.lineWrapping,
      keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, ...searchKeymap, indentWithTab]),
      EditorView.updateListener.of(update => {
        if (update.docChanged && !update.state.readOnly) emit('edit', path, update.state.doc.toString())
        if (update.docChanged || update.selectionSet) inform(update.state)
      }),
    ],
  })
}

onMounted(() => {
  view = new EditorView({ state: create(props.path), parent: mount.value! })
  inform(view.state)
})

watch(() => [props.path, props.generation, props.readonly] as const, ([path, generation], [previous, last]) => {
  if (!view) return
  if (generation !== last) buffers.clear()
  else if (path !== previous) buffers.set(previous, {state: view.state, scroll: view.scrollSnapshot()})
  if (generation !== last || path !== previous) {
    const cached = buffers.get(path)
    view.setState(cached?.state ?? create(path))
    if (cached) view.dispatch({ effects: cached.scroll })
  }
  view.dispatch({ effects: access.reconfigure(mode()) })
  inform(view.state)
})

async function focus(line?: number, column = 1) {
  await nextTick()
  if (!view) return
  view.requestMeasure()
  if (line) {
    const row = view.state.doc.line(Math.min(Math.max(1, line), view.state.doc.lines))
    const anchor = Math.min(row.to, row.from + Math.max(column - 1, 0))
    view.dispatch({ selection: {anchor}, effects: EditorView.scrollIntoView(anchor, {y: 'center'}) })
  }
  view.focus()
}
function command(action: 'search' | 'undo' | 'redo') {
  if (!view) return
  if (action === 'search') return openSearchPanel(view)
  if (!props.readonly) (action === 'undo' ? undo : redo)(view)
  view.focus()
}
defineExpose({ focus, command })
onBeforeUnmount(() => {
  buffers.clear()
  view?.destroy()
  view = undefined
})
</script>

<template><div ref="mount" class="wb-code"></div></template>

<style>
.wb-code { min-height: 0; min-width: 0; flex: 1; overflow: hidden; }
.wb-code .cm-editor { height: 100%; font-size: 14px; color: #223144; }
.wb-code .cm-editor.cm-focused { outline: 2px solid var(--wb-green); outline-offset: -2px; }
.wb-code .cm-editor .cm-scroller { min-height: 0; font-family: var(--wb-mono); line-height: 1.72; overscroll-behavior: contain; }
.wb-code .cm-editor .cm-content { padding: 13px 0 80px; caret-color: var(--wb-green); }
.wb-code .cm-editor .cm-line { padding: 0 15px; }
.wb-code .cm-editor .cm-gutters { background: var(--wb-surface); border-right: 1px solid var(--wb-line); color: #596e6b; }
.wb-code .cm-lineNumbers .cm-gutterElement { min-width: 42px; padding: 0 8px; }
.wb-code .cm-editor .cm-activeLineGutter, .wb-code .cm-editor .cm-activeLine { background: #f1f7f5; }
.wb-code .cm-editor .cm-activeLineGutter { color: #155e47; background: #dcefe6; font-weight: 600; }
.wb-code .cm-editor.cm-focused .cm-selectionBackground, .wb-code .cm-editor .cm-selectionBackground { background: #cde8fa; }
.wb-code .cm-panels { background: #f6f8f8; font-size: 13px; line-height: 1.9; color: var(--wb-ink); }
.wb-code .cm-search { padding: 5px 24px 5px 7px; }
.wb-code .cm-panel .cm-button, .wb-code .cm-panel .cm-textfield { font: inherit; border: 1px solid #cad6d0; background: white; padding: 3px 7px; border-radius: 5px; max-width: 100%; }
.wb-code .cm-panel .cm-button:hover { background: var(--wb-soft); }
@media(max-width: 840px) {
  .wb-code .cm-editor, .wb-code .cm-panel .cm-textfield { font-size: 16px; }
  .wb-code .cm-lineNumbers .cm-gutterElement { min-width: 32px; padding: 0 4px; }
  .wb-code .cm-editor .cm-line { padding: 0 8px; }
}
</style>
