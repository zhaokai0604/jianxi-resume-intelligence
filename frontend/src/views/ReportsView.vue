<script setup>
import { Download, FileText, RefreshCw } from 'lucide-vue-next'

import { resolveReportDownloadUrl } from '../api/client'
import { usePlatform } from '../stores/platform'

const platform = usePlatform()
</script>

<template>
  <section class="panel">
    <div class="panel-heading">
      <div>
        <h3>诊断报告</h3>
        <p class="panel-subtitle">{{ platform.reports.length }} 份报告</p>
      </div>
      <button class="secondary-action" @click="platform.loadReports">
        <RefreshCw :size="16" />刷新
      </button>
    </div>
    <ul v-if="platform.reports.length" class="report-list">
      <li v-for="item in platform.reports" :key="item.record_id" class="report-item">
        <span class="report-item-icon"><FileText :size="20" aria-hidden="true" /></span>
        <div class="report-item-copy">
          <h4>{{ item.filename }}</h4>
          <p>{{ item.target_position || '通用诊断' }}<template v-if="item.job_profile?.name"> · {{ item.job_profile.name }}</template></p>
          <div class="report-item-meta">
            <span>{{ platform.formatDateTime(item.created_at) }}</span>
            <span class="mode-tag" :class="platform.displayAnalysisModeClass(item)">{{ platform.displayAnalysisModeLabel(item) }}</span>
          </div>
        </div>
        <div class="report-item-score" v-if="item.total_score != null"><strong>{{ item.total_score }}</strong><span>总分</span></div>
        <div class="download-actions">
          <a v-if="resolveReportDownloadUrl(item, 'docx')" class="secondary-action" :href="resolveReportDownloadUrl(item, 'docx')" target="_blank" rel="noopener noreferrer"><Download :size="15" />Word</a>
          <a v-if="resolveReportDownloadUrl(item, 'pdf')" class="secondary-action" :href="resolveReportDownloadUrl(item, 'pdf')" target="_blank" rel="noopener noreferrer"><Download :size="15" />PDF</a>
          <a v-if="item.source_resume_url" class="text-link" :href="item.source_resume_url" target="_blank" rel="noopener noreferrer">原简历</a>
        </div>
      </li>
    </ul>
    <div v-else class="empty-inline">
      暂无诊断报告。<RouterLink :to="{ name: 'workspace-analyze' }">上传简历并分析</RouterLink>
    </div>
  </section>
</template>
