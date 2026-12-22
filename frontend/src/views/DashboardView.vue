<script setup>
import {
  Archive,
  Download,
  FileText,
  UploadCloud,
} from 'lucide-vue-next'

import { usePlatform } from '../stores/platform'

const platform = usePlatform()
</script>

<template>
  <section class="dashboard-stack">
    <section class="dashboard-hero">
      <div class="dashboard-hero-copy">
        <h2>简历与分析概览</h2>
        <p>查看分析进度和诊断报告，或上传一份简历开始分析。</p>
        <div class="panel-actions">
          <button class="primary-action hero-cta" @click="platform.setActiveTab('single')">
            <UploadCloud :size="18" />开始分析
          </button>
          <button class="ghost-action" @click="platform.setActiveTab('batch')">
            <Archive :size="16" />批量分析
          </button>
        </div>
      </div>
      <div class="dashboard-hero-side">
        <div class="hero-side-card">
          <div class="hero-score-ring" v-if="platform.latestResumeRecord">
            <svg viewBox="0 0 120 120">
              <circle cx="60" cy="60" r="52" class="ring-bg" />
              <circle
                cx="60" cy="60" r="52"
                class="ring-fill"
                :style="{ strokeDashoffset: 327 - (platform.latestResumeRecord.total_score / 100) * 327 }"
              />
            </svg>
            <div class="hero-score-value">
              <strong>{{ platform.latestResumeRecord.total_score }}</strong>
              <small>最近评分</small>
            </div>
          </div>
          <button v-else type="button" class="hero-score-empty" @click="platform.setActiveTab('single')">
            <FileText :size="32" />
            <span>上传第一份简历</span>
          </button>
          <dl class="hero-side-list">
            <div><dt>身份</dt><dd>{{ platform.currentIdentityLabel }}</dd></div>
            <div><dt>模式</dt><dd>{{ platform.modeLabel }}</dd></div>
            <div><dt>状态</dt><dd>{{ platform.latestTaskState }}</dd></div>
          </dl>
          <button
            v-if="platform.latestResumeRecord"
            class="secondary-action full-width"
            @click="platform.openRecord(platform.latestResumeRecord)"
          >
            <FileText :size="15" />继续查看「{{ platform.latestResumeRecord.filename }}」
          </button>
        </div>
      </div>
    </section>

    <section class="dashboard-metric-grid">
      <button
        v-for="card in platform.dashboardCards"
        :key="card.label"
        class="metric-card"
        type="button"
        @click="platform.setActiveTab(card.tab)"
      >
        <component :is="card.icon" :size="20" class="metric-icon" />
        <span>{{ card.label }}</span>
        <strong>{{ card.value }}</strong>
        <small>{{ card.hint }}</small>
      </button>
    </section>

    <section class="dashboard-grid overview-grid" :class="{ 'overview-grid--single': !platform.auth.authenticated }">
    <section v-if="platform.auth.authenticated" class="panel profile-summary-panel">
      <div class="panel-heading">
        <div>
          <h3>个人资料</h3>
          <p class="panel-subtitle">完善学校与专业信息，便于教师端统计分析。</p>
        </div>
        <button class="secondary-action" type="button" @click="platform.openSettingsPanel()">编辑资料</button>
      </div>
      <dl class="kv-list">
        <div><dt>学校</dt><dd>{{ platform.userProfile.school || '未填写' }}</dd></div>
        <div><dt>专业</dt><dd>{{ platform.userProfile.major || '未填写' }}</dd></div>
        <div><dt>年级</dt><dd>{{ platform.userProfile.grade || '未填写' }}</dd></div>
        <div><dt>班级</dt><dd>{{ platform.userProfile.class_name || '未填写' }}</dd></div>
      </dl>
    </section>

      <div class="panel">
        <div class="panel-heading">
          <div>
            <h3>最近分析</h3>
            <p class="panel-subtitle">快速继续上一次的简历优化工作。</p>
          </div>
        </div>
        <div v-if="platform.latestResumeRecord" class="resume-highlight">
          <strong>{{ platform.latestResumeRecord.filename }}</strong>
          <span>目标岗位：{{ platform.latestResumeRecord.target_position || '未填写' }}</span>
          <span>综合评分：{{ platform.latestResumeRecord.total_score }} 分</span>
          <div class="panel-actions">
            <button class="secondary-action" @click="platform.openRecord(platform.latestResumeRecord)">
              <FileText :size="16" />查看详情
            </button>
            <a
              v-if="platform.resolvedSourceResumeUrl(platform.latestResumeRecord)"
              class="secondary-action"
              :href="platform.resolvedSourceResumeUrl(platform.latestResumeRecord)"
              target="_blank"
              rel="noopener noreferrer"
            >
              <Download :size="16" />原文件
            </a>
          </div>
        </div>
        <section v-else class="empty-inline">
          暂无分析记录，点击「开始分析」上传第一份简历。
        </section>
      </div>
    </section>
  </section>
</template>
