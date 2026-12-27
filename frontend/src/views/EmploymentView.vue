<script setup>
import {
  ArrowRight, ArrowUp, BriefcaseBusiness, Check, ChevronDown, FileText, Globe, GraduationCap, LayoutGrid, Menu,
  Brain, MessageSquare, MoreHorizontal, Paperclip, Plus, Search, Settings, Sparkles, Upload, UserRound, Wrench, X,
} from 'lucide-vue-next'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { analyzeResume, employmentApi, fetchHistory, fetchHistoryStatus, rewriteReportUrl } from '../api/client'
import brandLogo from '../assets/jianxi-logo.png'
import beianBadge from '../assets/beian-badge.png'
import ReassessmentCard from '../components/ReassessmentCard.vue'
import RoleEvidenceCard from '../components/RoleEvidenceCard.vue'
import EmploymentReply from '../components/EmploymentReply.vue'
import { usePlatform } from '../stores/platform'
import { visibleWorkspaceGroups } from '../workspaceNavigation'

const platform = usePlatform()
const router = useRouter()
const route = useRoute()
const conversations = ref([])
const current = ref(null)
const draft = ref('')
const documentFiles = ref([])
const documentConfirmed = ref(false)
const dragDepth = ref(0)
const position = ref('')
const region = ref('')
const recordId = ref(null)
const compareId = ref(null)
const selectedSkill = ref('')
const webEnabled = ref(true)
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
const skillNotice = ref('')
const memoryDialog = ref(null)
const threadDialog = ref(null)
const reassessmentDialog = ref(null)
const revisionFile = ref(null)
const memoryState = ref({ enabled: false, items: [] })
const memoryDraft = ref(null)
const checkpointDraft = ref(null)
const memoryMessage = ref('')
const memoryBusy = ref(false)
const clearMemory = ref(false)
const threadAction = ref(null)
const threadTitle = ref('')
const threadBusy = ref(false)
const threadError = ref('')
const removeLinkedMemories = ref(false)
const memoryLabels = { position: '目标岗位', region: '意向城市', stage: '求职阶段', experience: '实践摘要', guidance: '指导偏好' }
const checkpoints = computed(() => memoryState.value.checkpoints || [])
const linkedMemories = computed(() => [...memoryState.value.items, ...checkpoints.value].filter(
  (entry) => entry.source_conversation_id === threadAction.value?.entry.id,
))
const composer = ref(null)
const threadLoading = ref(false)
const threadLoadError = ref('')
const profileLoading = ref(false)
const toolLabels = {
  search_jobs: '查岗位知识库',
  search_public_jobs: '联网查公开岗位',
  read_diagnosis: '读取简历诊断',
  compare_versions: '比较简历版本',
  prepare_interview: '生成面试题',
  read_document: '阅读文档',
  search_public_web: '检索公开资料',
  read_public_page: '阅读公开网页',
  export_word: '整理 Word',
  export_xlsx: '整理 Excel',
  export_pptx: '制作 PPT',
  get_resume_report: '获取原诊断报告',
}
const downloads = [
  { tool: 'export_word', format: 'word', label: '下载 Word' },
  { tool: 'export_xlsx', format: 'xlsx', label: '下载 Excel' },
  { tool: 'export_pptx', format: 'pptx', label: '下载 PPT' },
]
const starters = [
  { icon: BriefcaseBusiness, label: '了解岗位', detail: '查任职要求和公开来源', prompt: '我想投设备维修，应该准备什么？' },
  { icon: FileText, label: '诊断简历', detail: '定位经历缺口，给出改写建议', prompt: '根据我的简历找出最该补充的经历。', needsResume: true },
  { icon: GraduationCap, label: '练习面试', detail: '按目标岗位生成练习题', prompt: '我想练习目标岗位的面试。' },
]
const tools = computed(() => visibleWorkspaceGroups(platform))
const accountId = computed(() => platform.auth.authenticated ? platform.auth.user?.id ?? platform.auth.user?.username : null)
const filteredConversations = computed(() => {
  const query = historySearch.value.trim().toLowerCase()
  return conversations.value.filter((entry) => entry.title.toLowerCase().includes(query))
})
const activeResume = computed(() => resumes.value.find((record) => record.id === recordId.value))
const enabledSkills = computed(() => skills.value.filter((skill) => skill.enabled))
const latest = computed(() => current.value?.turns.at(-1))
const attachedNames = computed(() => {
  const context = latest.value?.context
  return context?.document_names ?? (context?.document_name ? [context.document_name] : [])
})
const canSend = computed(() =>
  Boolean(draft.value.trim() || documentFiles.value.length) &&
  (!documentFiles.value.length || documentConfirmed.value) &&
  !busy.value && !uploadBusy.value && !threadLoading.value && !threadLoadError.value &&
  latest.value?.status !== 'pending',
)
const emptySkill = () => ({ slug: '', name: '', description: '', instructions: '', keywords: [], tools: [], enabled: true })
const skillForm = ref(emptySkill())
let requestGeneration = 0
let profileGeneration = 0
let pendingStarter
let pollTimer
let submittedPosition
let creatingForSend = false
const mobileLayout = window.matchMedia('(max-width: 760px)')
const documentExtensions = '.docx,.pdf,.txt,.md,.xlsx,.csv,.pptx'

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

function startWith(prompt, needsResume = false) {
  if (!platform.auth.authenticated) {
    pendingStarter = { prompt, needsResume }
    closeHistory()
    void platform.openAuthPanel('login', false)
    return
  }
  draft.value = prompt
  if (needsResume && !recordId.value) {
    showContext.value = true
    void nextTick(() => document.getElementById('employment-record-picker')?.focus())
  } else {
    composer.value?.focus()
  }
}

function sendShortcut(event) {
  if (event.isComposing || event.keyCode === 229 || event.shiftKey) return
  event.preventDefault()
  if (!event.repeat) void send()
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
  if (!creatingForSend) webEnabled.value = context.web_enabled !== false
}

async function refreshSidebar() {
  conversations.value = await employmentApi.conversations()
}

async function loadThread() {
  const generation = ++requestGeneration
  const id = Number(route.params.conversationId)
  clearTimeout(pollTimer)
  if (creatingForSend && id) return
  current.value = null
  threadLoadError.value = ''
  restoreSettings(null)
  threadLoading.value = Boolean(accountId.value && id)
  if (!threadLoading.value) return
  try {
    await refreshThread(id, generation, true)
  } catch (error) {
    if (generation === requestGeneration) threadLoadError.value = error.message
  } finally {
    if (generation === requestGeneration) threadLoading.value = false
  }
}

