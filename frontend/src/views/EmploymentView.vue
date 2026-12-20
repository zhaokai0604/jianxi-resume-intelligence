<script setup>
import { ArrowUp, BriefcaseBusiness, FileUp, MessageSquare, Plus, Sparkles, Wrench } from 'lucide-vue-next'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { analyzeResume, employmentApi, fetchHistory, fetchHistoryStatus } from '../api/client'
import { usePlatform } from '../stores/platform'

const platform = usePlatform()
const router = useRouter()
const route = useRoute()
const conversations = ref([])
const current = ref(null)
const draft = ref('')
const position = ref('')
const region = ref('')
const recordId = ref(null)
const compareId = ref(null)
const selectedSkill = ref('')
const skills = ref([])
const resumes = ref([])
const notice = ref('')
const busy = ref(false)
const uploadBusy = ref(false)
const showContext = ref(false)
const showSkills = ref(false)
const importText = ref('')
const messageEnd = ref(null)
const toolLabels = {
  search_jobs: '查岗位知识库',
  search_public_jobs: '联网查公开岗位',
  read_diagnosis: '读取简历诊断',
  compare_versions: '比较简历版本',
  prepare_interview: '生成面试题',
}
const starters = ['我想投设备维修，应该准备什么？', '根据我的简历找出最该补充的经历', '我想练习目标岗位的面试']
const enabledSkills = computed(() => skills.value.filter((skill) => skill.enabled))
const latest = computed(() => current.value?.turns.at(-1))
const emptySkill = () => ({ slug: '', name: '', description: '', instructions: '', keywords: [], tools: [], enabled: true })
const skillForm = ref(emptySkill())
let requestGeneration = 0
let pollTimer

function showError(error) {
  notice.value = error?.message || '处理失败，请稍后重试。'
}

function readyRecords(records) {
  return records.filter((record) => record.status === 'success')
    .map((record) => ({ ...record, id: record.record_id ?? record.id }))
}

function restoreSettings(thread) {
  const context = thread?.turns.at(-1)?.context || {}
  position.value = context.position || ''
  region.value = context.region || ''
  recordId.value = context.record_id || null
  compareId.value = context.compare_record_id || null
  selectedSkill.value = ''
}

async function refreshSidebar() {
  conversations.value = await employmentApi.conversations()
}

async function initialize() {
  const generation = ++requestGeneration
  clearTimeout(pollTimer)
  current.value = null
  restoreSettings(null)
  if (!platform.auth.authenticated) {
    conversations.value = []
    skills.value = []
    resumes.value = []
    return
  }
  try {
    const [threads, definitions, records] = await Promise.all([
      employmentApi.conversations(), employmentApi.skills(), fetchHistory({ limit: 100, includeTotal: false }),
    ])
    if (generation !== requestGeneration) return
    conversations.value = threads
    skills.value = definitions
    resumes.value = readyRecords(records)
    if (route.params.conversationId) {
      await refreshThread(Number(route.params.conversationId), generation, true)
    }
  } catch (error) {
    if (generation === requestGeneration) showError(error)
  }
}

async function refreshThread(id, generation, initial = false) {
  const thread = await employmentApi.detail(id)
  if (generation !== requestGeneration) return
  current.value = thread
  if (initial) restoreSettings(thread)
  if (thread.turns.at(-1)?.status === 'pending') {
    clearTimeout(pollTimer)
    pollTimer = setTimeout(async () => {
      try {
        await refreshThread(id, generation)
      } catch (error) {
        if (generation === requestGeneration) showError(error)
      }
    }, 900)
  } else if (thread.turns.at(-1)?.context?.position && !position.value) {
    position.value = thread.turns.at(-1).context.position
  }
  await nextTick()
  if (initial || thread.turns.at(-1)?.status !== 'pending') messageEnd.value?.scrollIntoView({ block: 'nearest' })
}

async function createConversation() {
  const item = await employmentApi.create()
  await router.push({ name: 'employment', params: { conversationId: item.id } })
  return item.id
}

