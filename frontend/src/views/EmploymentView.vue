<script setup>
import {
  ArrowRight, ArrowUp, BriefcaseBusiness, FileText, GraduationCap, LayoutGrid, Menu,
  MessageSquare, MoreHorizontal, Paperclip, Plus, Search, Settings, Sparkles, UserRound, Wrench, X,
} from 'lucide-vue-next'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { analyzeResume, employmentApi, fetchHistory, fetchHistoryStatus } from '../api/client'
import brandLogo from '../assets/jianxi-logo.png'
import beianBadge from '../assets/beian-badge.png'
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
const importText = ref('')
const messageList = ref(null)
const historyOpen = ref(false)
const historySearch = ref('')
const historyButton = ref(null)
const historyCloseButton = ref(null)
const toolsDialog = ref(null)
const skillDialog = ref(null)
const memoryDialog = ref(null)
const threadDialog = ref(null)
const memoryState = ref({ enabled: false, items: [] })
const memoryDraft = ref(null)
const memoryMessage = ref('')
const memoryBusy = ref(false)
const clearMemory = ref(false)
const threadAction = ref(null)
const threadTitle = ref('')
const threadBusy = ref(false)
const threadError = ref('')
const removeLinkedMemories = ref(false)
const memoryLabels = { position: '目标岗位', region: '意向城市', stage: '求职阶段', experience: '实践摘要', guidance: '指导偏好' }
const linkedMemories = computed(() => memoryState.value.items.filter(
  (entry) => entry.source_conversation_id === threadAction.value?.entry.id,
))
const composer = ref(null)
const toolLabels = {
  search_jobs: '查岗位知识库',
  search_public_jobs: '联网查公开岗位',
  read_diagnosis: '读取简历诊断',
  compare_versions: '比较简历版本',
  prepare_interview: '生成面试题',
}
const starters = [
  { icon: BriefcaseBusiness, label: '了解岗位', prompt: '我想投设备维修，应该准备什么？' },
  { icon: FileText, label: '诊断简历', prompt: '根据我的简历找出最该补充的经历。' },
  { icon: GraduationCap, label: '练习面试', prompt: '我想练习目标岗位的面试。' },
]
const tools = [
  { heading: '分析与资料', entries: [
    ['workspace-analyze', '单份分析'], ['workspace-batch', '批量分析'], ['workspace-resumes', '简历空间'],
    ['workspace-jobs', '岗位库'], ['workspace-interview', '面试训练'],
  ] },
  { heading: '结果与进度', entries: [
    ['workspace-reports', '报告中心'], ['workspace-tasks', '任务中心'], ['dashboard', '数据概览'],
  ] },
]
const teacherTools = [['teacher-dashboard', '数据看板'], ['teacher-classes', '班级分析'], ['teacher-records', '学生概览']]
const adminTools = [['admin-users', '用户管理'], ['admin-jobs', '岗位模板'], ['admin-system', '系统管理']]
const filteredConversations = computed(() => {
  const query = historySearch.value.trim().toLowerCase()
  return conversations.value.filter((entry) => entry.title.toLowerCase().includes(query))
})
const activeResume = computed(() => resumes.value.find((record) => record.id === recordId.value))
const enabledSkills = computed(() => skills.value.filter((skill) => skill.enabled))
const latest = computed(() => current.value?.turns.at(-1))
const emptySkill = () => ({ slug: '', name: '', description: '', instructions: '', keywords: [], tools: [], enabled: true })
const skillForm = ref(emptySkill())
let requestGeneration = 0
let pollTimer
let submittedPosition
const mobileLayout = window.matchMedia('(max-width: 760px)')

function closeHistory(restoreFocus = false) {
  historyOpen.value = false
  if (restoreFocus) void nextTick(() => historyButton.value?.focus())
}

async function openHistory() {
  historyOpen.value = true
  await nextTick()
  historyCloseButton.value?.focus()
}

function handleLayoutChange(event) {
  if (!event.matches) closeHistory()
}

function startWith(prompt) {
  if (!platform.auth.authenticated) {
    closeHistory()
    void platform.openAuthPanel('login', false)
    return
  }
  draft.value = prompt
  composer.value?.focus()
}

function sendShortcut(event) {
  if ((event.ctrlKey || event.metaKey) && !event.isComposing) {
    event.preventDefault()
    void send()
  }
}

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
    memoryState.value = { enabled: false, items: [] }
    return
  }
  try {
    const [threads, definitions, records, memory] = await Promise.all([
      employmentApi.conversations(), employmentApi.skills(), fetchHistory({ limit: 100, includeTotal: false }),
      employmentApi.memories(),
    ])
    if (generation !== requestGeneration) return
    conversations.value = threads
    skills.value = definitions
    resumes.value = readyRecords(records)
    memoryState.value = memory
    if (route.params.conversationId) {
      await refreshThread(Number(route.params.conversationId), generation, true)
    }
  } catch (error) {
    if (generation === requestGeneration) showError(error)
  }
}

