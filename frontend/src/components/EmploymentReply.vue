<script setup>
import { computed } from 'vue'

const props = defineProps({ text: { type: String, required: true } })
const inline = (text) => text.split(/(\*\*[^*]+\*\*)/).filter(Boolean)

const blocks = computed(() => {
  const result = []
  for (const value of props.text.split(/\r?\n/)) {
    const line = value.trim()
    if (!line) continue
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
      <component :is="block.kind" v-if="block.kind === 'ul' || block.kind === 'ol'">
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
</style>