async function newConversation() {
  notice.value = ''
  try {
    await createConversation()
  } catch (error) {
    showError(error)
  }
}

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

let attemptPayload
let attemptConversation
async function send() {
  const text = draft.value.trim()
  if (!text || busy.value || latest.value?.status === 'pending') return
  busy.value = true
  notice.value = ''
  const context = {
    text, position: position.value, region: region.value, record_id: recordId.value,
    compare_record_id: compareId.value, skill: selectedSkill.value || null,
  }
  try {
    const id = Number(route.params.conversationId) || await createConversation()
    const generation = requestGeneration
    if (attemptConversation !== id || JSON.stringify(attemptPayload?.context) !== JSON.stringify(context)) {
      attemptPayload = { context, key: requestId() }
      attemptConversation = id
    }
    await employmentApi.send(id, { ...context, request_key: attemptPayload.key })
    attemptPayload = null
    if (generation !== requestGeneration) return
    draft.value = ''
    await Promise.all([refreshThread(id, generation), refreshSidebar()])
  } catch (error) {
    showError(error)
  } finally {
    busy.value = false
  }
}

async function retry(turnId) {
  const id = current.value?.id
  if (!id || busy.value) return
  const generation = requestGeneration
  busy.value = true
  notice.value = ''
  try {
    await employmentApi.retry(id, turnId)
    await refreshThread(id, generation)
  } catch (error) {
    showError(error)
  } finally {
    busy.value = false
  }
}

async function upload(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  const generation = requestGeneration
  uploadBusy.value = true
  notice.value = ''
  try {
    const analysis = await analyzeResume({
      file, targetPosition: position.value, targetMatchEnabled: Boolean(position.value),
      enableAi: false, stream: false,
    })
    const id = analysis.record_id ?? analysis.id
    for (let step = 0; step < 75; step += 1) {
      if (generation !== requestGeneration) return
      const status = await fetchHistoryStatus(id)
      if (status.status === 'success') {
        const records = await fetchHistory({ limit: 100, includeTotal: false })
        if (generation !== requestGeneration) return
        resumes.value = readyRecords(records)
        recordId.value = id
        return
      }
      if (status.status === 'failed') throw new Error(status.error_message || '这份简历未能完成分析。')
      await new Promise((resolve) => setTimeout(resolve, 1600))
    }
    throw new Error('简历分析仍在进行中，可在任务中心继续查看。')
  } catch (error) {
    if (generation === requestGeneration) showError(error)
  } finally {
    uploadBusy.value = false
  }
}

async function importSkill() {
  notice.value = ''
  try {
    skillForm.value = await employmentApi.previewSkill(importText.value)
    importText.value = ''
    notice.value = '定义已校验，保存后应用。'
  } catch (error) {
    showError(error)
  }
}

function editSkill(skill) {
  skillForm.value = Object.fromEntries(Object.entries(emptySkill()).map(([key, value]) => [
    key, Array.isArray(value) ? [...(skill[key] || [])] : skill[key] ?? value,
  ]))
}

async function saveSkill() {
  notice.value = ''
  try {
    const skill = await employmentApi.saveSkill(skillForm.value)
    editSkill(skill)
    skills.value = await employmentApi.skills()
    notice.value = '技能已保存。'
  } catch (error) {
    showError(error)
  }
}

function sources(turn) {
  return [...(turn.evidence?.search_jobs?.items || []), ...(turn.evidence?.search_public_jobs?.items || [])]
    .filter((item) => item.url)
}

watch(() => [platform.auth.authenticated, route.params.conversationId], initialize, { immediate: true })
onBeforeUnmount(() => {
  requestGeneration += 1
  clearTimeout(pollTimer)
})
</script>