async function openThreadActions(entry) {
  threadTitle.value = entry.title
  threadAction.value = { entry, mode: 'menu' }
  removeLinkedMemories.value = false
  threadError.value = ''
  threadDialog.value.showModal()
}

async function chooseThreadAction(mode) {
  threadError.value = ''
  if (mode === 'delete') {
    threadBusy.value = true
    try {
      memoryState.value = await employmentApi.memories()
    } catch (error) {
      threadError.value = error.message
      return
    } finally {
      threadBusy.value = false
    }
  }
  threadAction.value = { ...threadAction.value, mode }
}

async function finishThreadAction() {
  const { entry, mode } = threadAction.value
  threadBusy.value = true
  threadError.value = ''
  try {
    if (mode === 'rename') {
      const renamed = await employmentApi.rename(entry.id, threadTitle.value)
      if (current.value?.id === entry.id) current.value.title = renamed.title
      await refreshSidebar()
    } else {
      await employmentApi.deleteConversation(entry.id, removeLinkedMemories.value)
      conversations.value = conversations.value.filter((row) => row.id !== entry.id)
      if (Number(route.params.conversationId) === entry.id) {
        await router.replace({ name: 'employment', params: { conversationId: '' } })
      }
      memoryState.value = await employmentApi.memories()
    }
    threadDialog.value.close()
  } catch (error) {
    threadError.value = error.message
  } finally {
    threadBusy.value = false
  }
}

async function openMemory() {
  memoryDraft.value = null
  clearMemory.value = false
  memoryMessage.value = ''
  memoryDialog.value.showModal()
  try {
    memoryState.value = await employmentApi.memories()
  } catch (error) {
    memoryMessage.value = error.message
  }
}

async function changeMemory(action) {
  if (memoryBusy.value) return
  memoryBusy.value = true
  memoryMessage.value = ''
  try {
    await action()
    memoryState.value = await employmentApi.memories()
    memoryDraft.value = null
    clearMemory.value = false
  } catch (error) {
    memoryMessage.value = error.message
    if (!memoryDialog.value.open) showError(error)
  } finally {
    memoryBusy.value = false
  }
}

function confirmMemory(turn, proposed) {
  return changeMemory(() => employmentApi.saveMemory({ ...proposed, source_turn_id: turn.id }))
}

