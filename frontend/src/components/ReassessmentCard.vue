<script setup>
import { ArrowRight, FileDiff } from 'lucide-vue-next'
import RoleEvidenceCard from './RoleEvidenceCard.vue'

defineProps({ result: { type: Object, required: true } })

function signed(value) {
  return value > 0 ? `+${value}` : String(value)
}

const changeTypes = { replace: '改写', insert: '新增', delete: '删减' }
</script>

<template>
  <section class="reassessment-card" aria-label="复评结果">
    <header>
      <FileDiff :size="19" /><h2>修改前后对比</h2>
      <span>同岗位 · 同评分口径</span>
    </header>
    <div class="score-comparison">
      <div><span>原版 V{{ result.before_version }}</span><strong>{{ result.before_score }}</strong></div>
      <ArrowRight :size="19" aria-hidden="true" />
      <div><span>修订版 V{{ result.after_version }}</span><strong>{{ result.after_score }}</strong></div>
      <div class="score-delta" :class="{ negative: result.delta < 0 }"><span>总分变化</span><strong>{{ signed(result.delta) }}</strong></div>
    </div>
    <p v-if="!result.used_original_weights">
      原记录缺少历史权重，两版已按同一套现行权重重新评分。
    </p>
    <p v-else-if="result.historical_score !== result.before_score">
      原版历史分为 {{ result.historical_score }}。为公平比较，本次用原权重在同一评分引擎重评两版。
    </p>
    <p v-if="result.parse_warning">至少一版正文提取质量较低，请先核对原文。分差可能受到解析影响。</p>
    <details open>
      <summary>分数为什么变</summary>
      <div class="comparison-scroll">
        <table>
          <thead><tr><th>评分维度</th><th>原版</th><th>修订版</th><th>对总分影响</th><th>可见依据</th></tr></thead>
          <tbody>
            <tr v-for="item in result.dimensions" :key="item.name">
              <td>{{ item.name }}<small>权重 {{ item.weight }}%</small></td>
              <td>{{ item.before }}</td><td>{{ item.after }}</td>
              <td :class="{ negative: item.contribution < 0, positive: item.contribution > 0 }">{{ signed(item.contribution) }}</td>
              <td>{{ item.reasons.join('，') || '分项无变化' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="Math.abs(result.adjustment) >= 0.1">另有 {{ signed(result.adjustment) }} 分来自解析质量修正或总分舍入。</p>
    </details>
    <details open>
      <summary>简历正文改了哪里</summary>
      <div v-if="result.changes.length" class="comparison-scroll">
        <table>
          <thead><tr><th>栏目与改动</th><th>修改前</th><th>修改后</th></tr></thead>
          <tbody>
            <tr v-for="(item, index) in result.changes" :key="index">
              <td>{{ item.section }}<small>{{ changeTypes[item.kind] }}</small></td>
              <td class="comparison-text">{{ item.before || '—' }}</td><td class="comparison-text">{{ item.after || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else>可比栏目中未检测到明显的正文改动。</p>
      <p>这里最多展示 8 处主要栏目改动。分数反映简历呈现的证据，实际能力仍需通过经历和成果验证。</p>
    </details>
    <RoleEvidenceCard v-if="result.role_review" :review="result.role_review" />
    <RouterLink :to="{ name: 'workspace-resume-detail', params: { recordId: result.after_id } }">打开新版诊断与报告</RouterLink>
  </section>
</template>

<style scoped>
.reassessment-card { display: grid; gap: 10px; margin: 13px 0; padding: 13px; border: 1px solid #c8d9eb; border-radius: 12px; background: #fff; }
.reassessment-card header { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; color: #24558a; }
.reassessment-card header h2 { font-size: 16px; margin: 0; }
.reassessment-card header > span { font-size: 11px; margin-left: auto; }
.score-comparison { display: flex; align-items: center; gap: 10px; justify-content: space-around; padding: 10px 6px; background: #edf4ff; border-radius: 9px; }
.score-comparison div { display: grid; align-items: center; gap: 2px; }
.score-comparison span, small { color: #49627b; font-size: 11px; }
.score-comparison strong { font-size: clamp(16px, 4vw, 23px); }
.score-delta, .positive { color: #176350; }
.negative { color: #a74030; }
.reassessment-card details { display: block; width: 100%; margin: 0; background: #f6f9fc; }
.comparison-scroll { overflow-x: auto; margin-top: 6px; }
.comparison-scroll table { width: 100%; min-width: 390px; border-collapse: collapse; font-size: 12px; }
.comparison-scroll td, .comparison-scroll th { padding: 6px; border-bottom: 1px solid #dce7f2; text-align: left; vertical-align: top; }
.comparison-scroll td:first-child { min-width: 79px; }
.comparison-scroll small { display: block; }
.comparison-text { white-space: pre-wrap; }
.reassessment-card p { margin: 3px 0; color: #52677c; font-size: 12px; }
</style>