async function loadWorkspace() {
  const generation = ++profileGeneration
  conversations.value = []
  skills.value = []
  resumes.value = []
  memoryState.value = { enabled: false, items: [] }
  profileLoading.value = Boolean(accountId.value)
  if (!accountId.value) return
  const responses = await Promise.allSettled([
    employmentApi.conversations(), employmentApi.skills(),
    fetchHistory({ limit: 100, includeTotal: false }), employmentApi.memories(),
  ])
  if (generation !== profileGeneration) return
  const [threads, definitions, records, memory] = responses
  if (threads.status === 'fulfilled') conversations.value = threads.value
  if (definitions.status === 'fulfilled') skills.value = definitions.value
  if (records.status === 'fulfilled') resumes.value = readyRecords(records.value)
  if (memory.status === 'fulfilled') memoryState.value = memory.value
  if (responses.some((response) => response.status === 'rejected')) {
    notice.value = '部分资料暂时没加载成功。可以继续对话，或刷新页面重试。'
  }
  profileLoading.value = false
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
  checkpointDraft.value = null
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
    checkpointDraft.value = null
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

function editCheckpoint(entry) {
  memoryDraft.value = null
  checkpointDraft.value = { id: entry.id, position: entry.position, progress: entry.progress, record_id: entry.record_id }
}

function scheduleThreadRefresh(id, generation, delay = 900) {
  clearTimeout(pollTimer)
  pollTimer = setTimeout(async () => {
    if (generation !== requestGeneration) return
    try {
      await refreshThread(id, generation)
    } catch {
      if (generation === requestGeneration) scheduleThreadRefresh(id, generation, Math.min(delay * 2, 8000))
    }
  }, delay)
}

async function refreshThread(id, generation, initial = false) {
  const thread = await employmentApi.detail(id)
  if (generation !== requestGeneration) return
  const list = messageList.value
  const following = initial || !list || list.scrollHeight - list.scrollTop - list.clientHeight < 100
  const previousPosition = current.value?.turns.at(-1)?.context?.position
  const lastTurn = thread.turns.at(-1)
  current.value = thread
  if (initial) {
    restoreSettings(thread)
  } else if (lastTurn?.context && submittedPosition?.id === id) {
    if (!recordId.value && lastTurn.context.record_id) recordId.value = lastTurn.context.record_id
    if (!region.value && lastTurn.context.region) region.value = lastTurn.context.region
  }
  if (lastTurn?.status === 'pending') {
    scheduleThreadRefresh(id, generation)
  } else if (lastTurn?.context?.position) {
    const sentPosition = submittedPosition?.id === id ? submittedPosition.position : previousPosition
    if (!position.value || position.value === sentPosition) position.value = lastTurn.context.position
  }
  if (lastTurn?.reassessment && (recordId.value === lastTurn.reassessment.before_id || !recordId.value)) {
    recordId.value = lastTurn.reassessment.after_id
    compareId.value = lastTurn.reassessment.before_id
    position.value = lastTurn.reassessment.position
    const records = await fetchHistory({ limit: 100, includeTotal: false }).catch(() => null)
    if (records && generation === requestGeneration) resumes.value = readyRecords(records)
  }
  if (lastTurn?.checkpoint_used) {
    position.value = lastTurn.context.position
    recordId.value = lastTurn.context.record_id || null
    compareId.value = null
  } else if (lastTurn?.checkpoint_saved && submittedPosition?.id === id
      && recordId.value === submittedPosition.recordId) {
    recordId.value = lastTurn.context.record_id || null
    compareId.value = lastTurn.context.compare_record_id || null
  }
  await nextTick()
  if (following && messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight
}

async function createConversation() {
  const item = await employmentApi.create()
  conversations.value = [item, ...conversations.value]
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
  if (!canSend.value) return
  const text = draft.value.trim() || '请阅读附件，简要说明主要内容和可以继续处理的事项。'
  const startingGeneration = requestGeneration
  busy.value = true
  notice.value = ''
  const context = {
    text, position: position.value, region: region.value, record_id: recordId.value,
    compare_record_id: compareId.value, skill: selectedSkill.value || null, web_enabled: webEnabled.value,
  }
  try {
    if (documentFiles.value.length) context.attachments = await Promise.all(documentFiles.value.map(employmentApi.document))
    if (startingGeneration !== requestGeneration) return
    let id = Number(route.params.conversationId)
    if (!id) {
      creatingForSend = true
      try {
        id = await createConversation()
      } finally {
        creatingForSend = false
      }
    }
    if (Number(route.params.conversationId) !== id) return
    const generation = requestGeneration
    if (attemptConversation !== id || JSON.stringify(attemptPayload?.context) !== JSON.stringify(context)) {
      attemptPayload = { context, key: requestId() }
      attemptConversation = id
    }
    submittedPosition = { id, position: context.position, recordId: context.record_id }
    const accepted = await employmentApi.send(id, { ...context, request_key: attemptPayload.key })
    attemptPayload = null
    if (generation !== requestGeneration) return
    if (current.value?.id === id && !current.value.turns.some((turn) => turn.id === accepted.id)) {
      current.value.turns.push(accepted)
    }
    draft.value = ''
    documentFiles.value = []
    documentConfirmed.value = false
    await Promise.all([
      refreshThread(id, generation).catch(() => {
        if (generation === requestGeneration) scheduleThreadRefresh(id, generation)
      }),
      refreshSidebar().catch(() => {}),
    ])
  } catch (error) {
    showError(error)
  } finally {
    busy.value = false
  }
}

function chooseDocument(event) {
  addDocuments(event.target.files)
  event.target.value = ''
}

function addDocuments(files) {
  if (!files?.length || busy.value || threadLoading.value) return
  const next = new Map(documentFiles.value.map((file) => [file.name, file]))
  for (const file of files) {
    if (!documentExtensions.split(',').some((extension) => file.name.toLowerCase().endsWith(extension))) {
      showError(new Error('支持 Word、PDF、TXT、Markdown、Excel、CSV 和 PowerPoint。'))
      return
    }
    if (!file.size) {
      showError(new Error('附件为空，请选择有内容的文件。'))
      return
    }
    next.set(file.name, file)
  }
  if (next.size > 3 || [...next.values()].reduce((sum, file) => sum + file.size, 0) > 3 * 1024 * 1024) {
    showError(new Error('每次最多添加 3 份附件，合计不超过 3 MB。'))
    return
  }
  notice.value = ''
  documentFiles.value = [...next.values()]
  documentConfirmed.value = false
}

function isFileDrag(event) {
  return Array.from(event.dataTransfer?.types || []).includes('Files')
}

function guardFileDrop(event) {
  if (isFileDrag(event)) event.preventDefault()
}

function enterDropZone(event) {
  if (!isFileDrag(event)) return
  event.preventDefault()
  dragDepth.value += 1
}

function leaveDropZone() {
  dragDepth.value = Math.max(0, dragDepth.value - 1)
}

function dropDocuments(event) {
  if (!isFileDrag(event)) return
  event.preventDefault()
  dragDepth.value = 0
  addDocuments(event.dataTransfer.files)
}

function removeDocument(name) {
  documentFiles.value = documentFiles.value.filter((file) => file.name !== name)
  documentConfirmed.value = false
}

async function retry(turnId) {
  const id = current.value?.id
  if (!id || busy.value) return
  const generation = requestGeneration
  busy.value = true
  notice.value = ''
  try {
    const accepted = await employmentApi.retry(id, turnId)
    if (generation !== requestGeneration) return
    const index = current.value.turns.findIndex((turn) => turn.id === turnId)
    if (index !== -1) current.value.turns.splice(index, 1, accepted)
    await refreshThread(id, generation).catch(() => {
      if (generation === requestGeneration) scheduleThreadRefresh(id, generation)
    })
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

function openReassessment() {
  if (!recordId.value || busy.value || uploadBusy.value) return
  revisionFile.value = null
  reassessmentDialog.value.showModal()
}

async function uploadReassessment() {
  const file = revisionFile.value
  const baseId = recordId.value
  if (!file || !baseId || busy.value) return
  busy.value = true
  notice.value = ''
  reassessmentDialog.value.close()
  try {
    const conversationId = Number(route.params.conversationId) || await createConversation()
    const generation = requestGeneration
    await employmentApi.reassess(conversationId, file, baseId, requestId())
    await Promise.all([refreshThread(conversationId, generation), refreshSidebar()])
  } catch (error) {
    showError(error)
  } finally {
    busy.value = false
  }
}

async function importSkill() {
  skillNotice.value = ''
  try {
    skillForm.value = await employmentApi.previewSkill(importText.value)
    importText.value = ''
    skillNotice.value = '定义已校验，保存后应用。'
  } catch (error) {
    skillNotice.value = error.message
  }
}

function editSkill(skill) {
  skillForm.value = Object.fromEntries(Object.entries(emptySkill()).map(([key, value]) => [
    key, Array.isArray(value) ? [...(skill[key] || [])] : skill[key] ?? value,
  ]))
}

async function saveSkill() {
  skillNotice.value = ''
  try {
    const skill = await employmentApi.saveSkill(skillForm.value)
    editSkill(skill)
    skills.value = await employmentApi.skills()
    skillNotice.value = '技能已保存。'
  } catch (error) {
    skillNotice.value = error.message
  }
}

function sources(turn) {
  const recruitment = turn.evidence?.search_public_jobs
  if (recruitment?.unavailable_count != null) return recruitment.items || []
  const items = [...(turn.evidence?.search_jobs?.items || []), ...(turn.evidence?.search_public_jobs?.items || []),
    ...(turn.evidence?.search_public_web?.items || []), ...(turn.evidence?.read_public_page?.items || [])].filter((item) => item.url)
  const unique = new Map()
  for (const item of items) {
    if (!unique.has(item.url) || item.verification) unique.set(item.url, item)
  }
  return [...unique.values()]
}

function activitySummary(turn) {
  if (turn.status === 'pending') return turn.activity?.steps.at(-1)?.label || '小智正在准备…'
  const seconds = turn.activity?.seconds
  if (!Number.isFinite(seconds)) return '查看处理过程'
  const duration = seconds >= 60 ? `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒` : `${seconds} 秒`
  return `处理过程 · 用时 ${duration}`
}

watch([accountId, () => route.params.conversationId], () => {
  dragDepth.value = 0
  if (!creatingForSend || !accountId.value) {
    draft.value = ''
    documentFiles.value = []
    documentConfirmed.value = false
  }
  closeHistory()
  showContext.value = false
  notice.value = ''
  if (!platform.auth.authenticated) skillDialog.value?.close()
  if (!platform.auth.authenticated) memoryDialog.value?.close()
  void loadThread()
}, { immediate: true })
watch(accountId, (id) => {
  void loadWorkspace()
  if (id && pendingStarter) {
    const { prompt, needsResume } = pendingStarter
    pendingStarter = null
    if (prompt) void nextTick(() => startWith(prompt, needsResume))
  }
}, { immediate: true })
onMounted(() => mobileLayout.addEventListener('change', handleLayoutChange))
onBeforeUnmount(() => {
  mobileLayout.removeEventListener('change', handleLayoutChange)
  requestGeneration += 1
  profileGeneration += 1
  clearTimeout(pollTimer)
})
</script>

<template>
  <div class="employment-workbench" :class="{ 'history-open': historyOpen }"
    @keydown.esc="historyOpen && closeHistory(true)" @dragover="guardFileDrop" @drop="guardFileDrop">
    <button v-if="historyOpen" type="button" class="history-backdrop" aria-label="关闭历史面板" @click="closeHistory(true)" />
    <aside id="employment-history" class="conversation-list" aria-label="对话历史">
      <RouterLink class="employment-brand" :to="{ name: 'employment' }">
        <img :src="brandLogo" alt="" width="36" height="36" />
          <span><strong>职途智诊</strong><small>就业智能体</small></span>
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
          {{ profileLoading ? '正在加载历史…' : historySearch ? '没有匹配的对话' : platform.auth.authenticated ? '还没有对话' : '登录后查看历史' }}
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
          <div class="assistant-heading">
            <span class="assistant-symbol"><Sparkles :size="17" aria-hidden="true" /></span>
            <div><h1>小智</h1><small>就业工作台</small></div>
          </div>
          <span v-if="current && current.turns.length">{{ current.title }}</span>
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
            <section v-for="group in tools" :key="group.id">
              <h3>{{ group.label }}</h3>
              <RouterLink v-for="entry in group.entries" :key="entry.route" :to="{ name: entry.route }"
                :aria-label="entry.label">
                <component :is="entry.icon" :size="17" />
                <span><strong>{{ entry.label }}</strong><small v-if="entry.description">{{ entry.description }}</small></span>
                <ArrowRight :size="14" />
              </RouterLink>
              <button v-if="group.id === 'admin'" type="button" @click="toolsDialog.close(); skillNotice = ''; skillDialog.showModal()">
                <Wrench :size="15" />技能管理
              </button>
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
              <ul v-if="linkedMemories.length">
                <li v-for="entry in linkedMemories" :key="(entry.kind || 'position-progress') + entry.id">{{ entry.content || entry.position }}</li>
              </ul>
            </template>
            <div class="employment-actions">
              <button type="button" class="employment-button" :disabled="threadBusy" @click="threadDialog.close()">取消</button>
              <button type="submit" class="employment-button" :class="{ 'danger-action': threadAction.mode === 'delete' }"
                :disabled="threadBusy">{{ threadAction.mode === 'delete' ? '确认删除对话' : '保存标题' }}</button>
            </div>
          </form>
        </div>
      </dialog>

      <dialog ref="reassessmentDialog" class="employment-dialog thread-dialog" aria-labelledby="reassessment-title">
        <div class="employment-dialog-body">
          <div class="dialog-heading">
            <h2 id="reassessment-title">上传修订版并复评</h2>
            <button class="employment-button" type="button" aria-label="关闭复评窗口" @click="reassessmentDialog.close()"><X :size="18" /></button>
          </div>
          <p>原版：{{ activeResume?.filename || '当前关联的简历' }}</p>
          <p>评价岗位：{{ activeResume?.target_position || '沿用原记录的通用评价' }}。两版会用相同的评分口径重新比较。</p>
          <form class="thread-form" @submit.prevent="uploadReassessment">
            <label>选择修订版简历
              <input type="file" accept=".docx,.pdf" required @change="revisionFile = $event.target.files?.[0] || null" />
            </label>
            <button type="submit" class="employment-primary" :disabled="!revisionFile || busy">上传并复评</button>
          </form>
        </div>
      </dialog>

      <dialog ref="memoryDialog" aria-labelledby="memory-dialog-title" class="employment-dialog memory-dialog"
        @click.self="memoryDialog.close()">
        <section class="employment-dialog-body memory-panel">
          <div class="dialog-heading">
            <div class="memory-heading">
              <span class="memory-icon"><Brain :size="22" /></span>
              <div>
                <h2 id="memory-dialog-title">求职记忆</h2>
                <p>按岗位管理自动保存的简历版本和修改进度，也可编辑已确认的求职偏好。</p>
              </div>
            </div>
            <button type="button" class="employment-button memory-close" aria-label="关闭求职记忆" @click="memoryDialog.close()"><X :size="18" /></button>
          </div>
          <button type="button" class="memory-setting" role="switch" aria-labelledby="memory-toggle-title"
            aria-describedby="memory-toggle-detail" :aria-checked="memoryState.enabled" :disabled="memoryBusy"
            @click="changeMemory(() => employmentApi.memorySetting(!memoryState.enabled))">
            <span>
              <strong id="memory-toggle-title">启用求职记忆</strong>
              <small id="memory-toggle-detail">{{ memoryState.enabled ? '已保存的条目可在新对话中使用。' : '已暂停引用和添加，已有条目仍可删除。' }}</small>
            </span>
            <span class="memory-switch" aria-hidden="true"></span>
          </button>
          <p v-if="memoryMessage" role="alert" class="skill-notice">{{ memoryMessage }}</p>
          <div class="memory-list-heading">
            <h3>岗位进度</h3><span>{{ checkpoints.length }} 条</span>
          </div>
          <ul v-if="checkpoints.length" class="memory-list" aria-label="已保存的岗位进度">
            <li v-for="entry in checkpoints" :key="entry.id">
              <div class="memory-entry">
                <strong>{{ entry.position }}</strong>
                <p>{{ entry.version_no ? `简历第 ${entry.version_no} 版` : '未关联简历' }}</p>
                <p v-if="entry.progress">{{ entry.progress }}</p>
                <RouterLink v-if="entry.source_conversation_id" class="checkpoint-source"
                  :to="{ name: 'employment', params: { conversationId: entry.source_conversation_id } }"
                  @click="memoryDialog.close()">查看来源对话</RouterLink>
              </div>
              <div class="employment-actions">
                <button type="button" class="employment-button" :aria-label="'编辑' + entry.position + '进度'"
                  @click="editCheckpoint(entry)">编辑</button>
                <button type="button" class="employment-button" :disabled="memoryBusy" :aria-label="'删除' + entry.position + '进度'"
                  @click="changeMemory(() => employmentApi.deleteCheckpoint(entry.id))">删除</button>
              </div>
            </li>
          </ul>
          <div v-else class="memory-empty"><p>确定岗位后，小智会记录简历版本和修改进度。新开对话说「继续上次」即可接续。</p></div>
          <form v-if="checkpointDraft" class="thread-form memory-form"
            @submit.prevent="changeMemory(() => employmentApi.editCheckpoint(checkpointDraft.id, {
              position: checkpointDraft.position, progress: checkpointDraft.progress, record_id: checkpointDraft.record_id,
            }))">
            <label>目标岗位<input v-model.trim="checkpointDraft.position" maxlength="60" required /></label>
            <label>简历版本<select v-model="checkpointDraft.record_id">
              <option :value="null">不关联简历</option>
              <option v-if="checkpointDraft.record_id && !resumes.some((item) => item.id === checkpointDraft.record_id)"
                :value="checkpointDraft.record_id">保留当前版本</option>
              <option v-for="item in resumes" :key="item.id" :value="item.id">
                {{ item.filename }} · v{{ item.version_no || 1 }}
              </option>
            </select></label>
            <label>修改进度<textarea v-model.trim="checkpointDraft.progress" maxlength="180" rows="2" /></label>
            <div class="employment-actions">
              <button class="employment-button" type="submit" :disabled="memoryBusy">保存岗位进度</button>
              <button class="employment-button" type="button" @click="checkpointDraft = null">取消编辑</button>
            </div>
          </form>
          <div v-if="memoryState.items.length" class="memory-list-heading">
            <h3>已确认的求职偏好</h3><span>{{ memoryState.items.length }} 条</span>
          </div>
          <ul v-if="memoryState.items.length" class="memory-list" aria-label="已保存的记忆">
            <li v-for="entry in memoryState.items" :key="entry.id">
              <div class="memory-entry"><strong>{{ memoryLabels[entry.kind] }}</strong><p>{{ entry.content }}</p></div>
              <div class="employment-actions">
                <button v-if="memoryState.enabled" type="button" class="employment-button"
                  :aria-label="'编辑' + memoryLabels[entry.kind]" @click="memoryDraft = { kind: entry.kind, content: entry.content }">编辑</button>
                <button type="button" class="employment-button" :disabled="memoryBusy"
                  :aria-label="'删除' + memoryLabels[entry.kind]" @click="changeMemory(() => employmentApi.deleteMemory(entry.id))">删除</button>
              </div>
            </li>
          </ul>
          <div v-else-if="!memoryDraft" class="memory-empty">
            <strong>还没有手动保存的偏好</strong>
            <p v-if="memoryState.enabled">可在这里添加意向城市、求职阶段或指导偏好。</p>
          </div>
          <form v-if="memoryDraft && memoryState.enabled" class="thread-form memory-form"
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
          <div v-if="(memoryState.enabled && !memoryDraft) || memoryState.items.length || checkpoints.length || clearMemory" class="employment-actions memory-actions">
            <button v-if="memoryState.enabled && !memoryDraft" type="button" class="employment-button memory-add"
              @click="memoryDraft = { kind: 'region', content: '' }"><Plus :size="16" />添加偏好</button>
            <button v-if="(memoryState.items.length || checkpoints.length) && !clearMemory" type="button" class="employment-button"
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
        <p v-if="skillNotice" class="skill-notice" role="status">{{ skillNotice }}</p>
        <div class="employment-actions">
          <button class="employment-button" type="button" @click="skillForm = emptySkill()">新建技能</button>
          <button v-for="skill in skills.filter((item) => !item.builtin)" :key="skill.slug"
            class="employment-button" type="button" @click="editSkill(skill)">{{ skill.name }}{{ skill.enabled ? '' : '（停用）' }}</button>
        </div>
        <form class="skill-form" @submit.prevent="saveSkill">
          <label>技能标识<input v-model.trim="skillForm.slug" required placeholder="internship-evidence" /></label>
          <label>技能名称<input v-model.trim="skillForm.name" required maxlength="50" /></label>
          <label>适用场景<input v-model.trim="skillForm.description" required maxlength="180" /></label>
          <label class="full-field">指导步骤<textarea v-model.trim="skillForm.instructions" maxlength="1000" rows="3" /></label>
          <fieldset class="full-field"><legend>MCP 工具</legend>
            <label v-for="(label, key) in toolLabels" :key="key"><input v-model="skillForm.tools" type="checkbox" :value="key" />{{ label }}</label>
          </fieldset>
          <label class="inline-field"><input v-model="skillForm.enabled" type="checkbox" />启用</label>
          <button class="employment-button" type="submit" :disabled="!skillForm.tools.length">保存技能</button>
        </form>
        <details class="skill-import"><summary>导入 YAML、JSON 或 SKILL.md</summary>
          <p>导入后核对指导内容和 MCP 工具，再启用技能。</p>
          <textarea v-model.trim="importText" rows="5" maxlength="12000" aria-label="技能定义"
            placeholder="slug: internship-evidence&#10;name: 实训证据追问&#10;description: 帮学生梳理实训证据&#10;tools: [read_diagnosis]" />
          <button class="employment-button" type="button" :disabled="!importText" @click="importSkill">校验并填入表单</button>
        </details>
      </section>
      </dialog>

      <section ref="messageList" class="employment-messages" aria-label="对话内容">
        <div v-if="threadLoading || threadLoadError" class="employment-welcome employment-feedback">
          <template v-if="threadLoading">
            <span class="loading-mark" aria-hidden="true" />
            <p role="status">正在打开对话…</p>
          </template>
          <template v-else>
            <h2>暂时打不开这段对话</h2>
            <p>{{ threadLoadError }}</p>
            <div class="employment-actions">
              <button type="button" class="employment-button" @click="loadThread">重新加载</button>
              <RouterLink class="employment-button" :to="{ name: 'employment' }">回到对话首页</RouterLink>
            </div>
          </template>
        </div>
        <div v-else-if="!current?.turns.length" class="employment-welcome">
          <div class="welcome-icon"><Sparkles :size="25" stroke-width="1.8" /></div>
          <h2>今天想准备哪一步？</h2>
          <p>带上简历或目标岗位，从一段对话开始。</p>
          <div class="starter-grid">
            <button v-for="example in starters" :key="example.label" type="button"
              :aria-label="example.label" @click="startWith(example.prompt, example.needsResume)">
              <span class="starter-icon"><component :is="example.icon" :size="20" /></span>
              <span class="starter-copy"><strong>{{ example.label }}</strong><small>{{ example.detail }}</small></span>
              <ArrowRight class="starter-arrow" :size="16" />
            </button>
          </div>
          <button v-if="!platform.auth.authenticated" class="employment-primary" type="button"
            @click="platform.openAuthPanel('login', false)">登录后开始<ArrowRight :size="16" /></button>
        </div>
        <div v-else class="message-column">
          <article v-for="turn in current?.turns || []" :key="turn.id" class="employment-turn">
            <p class="employment-user">{{ turn.text }}</p>
            <section class="employment-answer">
              <div class="answer-author"><span class="assistant-symbol"><Sparkles :size="16" aria-hidden="true" /></span>
                <strong>小智</strong><small v-if="turn.skill.slug !== 'employment-agent' && turn.skill.name">{{ turn.skill.name }}</small>
              </div>
              <details v-if="turn.activity?.steps.length" class="answer-activity" :open="turn.status === 'pending'">
                <summary><span :role="turn.status === 'pending' ? 'status' : undefined">{{ activitySummary(turn) }}</span>
                  <ChevronDown :size="14" aria-hidden="true" /></summary>
                <ol>
                  <li v-for="(step, index) in turn.activity.steps" :key="index" :class="step.status">
                    <span class="activity-icon" aria-hidden="true"><Check v-if="step.status === 'done'" :size="12" /></span>
                    {{ step.label }}
                  </li>
                </ol>
              </details>
              <EmploymentReply v-if="turn.answer" :text="turn.answer" />
              <div v-if="turn.checkpoint_used || turn.checkpoint_saved" class="checkpoint-line">
                <span><Brain :size="15" aria-hidden="true" />{{ turn.checkpoint_used ? '已接续' : '已保存进度' }} ·
                  {{ (turn.checkpoint_used || turn.checkpoint_saved).position }}</span>
                <button type="button" class="employment-button" @click="openMemory">管理记忆</button>
              </div>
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
              <p v-if="turn.status === 'pending' && !turn.activity?.steps.length" role="status">{{
                turn.skill.slug === 'reassessment' ? '正在按原岗位重新比较两个版本…' :
                  turn.skill.slug === 'employment-agent' ? '小智正在处理…' :
                  turn.answer ? '正在补充指导建议…' : '正在整理资料…'
              }}</p>
              <template v-if="turn.status === 'failed' || turn.status === 'interrupted'">
                <p v-if="!turn.answer" role="status">这条回复还没有给出结果。</p>
                <button v-if="turn.id === latest?.id" class="employment-button" type="button" :disabled="busy" @click="retry(turn.id)">重试</button>
              </template>
              <ReassessmentCard v-if="turn.reassessment" :result="turn.reassessment" />
              <RoleEvidenceCard v-if="turn.evidence?.read_diagnosis?.role_review" :review="turn.evidence.read_diagnosis.role_review" />
              <div v-if="turn.status === 'complete'" class="employment-actions">
                <a v-for="file in downloads.filter((item) => turn.evidence?.[item.tool]?.status === 'ok')"
                  :key="file.format" class="employment-button" :href="employmentApi.artifactUrl(current.id, turn.id, file.format)">
                  <FileText :size="16" />{{ file.label }}</a>
                <a v-if="turn.evidence?.get_resume_report?.record_id" class="employment-button"
                  :href="rewriteReportUrl(turn.evidence.get_resume_report.record_id)"><FileText :size="16" />下载简历诊断报告</a>
              </div>
              <details v-if="sources(turn).length" class="source-panel"
                :open="sources(turn).some((source) => source.verification)">
                <summary>招聘与参考来源 · {{ sources(turn).length }}</summary>
                <ul class="source-list">
                  <li v-for="source in sources(turn)" :key="source.url" class="source-card">
                    <div class="source-card-meta">
                      <span>{{ source.source_kind || source.type || '公开资料' }}</span>
                      <span v-if="source.recruitment_status === 'open'" class="source-match">已核验在招</span>
                      <span v-else-if="source.verification" class="source-pending">在招状态待核验</span>
                    </div>
                    <a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }} <ArrowRight :size="13" /></a>
                    <dl v-if="source.verification" class="source-facts">
                      <div><dt>发布</dt><dd>{{ source.published_at || '未核实' }}<small v-if="source.freshness === 'older'"> · 超过 30 天</small></dd></div>
                      <div><dt>截止</dt><dd>{{ source.application_deadline?.replace('T', ' ').replace('+08:00', '') || '未核实' }}</dd></div>
                      <div><dt>学历</dt><dd>{{ source.education_quote || '未核实' }}<small v-if="source.verification === 'education_match'"> · 层次符合</small></dd></div>
                    </dl>
                  </li>
                </ul>
              </details>
              <RouterLink v-if="turn.evidence?.read_diagnosis?.record_id"
                :to="{ name: 'workspace-resume-detail', params: { recordId: turn.evidence.read_diagnosis.record_id } }">打开诊断与报告</RouterLink>
            </section>
          </article>
        </div>
      </section>
      <div v-if="platform.auth.authenticated && !threadLoadError" class="composer-region">
        <form class="employment-compose" :class="{ 'is-drop-target': dragDepth > 0 }" @submit.prevent="send"
          @dragenter="enterDropZone" @dragover="guardFileDrop" @dragleave="leaveDropZone" @drop="dropDocuments">
          <div v-if="dragDepth > 0" class="composer-drop-cover" aria-hidden="true">
            <Upload :size="23" /><strong>松开以添加附件</strong>
            <span>最多 3 份，合计不超过 3 MB</span>
          </div>
          <div v-if="showContext" class="employment-context">
            <label>目标岗位<input v-model.trim="position" maxlength="60" placeholder="填写任意岗位" /></label>
            <label>地区<input v-model.trim="region" maxlength="30" placeholder="可选" /></label>
            <label>关联简历<select id="employment-record-picker" v-model="recordId"><option :value="null">{{ resumes.length ? '请选择已有简历' : '暂无简历，可在下方上传' }}</option>
              <option v-for="record in resumes" :key="record.id" :value="record.id">{{ record.filename || '简历 ' + record.id }}</option>
            </select></label>
            <label>对比简历<select v-model="compareId"><option :value="null">未选择</option>
              <option v-for="record in resumes.filter((item) => item.id !== recordId)" :key="record.id" :value="record.id">{{ record.filename || '简历 ' + record.id }}</option>
            </select></label>
          </div>
          <textarea ref="composer" v-model="draft" aria-label="求职问题" placeholder="给小智发消息，或把文件拖到这里"
            rows="2" maxlength="4000" @keydown.enter="sendShortcut" />
          <div v-if="documentFiles.length" class="document-consent">
            <ul class="document-list" aria-label="待发送附件">
              <li v-for="file in documentFiles" :key="file.name" :title="file.name">
                <FileText :size="15" aria-hidden="true" /><span>{{ file.name }}</span>
                <button type="button" class="document-remove" :aria-label="'移除附件 ' + file.name" :disabled="busy"
                  @click="removeDocument(file.name)"><X :size="15" /></button>
              </li>
            </ul>
            <label><input v-model="documentConfirmed" type="checkbox" :disabled="busy" />确认附件已公开或脱敏，同意将提取文本交给小智处理{{ !recordId && documentFiles.some((f) => /\.(docx|pdf)$/i.test(f.name)) ? '（如需六维评分与标准简历诊断，也可点击下方「上传简历」）' : '' }}</label>
          </div>
          <div class="compose-actions">
            <div class="compose-controls">
              <label class="employment-button upload-button" title="可点击选择，也可拖到输入框">
                <Paperclip :size="16" />添加附件
                <input type="file" aria-label="附加文档" :accept="documentExtensions" :disabled="busy || threadLoading"
                  multiple @change="chooseDocument" />
              </label>
              <label class="employment-button upload-button" :class="{ 'is-loading': uploadBusy }" title="在本地诊断简历并关联">
                <FileText :size="16" />{{ uploadBusy ? '分析中…' : '上传简历' }}
                <input type="file" aria-label="上传简历" accept=".docx,.pdf" :disabled="uploadBusy" @change="upload" />
              </label>
              <button v-if="recordId" type="button" class="employment-button context-button"
                :disabled="busy || uploadBusy || threadLoading || latest?.status === 'pending'"
                @click="openReassessment">上传新版复评</button>
              <label class="skill-picker"><Sparkles :size="15" aria-hidden="true" />
                <select v-model="selectedSkill" aria-label="选择 Skill"><option value="">自动选技能</option>
                  <option v-for="skill in enabledSkills" :key="skill.slug" :value="skill.slug">{{ skill.name }}</option>
                </select>
              </label>
              <button type="button" role="switch" aria-label="联网搜索" :aria-checked="webEnabled"
                :disabled="busy || threadLoading" class="employment-button web-toggle" @click="webEnabled = !webEnabled">
                <Globe :size="16" aria-hidden="true" /><span>{{ webEnabled ? '联网开' : '联网关' }}</span>
              </button>
              <button type="button" class="employment-button context-button" :aria-expanded="showContext"
                @click="showContext = !showContext">{{ recordId ? '已关联简历' : '岗位与简历' }}</button>
            </div>
            <button class="employment-primary send-button" type="submit" title="Enter 发送 · Shift + Enter 换行"
              :disabled="!canSend"><ArrowUp :size="18" />发送</button>
          </div>
          <div v-if="activeResume || position || attachedNames.length" class="composer-context" aria-label="当前对话依据">
            <span v-for="name in attachedNames" :key="name" class="document-chip" :title="name">
              <Paperclip :size="13" aria-hidden="true" /><span>{{ name }}</span>
            </span>
            <span v-if="activeResume" :title="activeResume.filename"><FileText :size="13" />{{ activeResume.filename }}</span>
            <span v-if="position"><BriefcaseBusiness :size="13" />{{ position }}</span>
          </div>
        </form>
      </div>
      <footer class="employment-footer" aria-label="备案信息">
        <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">陕ICP备2026002284号-3</a>
        <span class="filing-divider" aria-hidden="true"></span>
        <span class="public-filing"><img :src="beianBadge" alt="" />陕公网安备61012402000330号</span>
      </footer>
    </main>
  </div>