async function refreshThread(id, generation, initial = false) {
  const thread = await employmentApi.detail(id)
  if (generation !== requestGeneration) return
  const list = messageList.value
  const following = initial || !list || list.scrollHeight - list.scrollTop - list.clientHeight < 100
  const previousPosition = current.value?.turns.at(-1)?.context?.position
  const lastTurn = thread.turns.at(-1)
  current.value = thread
  if (initial) restoreSettings(thread)
  if (lastTurn?.status === 'pending') {
    clearTimeout(pollTimer)
    pollTimer = setTimeout(async () => {
      try {
        await refreshThread(id, generation)
      } catch (error) {
        if (generation === requestGeneration) showError(error)
      }
    }, 900)
  } else if (lastTurn?.context?.position) {
    const sentPosition = submittedPosition?.id === id ? submittedPosition.position : previousPosition
    if (!position.value || position.value === sentPosition) position.value = lastTurn.context.position
  }
  await nextTick()
  if (following && messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight
}

async function createConversation() {
  const item = await employmentApi.create()
  await router.push({ name: 'employment', params: { conversationId: item.id } })
  return item.id
}

async function newConversation() {
  if (busy.value) return
  busy.value = true
  notice.value = ''
  try {
    await createConversation()
    closeHistory()
    await nextTick()
    composer.value?.focus()
  } catch (error) {
    showError(error)
  } finally {
    busy.value = false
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
  if (!text || busy.value || uploadBusy.value || latest.value?.status === 'pending') return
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
    submittedPosition = { id, position: context.position }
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

watch(() => [platform.auth.authenticated, route.params.conversationId], () => {
  if (!busy.value) draft.value = ''
  closeHistory()
  showContext.value = false
  notice.value = ''
  if (!platform.auth.authenticated) skillDialog.value?.close()
  if (!platform.auth.authenticated) memoryDialog.value?.close()
  void initialize()
}, { immediate: true })
onMounted(() => mobileLayout.addEventListener('change', handleLayoutChange))
onBeforeUnmount(() => {
  mobileLayout.removeEventListener('change', handleLayoutChange)
  requestGeneration += 1
  clearTimeout(pollTimer)
})
</script>

<template>
  <div class="employment-workbench" :class="{ 'history-open': historyOpen }" @keydown.esc="historyOpen && closeHistory(true)">
    <button v-if="historyOpen" type="button" class="history-backdrop" aria-label="关闭历史面板" @click="closeHistory(true)" />
    <aside id="employment-history" class="conversation-list" aria-label="对话历史">
      <RouterLink class="employment-brand" :to="{ name: 'employment' }">
        <img :src="brandLogo" alt="" width="36" height="36" />
        <span><strong>职途智诊</strong><small>就业指导工作台</small></span>
      </RouterLink>
      <button ref="historyCloseButton" class="history-close" type="button" aria-label="关闭对话历史" @click="closeHistory(true)"><X :size="20" /></button>
      <button type="button" class="new-thread" :disabled="busy"
        @click="platform.auth.authenticated ? newConversation() : startWith('')">
        <Plus :size="18" />新建对话
      </button>
      <div class="history-heading">
        <h2>历史对话</h2>
        <label v-if="conversations.length" class="history-filter">
          <Search :size="15" aria-hidden="true" /><input v-model="historySearch" aria-label="搜索历史对话" placeholder="搜索历史" />
        </label>
      </div>
      <nav class="thread-items" aria-label="历史对话列表">
        <div v-for="entry in filteredConversations" :key="entry.id" class="thread-row">
          <RouterLink :to="{ name: 'employment', params: { conversationId: entry.id } }" class="thread-link"
            @click="closeHistory()">
            <MessageSquare :size="15" /><span :title="entry.title">{{ entry.title }}</span>
          </RouterLink>
          <button type="button" class="thread-more" :aria-label="'管理对话：' + entry.title" @click="openThreadActions(entry)">
            <MoreHorizontal :size="18" />
          </button>
        </div>
        <p v-if="!filteredConversations.length" class="thread-placeholder">
          {{ historySearch ? '没有匹配的对话' : platform.auth.authenticated ? '还没有对话' : '登录后查看历史' }}
        </p>
      </nav>
        <button v-if="platform.auth.authenticated" class="employment-account" type="button" @click="openMemory">
          <Settings :size="17" /><span>求职记忆</span>
        </button>
      <button class="employment-account" type="button" @click="closeHistory(); platform.openAuthPanel('login', false)">
        <UserRound :size="18" /><span>{{ platform.auth.authenticated ? platform.currentIdentityLabel : '登录 / 注册' }}</span>
      </button>
    </aside>

    <main class="employment-main" :inert="historyOpen">
      <header class="employment-header">
        <div class="employment-header-title">
          <button ref="historyButton" class="history-toggle" type="button" aria-label="打开对话历史"
            aria-controls="employment-history" :aria-expanded="historyOpen" @click="openHistory">
            <Menu :size="20" />
          </button>
          <h1>就业指导</h1><span v-if="current && current.turns.length">{{ current.title }}</span>
        </div>
        <button type="button" class="employment-button platform-tools" aria-haspopup="dialog" @click="toolsDialog.showModal()">
          <LayoutGrid :size="16" />平台工具
        </button>
      </header>
      <p v-if="notice || platform.error" class="employment-notice" role="status">
        {{ notice || platform.error }}
        <button type="button" aria-label="关闭提示" @click="notice = ''; platform.clearError()"><X :size="16" /></button>
      </p>

      <dialog ref="toolsDialog" class="employment-dialog" aria-labelledby="employment-tools-title"
        @click.self="toolsDialog.close()">
        <div class="employment-dialog-body">
          <div class="dialog-heading">
            <h2 id="employment-tools-title">平台工具</h2>
            <button class="employment-button" type="button" aria-label="关闭平台工具" @click="toolsDialog.close()"><X :size="18" /></button>
          </div>
          <nav class="tools-groups" aria-label="平台工具分类">
            <section v-for="group in tools" :key="group.heading">
              <h3>{{ group.heading }}</h3>
              <RouterLink v-for="[name, label] in group.entries" :key="name" :to="{ name }">{{ label }}<ArrowRight :size="14" /></RouterLink>
            </section>
            <section v-if="platform.isTeacherOrAdmin">
              <h3>教师指导</h3>
              <RouterLink v-for="[name, label] in teacherTools" :key="name" :to="{ name }">{{ label }}<ArrowRight :size="14" /></RouterLink>
            </section>
            <section v-if="platform.isAdmin">
              <h3>管理后台</h3>
              <RouterLink v-for="[name, label] in adminTools" :key="name" :to="{ name }">{{ label }}<ArrowRight :size="14" /></RouterLink>
              <button type="button" @click="toolsDialog.close(); skillDialog.showModal()"><Wrench :size="15" />技能管理</button>
            </section>
          </nav>
          <button class="employment-button tool-settings" type="button" @click="toolsDialog.close(); platform.openSettingsPanel()">
            <Settings :size="16" />设置
          </button>
          <button v-if="platform.auth.authenticated" class="employment-button tool-settings" type="button"
            @click="toolsDialog.close(); openMemory()"><Sparkles :size="16" />求职记忆</button>
        </div>
      </dialog>

      <dialog ref="threadDialog" aria-labelledby="thread-dialog-title" class="employment-dialog thread-dialog">
        <div v-if="threadAction" class="employment-dialog-body">
          <div class="dialog-heading">
            <h2 id="thread-dialog-title">{{ { menu: '管理对话', rename: '重命名对话', delete: '删除对话' }[threadAction.mode] }}</h2>
            <button type="button" class="employment-button" aria-label="关闭对话操作" @click="threadDialog.close()"><X :size="16" /></button>
          </div>
          <p v-if="threadError" class="skill-notice" role="alert">{{ threadError }}</p>
          <div v-if="threadAction.mode === 'menu'" class="employment-actions">
            <button class="employment-button" type="button" :disabled="threadBusy" @click="chooseThreadAction('rename')">重命名</button>
            <button class="employment-button danger-action" type="button" :disabled="threadBusy" @click="chooseThreadAction('delete')">删除对话</button>
          </div>
          <form v-else class="thread-form" @submit.prevent="finishThreadAction">
            <label v-if="threadAction.mode === 'rename'">对话标题<input v-model.trim="threadTitle" required maxlength="80" /></label>
            <template v-else>
              <p>将删除「{{ threadAction.entry.title }}」及其中的消息，无法撤销。简历和报告仍保存在原处。</p>
              <label v-if="linkedMemories.length" class="memory-checkbox">
                <input v-model="removeLinkedMemories" type="checkbox" />同时删除这段对话保存的求职记忆
              </label>
              <ul v-if="linkedMemories.length"><li v-for="entry in linkedMemories" :key="entry.id">{{ entry.content }}</li></ul>
            </template>
            <div class="employment-actions">
              <button type="button" class="employment-button" :disabled="threadBusy" @click="threadDialog.close()">取消</button>
              <button type="submit" class="employment-button" :class="{ 'danger-action': threadAction.mode === 'delete' }"
                :disabled="threadBusy">{{ threadAction.mode === 'delete' ? '确认删除对话' : '保存标题' }}</button>
            </div>
          </form>
        </div>
      </dialog>

      <dialog ref="memoryDialog" aria-labelledby="memory-dialog-title" class="employment-dialog">
        <section class="employment-dialog-body memory-panel">
          <div class="dialog-heading">
            <h2 id="memory-dialog-title">求职记忆</h2>
            <button type="button" class="employment-button" aria-label="关闭求职记忆" @click="memoryDialog.close()"><X :size="18" /></button>
          </div>
          <p>只保存你确认过的求职偏好和脱敏经历。关闭后暂停使用和添加，已有条目仍可删除。</p>
          <label class="memory-checkbox">
            <input type="checkbox" :checked="memoryState.enabled" :disabled="memoryBusy"
              @change="changeMemory(() => employmentApi.memorySetting($event.target.checked))" />启用求职记忆
          </label>
          <p v-if="memoryMessage" role="alert" class="skill-notice">{{ memoryMessage }}</p>
          <ul v-if="memoryState.items.length" class="memory-list">
            <li v-for="entry in memoryState.items" :key="entry.id">
              <div><strong>{{ memoryLabels[entry.kind] }}</strong><p>{{ entry.content }}</p></div>
              <div class="employment-actions">
                <button v-if="memoryState.enabled" type="button" class="employment-button"
                  :aria-label="'编辑' + memoryLabels[entry.kind]" @click="memoryDraft = { kind: entry.kind, content: entry.content }">编辑</button>
                <button type="button" class="employment-button" :disabled="memoryBusy"
                  :aria-label="'删除' + memoryLabels[entry.kind]" @click="changeMemory(() => employmentApi.deleteMemory(entry.id))">删除</button>
              </div>
            </li>
          </ul>
          <p v-else>还没有保存的记忆。可以在对话里说「记住目标岗位：软件测试」。</p>
          <form v-if="memoryDraft && memoryState.enabled" class="thread-form"
            @submit.prevent="changeMemory(() => employmentApi.saveMemory(memoryDraft))">
            <label>类别<select v-model="memoryDraft.kind">
              <option v-for="(label, kind) in memoryLabels" :key="kind" :value="kind">{{ label }}</option>
            </select></label>
            <label>记忆内容<input v-model.trim="memoryDraft.content" maxlength="180" required /></label>
            <div class="employment-actions">
              <button class="employment-button" type="submit" :disabled="memoryBusy">保存记忆</button>
              <button class="employment-button" type="button" @click="memoryDraft = null">取消编辑</button>
            </div>
          </form>
          <div class="employment-actions">
            <button v-if="memoryState.enabled && !memoryDraft" type="button" class="employment-button"
              @click="memoryDraft = { kind: 'position', content: '' }">添加记忆</button>
            <button v-if="memoryState.items.length && !clearMemory" type="button" class="employment-button"
              @click="clearMemory = true">清空记忆</button>
            <button v-if="clearMemory" type="button" class="employment-button danger-action" :disabled="memoryBusy"
              @click="changeMemory(() => employmentApi.deleteMemory())">确认清空全部记忆</button>
            <button v-if="clearMemory" type="button" class="employment-button" @click="clearMemory = false">取消清空</button>
          </div>
        </section>
      </dialog>

      <dialog v-if="platform.isAdmin" ref="skillDialog" class="employment-dialog" aria-labelledby="employment-skills-title"
        @click.self="skillDialog.close()">
      <section class="employment-dialog-body skill-editor">
        <div class="dialog-heading">
          <h2 id="employment-skills-title">技能管理</h2>
          <button class="employment-button" type="button" aria-label="关闭技能管理" @click="skillDialog.close()"><X :size="18" /></button>
        </div>
        <p v-if="notice" class="skill-notice" role="status">{{ notice }}</p>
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
      </dialog>

      <section ref="messageList" class="employment-messages" aria-label="对话内容">
        <div v-if="!current?.turns.length" class="employment-welcome">
          <div class="welcome-icon"><Sparkles :size="25" stroke-width="1.8" /></div>
          <h2>{{ platform.auth.authenticated ? '今天想解决哪个求职问题？' : '从一个求职问题开始' }}</h2>
          <p>问岗位要求、诊断简历，或者为下一场面试做准备。</p>
          <div class="starter-grid">
            <button v-for="example in starters" :key="example.label" type="button" @click="startWith(example.prompt)">
              <component :is="example.icon" :size="18" />
              <span>{{ example.label }}</span><ArrowRight :size="16" />
            </button>
          </div>
          <button v-if="!platform.auth.authenticated" class="employment-primary" type="button"
            @click="platform.openAuthPanel('login', false)">登录后开始<ArrowRight :size="16" /></button>
        </div>
        <div v-else class="message-column">
          <article v-for="turn in current?.turns || []" :key="turn.id" class="employment-turn">
            <p class="employment-user">{{ turn.text }}</p>
            <section class="employment-answer">
              <div class="answer-author"><Sparkles :size="16" /><strong>{{ turn.skill.name || '就业指导' }}</strong></div>
              <p v-if="turn.answer">{{ turn.answer }}</p>
              <div v-for="proposed in (turn.memory_proposal ? [turn.memory_proposal] : turn.memory_proposals || [])"
                :key="proposed.kind" class="memory-card">
                <strong>{{ memoryLabels[proposed.kind] }}</strong><p>{{ proposed.content }}</p>
                <span v-if="memoryState.items.some((entry) => entry.kind === proposed.kind && entry.content === proposed.content)">已保存</span>
                <button v-else-if="memoryState.enabled" type="button" class="employment-button" :disabled="memoryBusy"
                  @click="confirmMemory(turn, proposed)">确认保存记忆</button>
              </div>
              <details v-if="turn.memory_used?.length">
                <summary>本轮参考了求职记忆</summary>
                <ul><li v-for="entry in turn.memory_used" :key="entry.id">{{ memoryLabels[entry.kind] }} · {{ entry.content }}</li></ul>
              </details>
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
        </div>
      </section>
      <div v-if="platform.auth.authenticated" class="composer-region">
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
          <textarea ref="composer" v-model="draft" aria-label="求职问题" placeholder="例如，我想投设备维修，简历怎么改？"
            rows="2" maxlength="4000" @keydown.enter="sendShortcut" />
          <div class="compose-actions">
            <label class="employment-button upload-button" :class="{ 'is-loading': uploadBusy }">
              <Paperclip :size="16" />{{ uploadBusy ? '分析中…' : '上传简历' }}
              <input type="file" aria-label="上传简历" accept=".docx,.pdf" :disabled="uploadBusy" @change="upload" />
            </label>
            <label class="skill-picker"><Sparkles :size="15" aria-hidden="true" />
              <select v-model="selectedSkill" aria-label="选择 Skill"><option value="">自动选技能</option>
                <option v-for="skill in enabledSkills" :key="skill.slug" :value="skill.slug">{{ skill.name }}</option>
              </select>
            </label>
            <button type="button" class="employment-button context-button" :aria-expanded="showContext"
              @click="showContext = !showContext">{{ recordId ? '已关联简历' : '岗位与简历' }}</button>
            <button class="employment-primary send-button" type="submit"
              :disabled="!draft.trim() || busy || uploadBusy || latest?.status === 'pending'"><ArrowUp :size="18" />发送</button>
          </div>
          <div v-if="activeResume || position" class="composer-context" aria-label="当前对话依据">
            <span v-if="activeResume" :title="activeResume.filename"><FileText :size="13" />{{ activeResume.filename }}</span>
            <span v-if="position"><BriefcaseBusiness :size="13" />{{ position }}</span>
          </div>
        </form>
      </div>
      <footer class="employment-footer" aria-label="备案信息">
        <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">陕ICP备2026002284号-3</a>
        <span><img :src="beianBadge" alt="" width="12" height="12" />陕公网安备61012402000330号</span>
      </footer>
    </main>
  </div>
</template>

<style scoped>
.employment-workbench {
  --ink: #172940;
  --muted: #526479;
  --accent: #2359a2;
  --line: #dce5ef;
  display: grid;
  grid-template-columns: 252px minmax(0, 1fr);
  height: 100dvh;
  min-height: 330px;
  background: #f9fbfd;
  color: var(--ink);
}
.conversation-list {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 12px;
  padding: 19px 13px 12px;
  background: #eef3f8;
  border-right: 1px solid var(--line);
}
.employment-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 2px 7px 11px;
  color: var(--ink);
  text-decoration: none;
}
.employment-brand img { border-radius: 9px; }
.employment-brand span { display: grid; line-height: 1.45; }
.employment-brand strong { font-size: 16px; }
.employment-brand small { color: var(--muted); font-size: 12px; }
.new-thread, .employment-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 40px;
  padding: 7px 13px;
  color: #fff;
  background: var(--accent);
  border: 1px solid var(--accent);
  border-radius: 9px;
  font-weight: 650;
}
.new-thread { justify-content: flex-start; }
.new-thread:hover, .employment-primary:hover { background: #1a4a8c; }
.history-heading { display: grid; gap: 8px; margin: 5px 2px 0; }
.history-heading h2 { margin: 0; color: var(--muted); font-size: 12px; font-weight: 700; }
.history-filter { display: flex; align-items: center; gap: 7px; padding: 5px 8px; border: 1px solid var(--line); border-radius: 8px; color: var(--muted); background: #fff; }
.history-filter input { width: 100%; min-width: 0; border: 0; background: transparent; color: var(--ink); }
.thread-items { flex: 1; min-height: 0; overflow-y: auto; }
.thread-row { display: flex; align-items: center; gap: 3px; }
.thread-row .thread-link { flex: 1; min-width: 0; }
.thread-more { display: grid; place-items: center; width: 31px; height: 32px; flex-shrink: 0; border: 0; border-radius: 6px; color: var(--muted); background: transparent; }
.thread-more:hover { background: #dbe7f5; }
.thread-link, .employment-account {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 39px;
  padding: 7px 9px;
  border-radius: 7px;
  color: var(--ink);
  text-decoration: none;
}
.thread-link svg, .employment-account svg { flex-shrink: 0; }
.thread-link span, .employment-account span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.thread-link.router-link-exact-active, .thread-link:hover { background: #dbe7f5; }
.thread-placeholder { margin: 5px 8px; color: var(--muted); font-size: 13px; }
.employment-account { width: 100%; border: 1px solid var(--line); background: #f8fbff; text-align: left; }
.history-toggle, .history-close, .history-backdrop { display: none; }

.employment-main { display: flex; flex-direction: column; min-height: 0; min-width: 0; background: #fff; }
.employment-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 13px clamp(14px, 3vw, 32px); border-bottom: 1px solid #e8edf3; }
.employment-header-title { display: flex; align-items: center; gap: 11px; min-width: 0; }
.employment-header h1 { font-size: 17px; white-space: nowrap; margin: 0; }
.employment-header-title > span { color: var(--muted); font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; border-left: 1px solid var(--line); padding-left: 11px; }
.employment-button { display: inline-flex; align-items: center; gap: 6px; min-height: 34px; padding: 5px 9px; border: 1px solid var(--line); border-radius: 8px; color: #304963; background: #fff; font-size: 13px; }
.employment-button:hover, .employment-account:hover { background: #edf4fb; }
.platform-tools { flex-shrink: 0; }
.employment-notice { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 8px clamp(12px, 4vw, 35px) 0; padding: 8px 11px; border-radius: 8px; background: #fff2dc; color: #68471c; }
.employment-notice button { padding: 2px; border: 0; background: transparent; color: inherit; }

.employment-messages { flex: 1; min-height: 0; overflow-y: auto; padding: 14px clamp(16px, 5vw, 64px); }
.employment-welcome { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 100%; padding: clamp(20px, 7vh, 72px) 0 14px; gap: 14px; text-align: center; }
.welcome-icon { display: grid; place-items: center; width: 52px; height: 52px; border: 1px solid #dce8f6; border-radius: 15px; color: var(--accent); background: #ecf4ff; }
.employment-welcome h2 { margin: 0; font-size: clamp(21px, 4vw, 33px); line-height: 1.28; }
.employment-welcome p { margin: 0; color: var(--muted); }
.starter-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; width: min(100%, 620px); margin: 5px 0; }
.starter-grid button { display: flex; align-items: center; gap: 7px; min-width: 0; min-height: 48px; padding: 9px 11px; border: 1px solid var(--line); border-radius: 10px; background: #fafcff; color: #27435d; text-align: left; }
.starter-grid button:hover { background: #eaf3ff; border-color: #b7cde9; }
.starter-grid button svg:first-child { flex-shrink: 0; color: var(--accent); }
.starter-grid button svg:last-child { margin-left: auto; color: var(--muted); }
.message-column { width: min(100%, 785px); margin: 10px auto; }
.employment-turn { margin-bottom: 28px; }
.employment-user { width: fit-content; max-width: 86%; margin: 0 0 16px auto; background: #eaf2ff; padding: 9px 13px; border-radius: 13px 13px 4px 13px; white-space: pre-wrap; overflow-wrap: anywhere; }
.employment-answer { overflow-wrap: anywhere; }
.answer-author { display: flex; align-items: center; gap: 7px; color: #245288; }
.employment-answer p { white-space: pre-wrap; line-height: 1.65; margin: 7px 0 12px; }
.employment-answer a { color: #1c5297; }
.employment-answer details { width: fit-content; max-width: 100%; margin: 9px 0; padding: 6px 10px; border-radius: 7px; background: #f0f5fa; }
.employment-answer ul { padding-left: 20px; }

.composer-region { flex-shrink: 0; padding: 7px clamp(12px, 4vw, 52px) 5px; }
.employment-compose { width: min(100%, 825px); margin: 0 auto; padding: 9px 11px; border: 1px solid #c8d7e9; border-radius: 15px; background: #fff; box-shadow: 0 7px 24px #173c6c12; }
.employment-compose:focus-within { border-color: #7da6d8; }
.employment-compose > textarea { display: block; width: 100%; min-height: 52px; margin: 4px 0 8px; padding: 3px 4px; border: 0; resize: vertical; max-height: 22vh; background: transparent; color: var(--ink); }
.compose-actions, .employment-actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.employment-context, .skill-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.employment-context { padding: 4px 0 9px; border-bottom: 1px solid var(--line); }
.employment-context label, .skill-form label:not(.inline-field) { display: grid; min-width: 0; gap: 3px; font-size: 13px; }
.employment-context input, .employment-context select, .skill-form input:not([type='checkbox']), .skill-form textarea, .skill-import textarea { border: 1px solid var(--line); border-radius: 7px; padding: 6px 8px; background: #fff; color: var(--ink); min-width: 0; }
.skill-picker { display: inline-flex; align-items: center; gap: 4px; min-width: 0; min-height: 34px; padding-left: 7px; border: 1px solid var(--line); border-radius: 8px; color: #304963; }
.skill-picker select { min-width: 0; max-width: 122px; border: 0; padding: 5px 3px; background: transparent; color: inherit; font-size: 13px; }
.send-button { min-height: 34px; margin-left: auto; }
.upload-button { position: relative; overflow: hidden; cursor: pointer; }
.upload-button input { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; }
.upload-button:focus-within { outline: 2px solid var(--accent); }
.is-loading, button:disabled { opacity: .55; cursor: not-allowed; }
.composer-context { display: flex; flex-wrap: wrap; gap: 5px 8px; padding-top: 6px; }
.composer-context span { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; overflow-wrap: anywhere; background: #f0f5fb; border-radius: 5px; padding: 2px 6px; color: #405879; font-size: 12px; }
.employment-footer { display: flex; justify-content: center; flex-wrap: wrap; gap: 3px 11px; padding: 4px 7px 7px; font-size: 10px; color: #5b6d81; }
.employment-footer a { color: inherit; }
.employment-footer span { display: inline-flex; align-items: center; gap: 3px; }

.employment-dialog { width: min(92vw, 640px); max-height: min(88dvh, 670px); padding: 0; overflow: auto; border: 1px solid var(--line); border-radius: 15px; background: #fff; color: var(--ink); box-shadow: 0 24px 64px #172b4652; }
.employment-dialog::backdrop { background: #182e4c66; }
.employment-dialog-body { padding: clamp(13px, 3vw, 23px); }
.thread-dialog { max-width: 435px; }
.thread-form { display: grid; gap: 10px; margin: 8px 0; }
.thread-form label:not(.memory-checkbox) { display: grid; gap: 4px; }
.thread-form input:not([type='checkbox']), .thread-form select { min-width: 0; padding: 6px 8px; border: 1px solid var(--line); border-radius: 7px; }
.thread-form p, .thread-form ul { margin: 0; }
.memory-checkbox { display: flex; align-items: center; gap: 7px; }
.memory-list { display: grid; gap: 6px; padding: 0; list-style: none; }
.memory-list li { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; padding: 8px; border: 1px solid var(--line); border-radius: 8px; overflow-wrap: anywhere; }
.memory-list li p { margin: 3px 0; }
.memory-card { max-width: 480px; padding: 10px 13px; border: 1px solid var(--line); border-radius: 9px; background: #f6faff; }
.danger-action { color: #9a2222; border-color: #efcece; }
.dialog-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 11px; }
.dialog-heading h2 { font-size: 20px; margin: 0; }
.tools-groups { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px; }
.tools-groups section { display: flex; flex-direction: column; padding: 7px 9px; border: 1px solid var(--line); border-radius: 9px; }
.tools-groups h3 { margin: 0 0 4px; font-size: 12px; color: var(--muted); }
.tools-groups a, .tools-groups button { display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 6px; padding: 7px 5px; border: 0; border-radius: 6px; color: var(--ink); background: transparent; text-decoration: none; text-align: left; }
.tools-groups button { justify-content: flex-start; }
.tools-groups a:hover, .tools-groups button:hover { background: #edf4fb; }
.tool-settings { margin-top: 11px; }
.skill-form { margin-top: 12px; }
.skill-notice { color: #245288; margin: 6px 0 10px; }
.full-field { grid-column: 1 / -1; min-width: 0; }
.skill-form fieldset label { display: inline-flex !important; align-items: center; gap: 4px; margin: 3px 9px 3px 0; }
.skill-import { margin-top: 10px; }
.skill-import textarea { display: block; width: 100%; margin: 8px 0; }

@media (max-width: 760px) {
  .employment-workbench { grid-template-columns: minmax(0, 1fr); }
  .employment-header { padding: 8px 10px; }
  .employment-header-title { gap: 7px; }
  .history-toggle, .history-close { display: inline-grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 8px; background: #fff; color: var(--ink); }
  .conversation-list { display: none; position: fixed; inset: 0 auto 0 0; z-index: 51; width: min(292px, 80vw); box-shadow: 8px 0 24px #172b4640; }
  .history-open .conversation-list { display: flex; }
  .history-close { position: absolute; top: 17px; right: 12px; }
  .history-open .history-backdrop { display: block; position: fixed; inset: 0; z-index: 50; border: 0; background: #182e4c66; }
  .employment-header-title > span { display: none; }
  .employment-welcome { padding-top: 12px; gap: 10px; }
  .starter-grid button { justify-content: center; font-size: 13px; padding: 7px 4px; }
  .starter-grid button svg:last-child { display: none; }
  .composer-region { padding-inline: 8px; }
  .employment-compose { padding: 6px; }
  .compose-actions { gap: 4px; }
  .compose-actions .employment-button, .skill-picker select { font-size: 12px; padding-inline: 5px; }
  .skill-picker { padding-left: 4px; }
  .send-button { font-size: 12px; padding-inline: 6px; }
}
@media (max-width: 370px) {
  .skill-picker > svg, .send-button > svg { display: none; }
}
</style>
