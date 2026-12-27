<script setup>
import { computed } from 'vue'

const props = defineProps({ text: { type: String, required: true } })
const inline = (text) => text.split(/(\*\*[^*]+\*\*)/).filter(Boolean)
const cells = (line) => line.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/)
  .map((cell) => cell.trim().replace(/\\\|/g, '|'))
const tableSeparator = (line) => {
  const columns = cells(line)
  return columns.length > 1 && columns.every((cell) => /^:?-{3,}:?$/.test(cell))
}

const blocks = computed(() => {
  const result = []
  const lines = props.text.split(/\r?\n/)
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index].trim()
    if (!line) continue
    if (/^[-*_]{3,}$/.test(line)) {
      result.push({ kind: 'hr' })
      continue
    }
    if (line.includes('|') && tableSeparator(lines[index + 1] || '')) {
      const headers = cells(line)
      if (headers.length === cells(lines[index + 1]).length) {
        const rows = []
        index++
        while (lines[index + 1]?.includes('|') && cells(lines[index + 1]).length === headers.length) {
          rows.push(cells(lines[++index]))
        }
        result.push({ kind: 'table', headers, rows })
        continue
      }
    }
    const heading = line.match(/^#{1,6}\s+(.+)/)
    const bullet = line.match(/^[-•*]\s+(.+)/)
    const item = line.match(/^\d+[.、)]\s*(.+)/)
    const listType = bullet ? 'ul' : item ? 'ol' : null
    if (listType) {
      if (result.at(-1)?.kind !== listType) result.push({ kind: listType, items: [] })
      result.at(-1).items.push((bullet || item)[1])
    } else {
      result.push({ kind: heading ? 'h3' : 'p', items: [heading?.[1] ?? line] })
    }
  }
  return result
})
</script>

<template>
  <div class="reply-content">
    <template v-for="(block, index) in blocks" :key="index">
      <div v-if="block.kind === 'table'" class="reply-table" tabindex="0" role="region" aria-label="回复表格，可横向滚动">
        <table>
          <thead><tr><th v-for="(header, column) in block.headers" :key="column" scope="col">{{ header }}</th></tr></thead>
          <tbody>
            <tr v-for="(row, rowIndex) in block.rows" :key="rowIndex">
              <td v-for="(cell, column) in row" :key="column">
                <template v-for="(part, partIndex) in inline(cell.replace(/<br\s*\/?\s*>/gi, '\n'))" :key="partIndex">
                  <strong v-if="part.startsWith('**') && part.endsWith('**')">{{ part.slice(2, -2) }}</strong><template v-else>{{ part }}</template>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <hr v-else-if="block.kind === 'hr'" />
      <component :is="block.kind" v-else-if="block.kind === 'ul' || block.kind === 'ol'">
        <li v-for="(item, itemIndex) in block.items" :key="itemIndex">
          <template v-for="(part, partIndex) in inline(item)" :key="partIndex">
            <strong v-if="part.startsWith('**') && part.endsWith('**')">{{ part.slice(2, -2) }}</strong><template v-else>{{ part }}</template>
          </template>
        </li>
      </component>
      <component :is="block.kind" v-else>
        <template v-for="(part, partIndex) in inline(block.items[0])" :key="partIndex">
          <strong v-if="part.startsWith('**') && part.endsWith('**')">{{ part.slice(2, -2) }}</strong><template v-else>{{ part }}</template>
        </template>
      </component>
    </template>
  </div>
</template>

<style scoped>
.reply-content { margin: 8px 0 12px; line-height: 1.7; }
.reply-content :is(p, ul, ol) { margin: 0 0 9px; }
.reply-content h3 { margin: 15px 0 5px; font-size: 1.04em; line-height: 1.45; }
.reply-content :first-child { margin-top: 0; }
.reply-content :last-child { margin-bottom: 0; }
.reply-content :is(ul, ol) { padding-left: 1.45em; }
.reply-content li { margin-top: 2px; }
.reply-content hr { border: 0; border-top: 1px solid var(--line); margin: 16px 0; }
.reply-table { max-width: 100%; overflow-x: auto; margin: 10px 0 14px; border: 1px solid var(--line); border-radius: 10px; background: #fff; }
.reply-table table { width: 100%; border-collapse: collapse; text-align: left; font-size: .94em; }
.reply-table :is(th, td) { min-width: 9rem; padding: 8px 11px; border-bottom: 1px solid var(--line); vertical-align: top; white-space: pre-line; }
.reply-table th { color: var(--primary-dark); background: #eaf4ef; }
.reply-table tr:last-child td { border-bottom: 0; }
</style>