</template>

<style scoped>
.employment-workbench {
  --ink: #172c31;
  --muted: #52666a;
  --accent: #166554;
  --line: #dbe6e2;
  --chat-width: 840px;
  display: grid;
  grid-template-columns: 242px minmax(0, 1fr);
  height: 100dvh;
  min-height: 330px;
  background: #f7faf8;
  color: var(--ink);
}
.conversation-list {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 12px;
  padding: 21px 14px 13px;
  background: #edf4f0;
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
.employment-brand img { border: 1px solid #dce7ef; border-radius: 11px; box-shadow: 0 2px 8px #294d7014; }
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
.new-thread { justify-content: flex-start; box-shadow: 0 4px 10px #163b661c; }
.new-thread:hover, .employment-primary:hover { background: #104d41; }
.history-heading { display: grid; gap: 8px; margin: 5px 2px 0; }
.history-heading h2 { margin: 0; color: var(--muted); font-size: 12px; font-weight: 700; }
.history-filter { display: flex; align-items: center; gap: 7px; padding: 5px 8px; border: 1px solid var(--line); border-radius: 8px; color: var(--muted); background: #fff; }
.history-filter input { width: 100%; min-width: 0; padding: 3px 2px; border: 0; background: transparent; color: var(--ink); font-size: 13px; }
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
.thread-link.router-link-exact-active, .thread-link:hover { background: #deeafa; }
.thread-link.router-link-exact-active { color: #16477f; font-weight: 700; }
.thread-placeholder { margin: 5px 8px; color: var(--muted); font-size: 13px; }
.employment-account { width: 100%; border: 1px solid var(--line); background: #f8fbff; text-align: left; }
.history-toggle, .history-close, .history-backdrop { display: none; }

.employment-main { display: flex; flex-direction: column; min-height: 0; min-width: 0; background: #fcfdfb; }
.employment-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 11px clamp(14px, 3vw, 34px); border-bottom: 1px solid #e4ecf4; background: #fff; }
.employment-header-title { display: flex; align-items: center; gap: 11px; min-width: 0; }
.assistant-heading { display: flex; align-items: center; gap: 9px; flex-shrink: 0; }
.assistant-heading h1 { font-size: 17px; line-height: 1.25; margin: 0; }
.assistant-heading small { display: block; color: var(--muted); font-size: 11px; }
.assistant-symbol { display: grid; place-items: center; flex: 0 0 34px; width: 34px; height: 34px; color: #215c9b; background: #eaf3ff; border: 1px solid #dceafa; border-radius: 10px; }
.employment-header-title > span { color: var(--muted); font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; border-left: 1px solid var(--line); padding-left: 11px; }
.employment-button { display: inline-flex; align-items: center; gap: 6px; min-height: 34px; padding: 5px 9px; border: 1px solid var(--line); border-radius: 8px; color: #304963; background: #fff; font-size: 13px; text-decoration: none; }
.employment-button:hover, .employment-account:hover { background: #edf4fb; }
.platform-tools { flex-shrink: 0; }
.employment-notice { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 8px clamp(12px, 4vw, 35px) 0; padding: 8px 11px; border-radius: 8px; background: #fff2dc; color: #68471c; }
.employment-notice button { padding: 2px; border: 0; background: transparent; color: inherit; }

.employment-messages { flex: 1; min-height: 0; overflow-y: auto; padding: 14px clamp(16px, 5vw, 64px); }
.employment-welcome { display: flex; flex-direction: column; align-items: flex-start; justify-content: center; width: min(100%, var(--chat-width)); min-height: 100%; margin-inline: auto; padding: clamp(20px, 6vh, 68px) 0 14px; gap: 14px; }
.welcome-icon { display: grid; place-items: center; width: 56px; height: 56px; border: 1px solid #dce8f6; border-radius: 17px; color: var(--accent); background: #e9f2ff; box-shadow: 0 6px 16px #194f8212; }
.employment-welcome h2 { margin: 2px 0 0; font-size: clamp(25px, 4vw, 43px); line-height: 1.25; font-weight: 750; letter-spacing: -.035em; }
.employment-welcome p { margin: 0; color: var(--muted); }
.starter-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; width: 100%; margin: 16px 0 5px; }
.starter-grid button { display: flex; align-items: center; gap: 9px; min-width: 0; min-height: 74px; padding: 9px 11px; border: 1px solid var(--line); border-radius: 13px; background: #fff; color: #233e59; text-align: left; box-shadow: 0 2px 4px #15314e06; transition: border-color 150ms, background 150ms, box-shadow 150ms; }
.starter-grid button:hover { background: #f3f8ff; border-color: #a4c1e1; box-shadow: 0 5px 14px #194f8216; }
.starter-icon { display: grid; place-items: center; width: 35px; height: 35px; flex-shrink: 0; border-radius: 10px; color: var(--accent); background: #eaf3ff; }
.starter-grid button:nth-child(2) .starter-icon { color: #14635f; background: #e2f3ee; }
.starter-grid button:nth-child(3) .starter-icon { color: #624594; background: #efeafa; }
.starter-copy { display: grid; min-width: 0; gap: 3px; }
.starter-copy strong { font-size: 14px; }
.starter-copy small { color: var(--muted); font-size: 11px; line-height: 1.45; }
.starter-arrow { margin-left: auto; flex-shrink: 0; color: #537395; }
.loading-mark { width: 22px; height: 22px; border: 2px solid #c9dbee; border-right-color: var(--accent); border-radius: 50%; animation: employment-spin 800ms linear infinite; }
@keyframes employment-spin { to { transform: rotate(1turn); } }
@media (prefers-reduced-motion: reduce) { .loading-mark { animation: none; } }
.message-column { width: min(100%, var(--chat-width)); margin: 10px auto; }
.employment-turn { margin-bottom: 28px; }
.employment-user { width: fit-content; max-width: 86%; margin: 0 0 15px auto; background: #e9f2ff; border: 1px solid #dce9fb; padding: 9px 13px; border-radius: 14px 14px 4px 14px; white-space: pre-wrap; overflow-wrap: anywhere; }
.employment-answer { overflow-wrap: anywhere; }
.answer-author { display: flex; align-items: center; gap: 7px; color: #245288; }
.answer-author .assistant-symbol { width: 28px; height: 28px; flex-basis: 28px; border-radius: 8px; }
.answer-author small { color: var(--muted); }
.employment-answer p { white-space: pre-wrap; line-height: 1.65; margin: 7px 0 12px; }
.employment-answer a { color: #1c5297; }
.employment-answer details { width: fit-content; max-width: 100%; margin: 9px 0; padding: 6px 10px; border-radius: 7px; background: #f0f5fa; }
.employment-answer ul { padding-left: 20px; }
.employment-answer .source-panel { width: 100%; padding: 10px 12px; background: #f3f7f4; border: 1px solid var(--line); }
.source-panel summary { cursor: pointer; font-size: 13px; font-weight: 650; }
.source-panel .source-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 245px), 1fr)); gap: 8px; padding: 0; margin: 10px 0 0; list-style: none; }
.source-card { min-width: 0; padding: 10px 12px; background: white; border: 1px solid var(--line); border-radius: 9px; }
.source-card-meta { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px; margin-bottom: 5px; color: var(--muted); font-size: 12px; }
.source-card-meta .source-match { color: #166554; font-weight: 700; }
.source-card-meta .source-pending { color: #815b23; font-weight: 650; }
.source-card a { color: #174d42; font-weight: 650; text-underline-offset: 3px; }
.source-card a svg { vertical-align: -2px; }
.source-facts { display: grid; gap: 4px; margin: 8px 0 0; color: var(--muted); font-size: 12px; }
.source-facts > div { display: grid; grid-template-columns: 2.5em minmax(0, 1fr); gap: 6px; }
.source-facts dt { font-weight: 650; }
.source-facts dd { margin: 0; overflow-wrap: anywhere; }
.source-facts small { font-size: inherit; }
.checkpoint-line { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-block: 10px; color: var(--primary-dark); font-size: 13px; }
.checkpoint-line > span { display: inline-flex; align-items: center; gap: 5px; padding: 6px 8px; background: var(--primary-soft); border-radius: 7px; }
.checkpoint-source { display: inline-flex; align-items: center; min-height: 28px; color: var(--primary-dark); font-size: 12px; }
.employment-workbench :is(button, a, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.employment-answer .answer-activity { width: min(100%, 450px); margin: 8px 0 10px; padding: 0; background: transparent; }
.answer-activity summary { display: inline-flex; align-items: center; gap: 5px; padding: 4px 0; color: var(--muted); font-size: 13px; cursor: pointer; list-style: none; }
.answer-activity summary::-webkit-details-marker { display: none; }
.answer-activity[open] summary svg { transform: rotate(180deg); }
.answer-activity ol { display: grid; gap: 7px; margin: 4px 0 0 2px; padding: 2px 0 4px 14px; border-left: 1px solid var(--line); list-style: none; }
.answer-activity li { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 13px; }
.activity-icon { width: 16px; height: 16px; display: inline-grid; flex: 0 0 16px; place-items: center; border-radius: 50%; background: #eaf2fc; color: #1b568e; }
.answer-activity li.running .activity-icon { box-shadow: inset 0 0 0 4px #e4effd; background: #2d6ca5; }
.answer-activity li.limited .activity-icon { box-shadow: inset 0 0 0 5px #f8eddb; background: #a0672a; }

.composer-region { flex-shrink: 0; padding: 8px clamp(16px, 5vw, 64px) 4px; }
.employment-compose { position: relative; width: min(100%, var(--chat-width)); margin: 0 auto; padding: 12px; border: 1px solid var(--line-strong); border-radius: 16px; background: #fff; box-shadow: 0 8px 24px #173c3012; }
.employment-compose:focus-within { border-color: var(--accent); box-shadow: 0 8px 24px #173c3014, 0 0 0 2px var(--primary-soft); }
.employment-compose > textarea { display: block; width: 100%; min-height: 56px; margin: 0 0 8px; padding: 7px 6px; border: 0; outline: none; resize: vertical; max-height: 22vh; background: transparent; color: var(--ink); }
.employment-compose > textarea::placeholder { color: #60748a; }
.employment-compose.is-drop-target { border-color: var(--accent); }
.composer-drop-cover { position: absolute; z-index: 2; inset: 4px; display: grid; place-content: center; justify-items: center; gap: 3px; border: 2px dashed #7aa8df; border-radius: 14px; background: #eef6ff; color: #1b538e; pointer-events: none; }
.composer-drop-cover span { font-size: 12px; color: var(--muted); }
.compose-actions, .employment-actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.compose-actions { flex-wrap: nowrap; align-items: flex-end; justify-content: space-between; border-top: 1px solid var(--line); padding-top: 8px; }
.compose-controls { display: flex; min-width: 0; align-items: center; flex-wrap: wrap; gap: 6px; }
.compose-controls > .employment-button, .skill-picker { white-space: nowrap; }
.web-toggle[aria-checked="true"] { background: var(--primary-soft); border-color: var(--line); color: var(--primary-dark); }
.employment-context, .skill-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.employment-context { padding: 4px 0 9px; border-bottom: 1px solid var(--line); }
.employment-context label, .skill-form label:not(.inline-field) { display: grid; min-width: 0; gap: 3px; font-size: 13px; }
.employment-context input, .employment-context select, .skill-form input:not([type='checkbox']), .skill-form textarea, .skill-import textarea { border: 1px solid var(--line); border-radius: 7px; padding: 6px 8px; background: #fff; color: var(--ink); min-width: 0; }
.skill-picker { display: inline-flex; align-items: center; gap: 4px; min-width: 0; min-height: 34px; padding-left: 7px; border: 1px solid var(--line); border-radius: 8px; color: #304963; }
.skill-picker select { min-width: 0; max-width: 122px; border: 0; padding: 5px 3px; background: transparent; color: inherit; font-size: 13px; }
.send-button { min-height: 37px; flex-shrink: 0; margin-left: auto; }
.upload-button { position: relative; overflow: hidden; cursor: pointer; }
.upload-button input { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: pointer; }
.upload-button:focus-within { outline: 2px solid var(--accent); }
.is-loading, button:disabled { opacity: .55; cursor: not-allowed; }
.composer-context { display: flex; flex-wrap: wrap; gap: 5px 8px; padding-top: 6px; }
.document-consent { display: grid; gap: 7px; margin-bottom: 9px; padding: 7px 9px; background: #f3f7fc; border-radius: 9px; font-size: 12px; overflow-wrap: anywhere; }
.document-consent label { display: inline-flex; align-items: flex-start; gap: 6px; color: var(--muted); }
.document-consent input { width: auto; flex: 0 0 auto; margin: 2px 0 0; }
.document-list { display: flex; flex-wrap: wrap; gap: 5px; padding: 0; margin: 0; list-style: none; }
.document-list li { display: flex; align-items: center; gap: 5px; min-width: 0; max-width: 100%; padding: 3px 3px 3px 7px; color: #244d75; background: #fff; border: 1px solid var(--line); border-radius: 6px; }
.document-list li > span { min-width: 0; max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.document-list svg { flex-shrink: 0; }
.document-remove { display: grid; place-items: center; flex: 0 0 23px; width: 23px; height: 23px; padding: 0; border: 0; border-radius: 5px; color: inherit; background: transparent; }
.document-remove:hover { background: #eaf2fc; }
.composer-context span { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; overflow-wrap: anywhere; background: #f0f5fb; border-radius: 5px; padding: 2px 6px; color: #405879; font-size: 12px; }
.composer-context .document-chip { min-width: 0; max-width: min(100%, 210px); }
.document-chip svg { flex-shrink: 0; }
.document-chip > span { display: block; min-width: 0; padding: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.employment-footer { display: flex; flex-shrink: 0; align-items: center; justify-content: center; flex-wrap: wrap; gap: 4px 10px; margin: 0 auto; padding: 7px 10px max(9px, env(safe-area-inset-bottom)); font-size: 11px; line-height: 1.4; color: #535f70; }
.employment-footer a, .public-filing { display: inline-flex; align-items: center; min-height: 18px; white-space: nowrap; }
.employment-footer a { color: inherit; text-decoration: none; }
.employment-footer a:hover { text-decoration: underline; }
.public-filing { gap: 5px; }
.public-filing img { display: block; width: 13px; height: 13px; flex-shrink: 0; object-fit: contain; }
.filing-divider { width: 1px; height: 10px; background: #cbd7e6; }

.employment-dialog { width: min(92vw, 640px); max-height: min(88dvh, 670px); padding: 0; overflow: auto; border: 1px solid var(--line); border-radius: 15px; background: #fff; color: var(--ink); box-shadow: 0 24px 64px #172b4652; }
.employment-dialog::backdrop { background: #182e4c66; }
.employment-dialog-body { padding: clamp(13px, 3vw, 23px); }
.thread-dialog { max-width: 435px; }
.thread-form { display: grid; gap: 10px; margin: 8px 0; }
.thread-form label:not(.memory-checkbox) { display: grid; gap: 4px; }
.thread-form input:not([type='checkbox']), .thread-form select { min-width: 0; padding: 6px 8px; border: 1px solid var(--line); border-radius: 7px; }
.thread-form p, .thread-form ul { margin: 0; }
.memory-checkbox { display: flex; align-items: center; gap: 7px; }
.memory-checkbox input { width: auto; margin: 0; }
.memory-dialog { width: min(520px, calc(100% - 28px)); border-radius: 20px; }
.memory-dialog::backdrop { background: #14284371; backdrop-filter: blur(3px); }
.memory-panel { display: grid; gap: 15px; padding: clamp(16px, 5vw, 26px); }
.memory-panel .dialog-heading { align-items: flex-start; margin: 0; }
.memory-heading { display: flex; align-items: center; gap: 12px; }
.memory-heading p { margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.memory-icon { flex: 0 0 44px; width: 44px; height: 44px; display: grid; place-items: center; border-radius: 12px; background: #eaf2fc; color: var(--accent); }
.memory-close { flex: 0 0 36px; min-height: 36px; justify-content: center; padding: 0; border-color: transparent; }
.memory-setting {
  display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%;
  padding: 13px 14px; border: 1px solid var(--line); border-radius: 12px; background: #f5f8fc;
  color: var(--ink); text-align: left; font: inherit;
}
.memory-setting strong, .memory-setting small { display: block; }
.memory-setting small { margin-top: 3px; color: var(--muted); font-size: 12px; }
.memory-switch { position: relative; flex: 0 0 42px; height: 24px; border-radius: 99px; background: #64748b; }
.memory-switch::after { content: ''; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; background: #fff; border-radius: 50%; }
.memory-setting[aria-checked="true"] .memory-switch { background: var(--accent); }
.memory-setting[aria-checked="true"] .memory-switch::after { transform: translateX(18px); }
.memory-list-heading { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.memory-list-heading h3 { margin: 0; font-size: 14px; }
.memory-list-heading span { color: var(--muted); font-size: 12px; }
.memory-list { display: grid; gap: 6px; margin: -8px 0 0; padding: 0; list-style: none; }
.memory-list li { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; }
.memory-entry { flex: 1 1 185px; min-width: 0; overflow-wrap: anywhere; }
.memory-entry strong { color: var(--accent); font-size: 12px; }
.memory-entry p { margin: 3px 0 0; }
.memory-empty { padding: 16px 12px; border: 1px dashed var(--line); border-radius: 10px; text-align: center; font-size: 14px; }
.memory-empty p { margin: 5px 0 0; color: var(--muted); font-size: 13px; }
.memory-form { margin: 0; padding: 12px; background: #f5f8fc; border-radius: 10px; }
.memory-actions { justify-content: flex-end; }
.employment-button.memory-add { color: #fff; background: var(--accent); border-color: var(--accent); }
.memory-card { max-width: 480px; padding: 10px 13px; border: 1px solid var(--line); border-radius: 9px; background: #f6faff; }
.danger-action { color: #9a2222; border-color: #efcece; }
.dialog-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 11px; }
.dialog-heading h2 { font-size: 20px; margin: 0; }
.tools-groups { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 11px; }
.tools-groups section { display: flex; flex-direction: column; padding: 10px; border: 1px solid var(--line); border-radius: 11px; background: #f8fbfe; }
.tools-groups h3 { margin: 0 0 5px; padding-left: 4px; font-size: 12px; color: var(--muted); }
.tools-groups a, .tools-groups button { display: flex; align-items: center; width: 100%; gap: 7px; padding: 8px 4px; border: 0; border-radius: 7px; color: var(--ink); background: transparent; text-decoration: none; text-align: left; }
.tools-groups a > svg { color: var(--accent); flex-shrink: 0; }
.tools-groups a > svg:last-child { margin-left: auto; }
.tools-groups a > span { display: grid; gap: 2px; min-width: 0; }
.tools-groups a small { color: var(--muted); font-size: 11px; }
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
  .history-toggle, .history-close { display: inline-grid; place-items: center; width: 44px; height: 44px; border: 1px solid var(--line); border-radius: 8px; background: #fff; color: var(--ink); }
  .conversation-list { display: none; position: fixed; inset: 0 auto 0 0; z-index: 51; width: min(292px, 80vw); box-shadow: 8px 0 24px #172b4640; }
  .history-open .conversation-list { display: flex; }
  .history-close { position: absolute; top: 17px; right: 12px; }
  .history-open .history-backdrop { display: block; position: fixed; inset: 0; z-index: 50; border: 0; background: #182e4c66; }
  .employment-header-title > span { display: none; }
  .employment-welcome { padding-top: 12px; gap: 10px; }
  .starter-grid { gap: 6px; }
  .starter-grid button { align-items: flex-start; flex-direction: column; gap: 6px; min-height: 75px; padding: 8px 6px; }
  .starter-icon { width: 29px; height: 29px; }
  .starter-copy strong { font-size: 12px; }
  .starter-copy small { display: none; }
  .starter-arrow { display: none; }
  .composer-region { padding-inline: 8px; }
  .employment-compose { padding: 6px; }
  .compose-actions, .compose-controls { gap: 4px; }
  .compose-actions .employment-button, .skill-picker select { font-size: 12px; padding-inline: 5px; }
  .skill-picker { padding-left: 4px; }
  .send-button { min-height: 44px; font-size: 12px; padding-inline: 8px; }
}
@media (max-width: 480px) { .tools-groups { grid-template-columns: 1fr; } }
@media (max-width: 370px) {
  .skill-picker > svg, .send-button > svg { display: none; }
  .employment-footer { gap: 4px 7px; font-size: 10px; padding-inline: 4px; }
  .filing-divider { display: none; }
}

/* Glass surfaces keep the reading area quiet and the controls distinct. */
.employment-workbench {
  --glass: rgb(255 255 255 / 76%);
  --glass-edge: rgb(255 255 255 / 90%);
  --glass-shadow: 0 12px 36px rgb(34 81 75 / 9%);
  background: #edf5f2;
}
.employment-main {
  background:
    radial-gradient(ellipse at 85% 5%, rgb(174 214 203 / 35%), transparent 42%),
    radial-gradient(ellipse at 12% 80%, rgb(193 216 239 / 28%), transparent 40%),
    #f5f9f7;
}
.conversation-list {
  background: linear-gradient(155deg, #e3f0ea, #f2f7f4 70%);
  border-right-color: rgb(174 198 187 / 65%);
}
.employment-header {
  background: var(--glass);
  backdrop-filter: blur(16px);
  border-bottom-color: rgb(192 213 203 / 60%);
}
.employment-compose, .starter-grid button, .employment-dialog {
  background: var(--glass);
  border-color: var(--glass-edge);
  box-shadow: var(--glass-shadow), inset 0 1px 0 var(--glass-edge);
  backdrop-filter: blur(18px);
}
.employment-compose { padding: 15px; border-radius: 21px; }
.employment-compose:focus-within {
  border-color: #78ad9b;
  box-shadow: var(--glass-shadow), 0 0 0 3px rgb(37 119 96 / 12%);
}
.starter-grid button { border-radius: 17px; }
.starter-grid button:hover {
  background: rgb(255 255 255 / 94%);
  border-color: #a8cbbb;
}
.thread-link.router-link-exact-active, .thread-link:hover {
  background: rgb(255 255 255 / 76%);
  color: var(--accent);
}
.employment-user {
  background: linear-gradient(135deg, #e2f2eb, #e6f0f7);
  border-color: #d2e5dc;
}
.employment-button, .skill-picker, .thread-more, .new-thread,
.starter-grid button, .thread-link, .memory-switch::after {
  transition: background-color 180ms ease, border-color 180ms ease,
    box-shadow 180ms ease, color 180ms ease, transform 180ms ease;
}
.send-button:not(:disabled):active, .new-thread:active { transform: scale(.97); }
.memory-switch::after { transition: transform 180ms ease; }
.employment-dialog::backdrop { background: rgb(22 45 39 / 32%); backdrop-filter: blur(4px); }
.employment-dialog[open] { animation: dialog-appear 180ms ease-out; }
.employment-turn { animation: message-appear 220ms ease-out; }
@keyframes dialog-appear {
  from { opacity: 0; transform: translateY(6px) scale(.99); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}
@keyframes message-appear {
  from { opacity: 0; transform: translateY(5px); }
  to { opacity: 1; transform: translateY(0); }
}
@media (max-width: 760px) {
  .employment-compose { padding: 8px; border-radius: 15px; }
  .employment-messages { padding-inline: 12px; }
}
@media (prefers-reduced-motion: reduce) {
  .employment-workbench *, .employment-workbench *::before, .employment-workbench *::after {
    animation-duration: .01ms !important;
    transition-duration: .01ms !important;
    scroll-behavior: auto !important;
  }
}
</style>
