<script setup>
defineProps({ review: { type: Object, required: true } })
</script>

<template>
  <details class="role-evidence" open>
    <summary>岗位要求与简历证据</summary>
    <p>{{ review.scope }}。证据状态只用于指导，不参与评分。</p>
    <article v-for="item in review.rows" :key="item.key" class="role-evidence-item">
      <header>
        <strong>{{ item.requirement }}</strong>
        <span class="evidence-level">{{ item.before_level ? item.before_level + ' → ' : '' }}{{ item.level }}</span>
      </header>
      <p v-if="item.before_excerpt && item.before_excerpt !== item.excerpt">原版「{{ item.before_excerpt }}」</p>
      <p v-if="item.excerpt">简历原文「{{ item.excerpt }}」</p>
      <p v-else>简历中暂未找到对应表述。</p>
      <p v-if="item.student_report">学生补充（自述）「{{ item.student_report }}」</p>
      <p v-if="item.level !== '有成果记录线索'"><b>可以追问</b> {{ item.question }}</p>
      <p><b>修改建议</b> {{ item.suggestion }}</p>
      <div class="evidence-source">
        <span>{{ item.source.type }}</span>
        <a v-if="item.source.url" :href="item.source.url" target="_blank" rel="noopener noreferrer">{{ item.source.title }}</a>
        <span v-else>{{ item.source.title }}</span>
      </div>
    </article>
  </details>
</template>

<style scoped>
.role-evidence { margin: 12px 0; padding: 8px 11px; border: 1px solid #dce7f2; border-radius: 9px; background: #f7faff; }
.role-evidence > summary { color: #24558a; cursor: pointer; font-weight: 700; }
.role-evidence > p, .role-evidence-item p { margin: 5px 0; color: #455b72; font-size: 13px; line-height: 1.6; }
.role-evidence-item { padding: 8px 0; border-top: 1px solid #dce7f2; }
.role-evidence-item header, .evidence-source { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 9px; }
.role-evidence-item header strong { font-size: 14px; }
.evidence-level { background: #e7f0fb; color: #1e4a79; padding: 2px 6px; border-radius: 5px; font-size: 11px; }
.evidence-source { font-size: 12px; color: #4a6580; }
</style>