<template>
  <div class="employment-workbench">
    <aside class="conversation-list" aria-label="对话历史">
      <button type="button" class="new-thread" :disabled="!platform.auth.authenticated || busy" @click="newConversation">
        <Plus :size="18" />新建对话
      </button>
      <h2>对话历史</h2>
      <RouterLink v-for="entry in conversations" :key="entry.id"
        :to="{ name: 'employment', params: { conversationId: entry.id } }" class="thread-link">
        <MessageSquare :size="15" /><span>{{ entry.title }}</span>
      </RouterLink>
      <p v-if="!conversations.length" class="thread-placeholder">暂无对话</p>
    </aside>

    <main class="employment-main">
      <header class="employment-header">
        <div><BriefcaseBusiness :size="20" /><h1>就业指导</h1></div>
        <button v-if="platform.isAdmin" type="button" class="employment-button" @click="showSkills = !showSkills">
          <Wrench :size="16" />技能管理
        </button>
      </header>
      <p v-if="notice" class="employment-notice" role="status">{{ notice }}</p>

      <section v-if="showSkills && platform.isAdmin" class="skill-editor">
        <h2>网页技能管理</h2>
        <div class="employment-actions">
          <button class="employment-button" type="button" @click="skillForm = emptySkill()">新建技能</button>
          <button v-for="skill in skills.filter((item) => !item.builtin)" :key="skill.slug"
            class="employment-button" type="button" @click="editSkill(skill)">{{ skill.name }}{{ skill.enabled ? '' : '（停用）' }}</button>
        </div>
        <form class="skill-form" @submit.prevent="saveSkill">
          <label>技能标识<input v-model.trim="skillForm.slug" required placeholder="internship-evidence" /></label>
          <label>技能名称<input v-model.trim="skillForm.name" required maxlength="50" /></label>
          <label>适用场景<input v-model.trim="skillForm.description" required maxlength="180" /></label>
          <label>自动触发词<input :value="skillForm.keywords.join('，')" placeholder="以逗号分隔"
            @change="skillForm.keywords = $event.target.value.split(/[,，]/).map((word) => word.trim()).filter(Boolean)" /></label>
          <label class="full-field">指导步骤<textarea v-model.trim="skillForm.instructions" maxlength="1000" rows="3" /></label>
          <fieldset class="full-field"><legend>MCP 工具</legend>
            <label v-for="(label, key) in toolLabels" :key="key"><input v-model="skillForm.tools" type="checkbox" :value="key" />{{ label }}</label>
          </fieldset>
          <label class="inline-field"><input v-model="skillForm.enabled" type="checkbox" />启用</label>
          <button class="employment-button" type="submit" :disabled="!skillForm.tools.length">保存技能</button>
        </form>
        <details class="skill-import"><summary>导入 YAML 或 JSON</summary>
          <textarea v-model.trim="importText" rows="5" maxlength="6000" aria-label="技能定义"
            placeholder="slug: internship-evidence&#10;name: 实训证据追问&#10;description: 帮学生梳理实训证据&#10;tools: [read_diagnosis]" />
          <button class="employment-button" type="button" :disabled="!importText" @click="importSkill">校验并填入表单</button>
        </details>
      </section>

      <section v-if="!platform.auth.authenticated" class="employment-welcome">
        <Sparkles :size="35" /><h2>从一个求职问题开始</h2>
        <p>查岗位要求、解释简历诊断，或者练习面试。登录后可继续历史对话。</p>
        <button class="employment-primary" type="button" @click="platform.openAuthPanel('login', false)">登录后开始</button>
      </section>
      <template v-else>
        <section class="employment-messages" aria-label="对话内容">
          <div v-if="!current?.turns.length" class="employment-welcome">
            <Sparkles :size="35" /><h2>今天想解决哪个求职问题？</h2>
            <p>可以上传简历、问一个岗位，或从已有诊断继续聊。</p>
            <div class="employment-actions">
              <button v-for="example in starters" :key="example" type="button" class="employment-button" @click="draft = example">
                {{ example }}
              </button>
            </div>
          </div>
          <article v-for="turn in current?.turns || []" :key="turn.id" class="employment-turn">
            <p class="employment-user">{{ turn.text }}</p>
            <section class="employment-answer">
              <strong>{{ turn.skill.name || '就业指导' }}</strong>
              <p v-if="turn.answer">{{ turn.answer }}</p>
              <p v-if="turn.status === 'pending'" role="status">{{ turn.answer ? '正在补充指导建议…' : '正在调用就业工具…' }}</p>
              <template v-else-if="turn.status !== 'complete'">
                <p role="status">这条回复未完成。</p>
                <button v-if="turn.id === latest?.id" class="employment-button" type="button" :disabled="busy" @click="retry(turn.id)">重试</button>
              </template>
              <details v-if="sources(turn).length || Object.keys(turn.evidence || {}).length">
                <summary>查看调用依据</summary>
                <ul>
                  <li v-for="tool in Object.keys(turn.evidence || {})" :key="tool">{{ toolLabels[tool] }}</li>
                  <li v-for="source in sources(turn)" :key="source.url">
                    <a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a> · {{ source.type }}
                  </li>
                </ul>
              </details>
              <RouterLink v-if="turn.evidence?.read_diagnosis?.record_id"
                :to="{ name: 'workspace-resume-detail', params: { recordId: turn.evidence.read_diagnosis.record_id } }">打开诊断与报告</RouterLink>
            </section>
          </article>
          <div ref="messageEnd"></div>
        </section>
        <form class="employment-compose" @submit.prevent="send">
          <div v-if="showContext" class="employment-context">
            <label>目标岗位<input v-model.trim="position" maxlength="60" placeholder="填写任意岗位" /></label>
            <label>地区<input v-model.trim="region" maxlength="30" placeholder="可选" /></label>
            <label>关联简历<select v-model="recordId"><option :value="null">未选择</option>
              <option v-for="record in resumes" :key="record.id" :value="record.id">{{ record.filename || '简历 ' + record.id }}</option>
            </select></label>
            <label>对比简历<select v-model="compareId"><option :value="null">未选择</option>
              <option v-for="record in resumes.filter((item) => item.id !== recordId)" :key="record.id" :value="record.id">{{ record.filename || '简历 ' + record.id }}</option>
            </select></label>
          </div>
          <textarea v-model="draft" aria-label="求职问题" placeholder="输入你的求职问题…" rows="3" maxlength="4000" />
          <div class="compose-actions">
            <button type="button" class="employment-button" :aria-expanded="showContext" @click="showContext = !showContext">
              {{ recordId ? '已关联简历 · 岗位设置' : '岗位与简历' }}
            </button>
            <label class="employment-button upload-button" :class="{ 'is-loading': uploadBusy }">
              <FileUp :size="16" />{{ uploadBusy ? '分析中…' : '上传简历' }}
              <input type="file" accept=".docx,.pdf,.txt,.doc" :disabled="uploadBusy" @change="upload" />
            </label>
            <select v-model="selectedSkill" aria-label="选择 Skill"><option value="">自动选择技能</option>
              <option v-for="skill in enabledSkills" :key="skill.slug" :value="skill.slug">{{ skill.name }}</option>
            </select>
            <button class="employment-primary send-button" type="submit"
              :disabled="!draft.trim() || busy || uploadBusy || latest?.status === 'pending'"><ArrowUp :size="18" />发送</button>
          </div>
        </form>
      </template>
    </main>
  </div>
</template>

<style scoped>
.employment-workbench { display: grid; grid-template-columns: minmax(165px, 225px) minmax(0, 1fr); min-height: calc(100dvh - 74px); border: 1px solid #dce4ec; border-radius: 16px; overflow: hidden; background: #fff; color: #172c41; }
.conversation-list { padding: 18px 12px; background: #f2f6fa; border-right: 1px solid #dce4ec; }
.new-thread, .employment-primary { display: inline-flex; align-items: center; justify-content: center; gap: 7px; color: #fff; background: #155966; border: 1px solid #155966; border-radius: 9px; padding: 8px 13px; font-weight: 650; }
.new-thread { width: 100%; }
.conversation-list h2 { margin: 22px 6px 7px; font-size: 13px; color: #496072; }
.thread-link { display: flex; align-items: center; gap: 8px; padding: 9px 7px; border-radius: 7px; text-decoration: none; color: #274253; }
.thread-link span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.thread-link.router-link-active, .thread-link:hover { background: #dbeaed; }
.thread-placeholder { padding-left: 8px; color: #53697b; font-size: 13px; }
.employment-main { display: flex; flex-direction: column; min-width: 0; }
.employment-header, .employment-header div, .employment-actions, .compose-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.employment-header { padding: 14px 20px; border-bottom: 1px solid #e7eef4; justify-content: space-between; }
.employment-header h1 { font-size: 18px; margin: 0; }
.employment-button { display: inline-flex; align-items: center; gap: 5px; padding: 7px 10px; border: 1px solid #cfdce6; border-radius: 8px; color: #264454; background: #fff; font-size: 13px; }
.employment-button:hover { background: #edf6f7; }
.employment-notice { margin: 10px 20px; padding: 8px 10px; border-radius: 6px; background: #fff2db; color: #58370f; }
.employment-messages { flex: 1; min-height: 275px; max-height: 61vh; overflow: auto; padding: 16px clamp(12px, 5vw, 72px); }
.employment-welcome { display: grid; justify-items: center; text-align: center; padding: 44px 12px; gap: 12px; }
.employment-welcome h2, .employment-welcome p { margin: 0; }
.employment-welcome p { color: #486478; }
.employment-welcome .employment-actions { justify-content: center; }
.employment-turn { margin: 7px 0 26px; }
.employment-user { width: fit-content; max-width: 88%; margin: 0 0 12px auto; background: #e4f1f3; padding: 9px 13px; border-radius: 12px 12px 3px 12px; white-space: pre-wrap; overflow-wrap: anywhere; }
.employment-answer { border-left: 2px solid #c9dce3; padding-left: 12px; overflow-wrap: anywhere; }
.employment-answer p { white-space: pre-wrap; line-height: 1.65; margin: 6px 0 12px; }
.employment-answer a { color: #12536b; }
.employment-answer details { margin: 8px 0; }
.employment-compose { margin: 8px clamp(10px, 4vw, 56px) 18px; padding: 10px; border: 1px solid #cfdce6; border-radius: 14px; background: #fbfdff; }
.employment-compose > textarea { display: block; margin: 6px 0; width: 100%; min-height: 66px; border: 0; resize: vertical; background: transparent; color: #172c41; }
.employment-context, .skill-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.employment-context label, .skill-form label:not(.inline-field) { display: grid; gap: 3px; font-size: 13px; }
.employment-context input, .employment-context select, .compose-actions select, .skill-form input:not([type='checkbox']), .skill-form textarea, .skill-import textarea { border: 1px solid #ccd9e3; border-radius: 7px; padding: 6px 8px; background: #fff; color: #172c41; min-width: 0; }
.send-button { margin-left: auto; }
.upload-button { position: relative; overflow: hidden; cursor: pointer; }
.upload-button input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.upload-button:focus-within { outline: 2px solid #166977; }
.is-loading, button:disabled { opacity: .55; cursor: not-allowed; }
.skill-editor { padding: 16px 20px; border-bottom: 1px solid #dce4ec; }
.skill-form { margin-top: 12px; }
.full-field { grid-column: 1 / -1; }
.skill-form fieldset label { display: inline-flex !important; align-items: center; gap: 4px; margin: 3px 9px 3px 0; }
.skill-import { margin-top: 10px; }
.skill-import textarea { display: block; width: 100%; margin: 8px 0; }
@media (max-width: 780px) {
  .employment-workbench { grid-template-columns: 1fr; }
  .conversation-list { display: flex; align-items: center; gap: 7px; overflow-x: auto; padding: 8px; border-right: none; border-bottom: 1px solid #dce4ec; }
  .conversation-list h2, .thread-placeholder { display: none; }
  .new-thread, .thread-link { flex: 0 0 auto; width: auto; max-width: 150px; }
  .employment-messages { max-height: 57vh; }
}
</style>
