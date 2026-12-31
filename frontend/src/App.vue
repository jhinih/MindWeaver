<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import MindMapCanvas from './components/MindMapCanvas.vue'
import {
  allReferences, analyzeDocument, changeShape, chatApply, chatSend, chatSession,
  chatSessionCreate, chatSessionDelete, chatSessions, clearModelSettings, collectHit,
  createTask, directionAdd, directionDelete, exportUrl, generateKnowledgeTask,
  generatePrompt, generateStream, getTask, importDiagram, knowledgeAdd, knowledgeAnswer,
  knowledgeDelete, knowledgeDirections, knowledgeGet, knowledgeList, knowledgeStats,
  knowledgeUpdate, linkKnowledge, listTasks, liveReferences, modelStatus,
  referenceAdd, referenceDelete, referenceUpdate,
  refreshReferences, saveModelSettings, submitText, supportedFormats, taskConversation,
  testModel, updateNodes, uploadDocument,
} from './api'
import type { FormatsResult } from './api'
import type {
  AIGenerateBody, AnswerData, ChatContext, ChatMessage, ChatSession,
  ConversationTurn, Direction, ExternalHit, ExternalInfo, GenerateStartEvent, KnowledgeItem, LayoutNode,
  MindNode, MindPatch, ModelStatus, ReferenceItem,
  RefWrite, SourceDiagnostic, StageEvent, TaskData,
} from './types'

type Tab = 'node' | 'knowledge' | 'web' | 'refs' | 'chat' | 'stats'
type Fmt = 'svg' | 'markdown' | 'json' | 'references/markdown'

// 导出元信息：文件名后缀、扩展名、MIME 与提示文案
const EXPORT_META: Record<Fmt, { label: string; suffix: string; ext: string; mime: string }> = {
  svg: { label: 'SVG 矢量图', suffix: '导图', ext: 'svg', mime: 'image/svg+xml' },
  markdown: { label: 'Markdown 大纲', suffix: '大纲', ext: 'md', mime: 'text/markdown' },
  'references/markdown': { label: '参考链接清单', suffix: '参考链接', ext: 'md', mime: 'text/markdown' },
  json: { label: 'JSON 任务数据', suffix: '任务数据', ext: 'json', mime: 'application/json' },
}

interface SaveFileHandle {
  createWritable(): Promise<{ write(data: Blob): Promise<void>; close(): Promise<void> }>
}
type PickerWindow = Window & {
  showSaveFilePicker?: (options: {
    suggestedName?: string
    types?: Array<{ description?: string; accept: Record<string, string[]> }>
  }) => Promise<SaveFileHandle>
}

const exportBusy = ref(false)

// ---- 洗炼后的界面状态：冗余功能收进下拉 / 折叠，能力不删 ----
const assistantOpen = ref(true)
const inspectorOpen = ref(true)
const showGuide = ref(true)
const showInsert = ref(false)
const showImportMenu = ref(false)
const showExportMenu = ref(false)
const showParams = ref(false)
const showMore = ref(false)
const showPanels = ref(false)
const showTabsMenu = ref(false)
const showAbout = ref(false)
const showOutline = ref(false)
const showZoomMenu = ref(false)
const showMiniMap = ref(false)
const zoomLabel = ref('100%')
const canvasRef = ref<InstanceType<typeof MindMapCanvas> | null>(null)
/** 底部多标签页（XMind 式）：每个标签承载一张导图，＋ 新开空白标签，✕ 只关标签，不动其它标签、不删服务端数据、不触发生成。 */
interface DocTab { key: string; taskId: string | null; title: string }
/** 当前标签是否无导图可显示（空白标签 / 全部标签已关闭）。 */
const viewClosed = ref(false)
const docTabs = ref<DocTab[]>([])
const activeKey = ref('')
const TABS_STORE = 'mw.docTabs.v1'
let tabSeq = 0
function tabKey(): string { return `doc-${Date.now().toString(36)}-${++tabSeq}` }
const GENERIC_TITLES = new Set(['中心主题', '主题', '未命名', '未命名导图', '思维导图', '根节点', 'root', 'mindmap'])
function tabTitleOf(r: TaskData): string {
  const root = (r.structure?.label ?? '').trim()
  if (root && !GENERIC_TITLES.has(root)) return root
  const t = r.params?.topic ?? r.params?.title ?? ''
  const topic = typeof t === 'string' ? t.trim() : ''
  if (topic) return topic
  const src = String(r.source ?? '').replace(/^(AI\s*主题生成|AI\s*文档分析|知识点导图|导入)[:：]\s*/, '').trim()
  return src || root || '未命名导图'
}
function saveTabs() {
  try {
    localStorage.setItem(TABS_STORE, JSON.stringify({
      activeKey: activeKey.value,
      tabs: docTabs.value.filter(t => t.taskId).map(t => ({ key: t.key, taskId: t.taskId, title: t.title })),
    }))
  } catch { /* 隐私模式等场景忽略持久化失败 */ }
}
function registerTab(r: TaskData) {
  const title = tabTitleOf(r)
  const exist = docTabs.value.find(t => t.taskId === r.id)
  if (exist) {
    exist.title = title
    activeKey.value = exist.key
  } else {
    // 当前处在空白标签时，就地承载这张新导图；否则新开一个标签，已有标签原封不动保留
    const cur = docTabs.value.find(t => t.key === activeKey.value)
    if (cur && !cur.taskId) {
      cur.taskId = r.id
      cur.title = title
      activeKey.value = cur.key
    } else {
      const k = tabKey()
      docTabs.value.push({ key: k, taskId: r.id, title })
      activeKey.value = k
    }
  }
  viewClosed.value = false
  saveTabs()
}
const promptRef = ref<HTMLInputElement | null>(null)
function newDocument() {
  const k = tabKey()
  const blanks = docTabs.value.filter(t => !t.taskId).length
  docTabs.value.push({ key: k, taskId: null, title: blanks ? `新导图 ${blanks + 1}` : '新导图' })
  activeKey.value = k
  viewClosed.value = true
  selectedId.value = null
  aiPrompt.value = ''
  showGuide.value = true
  showOutline.value = false
  saveTabs()
  status.value = '已新建标签页 · 其它标签里的导图仍然保留；在上方写一句主题后点「生成导图」（不会自动生成）'
  void nextTick(() => promptRef.value?.focus())
}
async function loadTab(t: DocTab, label = '') {
  const from = label ? `已关闭「${label}」，切换到` : '已切换到'
  if (!t.taskId) {
    viewClosed.value = true
    selectedId.value = null
    showOutline.value = false
    status.value = `当前为空白导图「${t.title}」· 其它标签仍在；写一句主题后点「生成导图」（不会自动生成）`
    return
  }
  if (task.value?.id === t.taskId && !viewClosed.value) {
    status.value = `${from}「${t.title}」`
    return
  }
  busy.value = true
  try {
    const r = await getTask(t.taskId)
    t.title = tabTitleOf(r)
    applyTask(r)
    activeSid.value = ''
    chatMessages.value = []
    try {
      const conv = await taskConversation(r.id)
      if (!genConversation.value.length && conv.conversation?.length) genConversation.value = conv.conversation
      if (conv.chat_session_id) {
        activeSid.value = conv.chat_session_id
        const s = await chatSession(conv.chat_session_id)
        chatMessages.value = s.messages ?? []
      }
    } catch { /* 早期任务没有会话记录，导图本身已加载 */ }
    status.value = `${from}「${t.title}」：${r.metrics.node_count} 个节点，${r.references?.length ?? 0} 条参考链接`
  } catch (e) { status.value = `标签「${t.title}」加载失败：${msg(e)}` }
  finally { busy.value = false }
}
function activateTab(t: DocTab, label = '') {
  activeKey.value = t.key
  saveTabs()
  void loadTab(t, label)
}
function selectTab(key: string) {
  if (key === activeKey.value) return
  const t = docTabs.value.find(x => x.key === key)
  if (t) activateTab(t)
}
function closeTab(key: string) {
  const i = docTabs.value.findIndex(t => t.key === key)
  if (i < 0) return
  const closing = docTabs.value[i]
  docTabs.value.splice(i, 1)
  if (activeKey.value !== key) { saveTabs(); return }
  // 关的是当前标签：优先切到右边相邻标签，其次左边；一个都不剩则回到空白页
  const next = docTabs.value[Math.min(i, docTabs.value.length - 1)]
  activeKey.value = ''
  if (!next) {
    viewClosed.value = true
    selectedId.value = null
    showOutline.value = false
    saveTabs()
    status.value = `已关闭「${closing.title}」· 导图数据仍保存在服务端，刷新页面可恢复`
    return
  }
  activateTab(next, closing.title)
}
function openDocument() {
  const t = [...docTabs.value].reverse().find(x => x.taskId)
  if (t) activateTab(t)
  else void restoreLatestTask(true)
}

const outlineRows = computed(() => {
  const rows: { id: string; label: string; depth: number }[] = []
  const walk = (n: MindNode, depth: number) => {
    rows.push({ id: n.id, label: n.label, depth })
    for (const c of n.children ?? []) walk(c, depth + 1)
  }
  if (task.value?.structure) walk(task.value.structure, 0)
  return rows
})
function closeMenus() {
  showInsert.value = false; showImportMenu.value = false; showExportMenu.value = false
  showParams.value = false; showMore.value = false; showZoomMenu.value = false
  showPanels.value = false; showTabsMenu.value = false
}
function menu(name: 'insert' | 'import' | 'export' | 'params' | 'more' | 'zoom' | 'panels' | 'tabs') {
  const states = { insert: showInsert, import: showImportMenu, export: showExportMenu,
                   params: showParams, more: showMore, zoom: showZoomMenu, panels: showPanels, tabs: showTabsMenu }
  const was = states[name].value
  closeMenus()
  states[name].value = !was
}
/** 右侧属性面板可回收；收起期间由顶栏「⋯」入口进入各面板，点选即自动展开。 */
function toggleInspector() {
  inspectorOpen.value = !inspectorOpen.value
  status.value = inspectorOpen.value
    ? '已展开右侧属性面板'
    : '已收起右侧属性面板 · 点右边缘箭头或顶栏「◧ 面板」可再展开'
}
function showPanel(t: Tab) {
  inspectorOpen.value = true
  tab.value = t
  status.value = `已展开右侧属性面板：${PANEL_NAMES[t]}`
}
const PANEL_NAMES: Record<Tab, string> = { node: '节点', knowledge: '知识库', web: '网页搜索',
  refs: '资料',
  stats: '项目统计与质量指标', chat: '对话' }
function zoomStep(f: number) { canvasRef.value?.stepZoom(f); showZoomMenu.value = false }
function zoomFit() { canvasRef.value?.fitView(); showZoomMenu.value = false }
function zoomReset() { canvasRef.value?.focusRoot(); showZoomMenu.value = false }
function onRootCapture(e: MouseEvent) {
  const t = e.target as HTMLElement | null
  if (!t?.closest?.('.dropdown')) closeMenus()
}
function copyProjectLink() {
  void navigator.clipboard?.writeText('https://github.com/jhinih/MindWeaver')
  status.value = '项目链接已复制'
}

const path = ref('')
const showLocalSources = ref(false)
const title = ref('')
const formats = ref<FormatsResult | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const importInput = ref<HTMLInputElement | null>(null)
const showText = ref(false)
const pasted = ref('')
const sourceHint = ref('')
const threshold = ref(0.85)
const iterations = ref(60)
const shape = ref('mindmap')
const task = ref<TaskData | null>(null)
const selectedId = ref<string | null>(null)
const collapsed = ref<Set<string>>(new Set())
const history = ref<string[]>([])
const future = ref<string[]>([])
const status = ref('准备就绪')
const busy = ref(false)
const editLabel = ref('')
const tab = ref<Tab>('node')
let custom = 0

// AI 知识点与参考链接
const dirs = ref<Direction[]>([])
const kbStats = ref<Record<string, unknown>>({})
const kbDirection = ref('')
const kbQuery = ref('')
const kbItems = ref<KnowledgeItem[]>([])
const kbDetail = ref<KnowledgeItem | null>(null)
const answerQuery = ref('')
const answer = ref<AnswerData | null>(null)
const refLinks = ref<ReferenceItem[]>([])
const linkKid = ref('')

// 模型服务与三段式 AI 生成
const model = ref<ModelStatus | null>(null)
const showModel = ref(false)
const mBase = ref('')
const mKey = ref('')
const mModel = ref('')
const mDeep = ref('')
const modelMsg = ref('')
const aiPrompt = ref('')
const deep = ref(false)
const aiStages = ref<StageEvent[]>([])
const genConversation = ref<ConversationTurn[]>([])
const showGenChat = ref(false)
// 生成初始阶段：把四段式各阶段当成对话节点，随 SSE 逐条流式出现
const genStreaming = ref(false)
const genStreamError = ref('')
const genStartInfo = ref<GenerateStartEvent | null>(null)
const genChatEl = ref<HTMLElement | null>(null)
const lastGenBody = ref<{ body: AIGenerateBody; focusChat: boolean } | null>(null)

function scrollGenChat() {
  void nextTick(() => {
    const el = genChatEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}
watch(() => genConversation.value.length, () => scrollGenChat())
watch(tab, t => { if (t === 'chat') scrollGenChat() })
const lastStage = computed(() => aiStages.value.length ? aiStages.value[aiStages.value.length - 1] : null)
const generation = computed(() => task.value?.generation ?? null)
const liveExternal = computed(() => generation.value?.external ?? null)
const activeExternal = computed(() => refreshInfo.value ?? liveExternal.value)
const rejectedCount = computed(() =>
  Object.values(activeExternal.value?.rejected ?? {}).reduce((a, b) => a + b, 0))

// ---- 网页搜索（第 ④ 阶段与手动检索）：参考资料的唯一来源 ----
const liveQuery = ref('')
const webScope = ref<'web' | 'cn' | 'all'>('web')
const liveHits = ref<ExternalHit[]>([])
const webHitCount = computed(() => liveHits.value.filter(h => h.kind === 'web').length)
const domesticHitCount = computed(() => liveHits.value.filter(h => h.domestic).length)
const liveDiag = ref<SourceDiagnostic[]>([])
const liveMsg = ref('')
const liveBusy = ref(false)
const refreshBusy = ref(false)
const liveStats = ref({ raw: 0, gated: 0, returned: 0 })
const refreshInfo = ref<ExternalInfo | null>(null)

// ---- 知识库（另一套独立逻辑）：网页搜索到的资料 → 用户选择性转化收藏 ----
const showCollect = ref(false)
const collectTarget = ref<ExternalHit | null>(null)
const collectMode = ref<'new' | 'existing'>('new')
const collectKid = ref('')
const collectName = ref('')
const collectDirection = ref('')
const collectMsg = ref('')
const isCollected = (url: string) =>
  refLinks.value.some(r => r.url === url && r.origin === 'collected')

async function doLiveSearch() {
  const q = liveQuery.value.trim() || (task.value?.structure.label ?? '')
  if (!q) { liveMsg.value = '请输入检索词，或先生成一张导图'; return }
  liveBusy.value = true
  liveMsg.value = `正在按国内信源优先检索「${q}」（360 搜索 / 必应中国 / DeepSeek）…`
  try {
    const r = await liveReferences(q, 40, webScope.value)
    liveHits.value = r.hits
    liveDiag.value = r.diagnostics
    liveStats.value = { raw: r.candidates_raw, gated: r.after_gate, returned: r.returned }
    liveMsg.value = r.returned
      ? `检索到 ${r.returned} 条真实资料（国内信源 ${r.domestic_count ?? 0} 条，` +
        `${r.candidates_raw} 条候选 → ${r.after_gate} 条过相关性门）`
      : '本次没有可用命中，换一个更具体的英文术语试试'
  } catch (e) {
    liveMsg.value = `网页搜索失败：${String(e).slice(0, 120)}`
  } finally {
    liveBusy.value = false
    status.value = liveMsg.value
  }
}

async function doRefresh() {
  if (!task.value) { liveMsg.value = '请先生成或选择一张导图'; return }
  refreshBusy.value = true
  liveMsg.value = '正在网页搜索并由模型挂接到节点…'
  try {
    const r = await refreshReferences(task.value.id, liveQuery.value.trim(), 40)
    if (task.value) {
      task.value.references = r.references
      task.value.structure = r.structure
      task.value.layout = r.layout
      task.value.metrics = r.metrics
      if (task.value.generation) {
        task.value.generation = { ...task.value.generation, reference_mode: r.mode, external: r.external }
      }
    }
    refreshInfo.value = r.external
    const hits = r.external.hits ?? []
    if (hits.length) {
      liveHits.value = hits
      liveDiag.value = r.external.diagnostics ?? []
      liveStats.value = { raw: r.external.candidates_raw ?? 0,
        gated: r.external.after_gate ?? 0, returned: hits.length }
    }
    const ext = r.external
    liveMsg.value = r.attached
      ? `收到 ${hits.length || r.attached} 条真实资料，覆盖 ${ext.covered_nodes ?? 0}/${ext.node_count ?? 0} 个节点`
        + `（${Math.round((ext.coverage ?? 0) * 100)}%，每节点平均 ${ext.refs_per_node ?? 0} 条，共挂 ${r.attached} 处）`
        + `，去重后 ${r.total} 条不同链接`
      : `本次未得到有效挂接：${ext.reason || '换个检索词再试一次'}`
    status.value = liveMsg.value
  } catch (e) {
    liveMsg.value = `刷新失败：${String(e).slice(0, 140)}`
  } finally {
    refreshBusy.value = false
  }
}

function openCollect(h: ExternalHit) {
  collectTarget.value = h
  collectMode.value = 'new'
  collectName.value = h.title.slice(0, 40)
  collectDirection.value = dirs.value[0]?.id ?? ''
  collectKid.value = kbDetail.value?.id ?? ''
  collectMsg.value = ''
  showCollect.value = true
}
async function doCollect() {
  const h = collectTarget.value
  if (!h) return
  collectMsg.value = '正在收藏…'
  try {
    const r = await collectHit(h, collectMode.value === 'existing' ? collectKid.value : '',
      collectDirection.value, collectName.value)
    await reloadKb(r.knowledge.id)
    await selectKnowledge(r.knowledge.id)
    collectMsg.value = `已收藏到${r.mode === 'new' ? '新建' : '已有'}知识点 ${r.knowledge.id} ${r.knowledge.name}`
    status.value = collectMsg.value
    showCollect.value = false
  } catch (e) { collectMsg.value = '收藏失败：' + msg(e) }
}
async function uncollect(h: ExternalHit) {
  const target = kbItems.value.find(k => (k.references ?? []).some(r => r.url === h.url))
  if (!target) return
  try {
    await referenceDelete(target.id, h.url)
    await reloadKb(target.id)
    status.value = `已取消收藏 ${h.title}`
  } catch (e) { status.value = '取消收藏失败：' + msg(e) }
}
async function showGenerationChat() {
  assistantOpen.value = true
  showGenChat.value = true
  if (task.value && !genConversation.value.length) {
    try { genConversation.value = (await taskConversation(task.value.id)).conversation }
    catch (e) { status.value = '生成对话读取失败：' + msg(e) }
  }
}

// ---- 知识库管理：增删改查界面 ----
const showKbEdit = ref(false)
const kbEditMode = ref<'add' | 'edit'>('add')
const kbForm = ref({ name: '', summary: '', direction: '', difficulty: 2,
  key_tech: '', prerequisites: '', related: '' })
const kbMsg = ref('')
const showRefEdit = ref(false)
const refEditMode = ref<'add' | 'edit'>('add')
const refForm = ref<RefWrite & { original_url?: string }>({ title: '', url: '', type: 'doc' })
const showDirBox = ref(false)
const dirForm = ref({ id: '', name: '', tech: '', scene: '' })
const kbDataMsg = ref('')

// ---- AI 多轮对话 ----
const sessions = ref<ChatSession[]>([])
const activeSid = ref('')
const chatMessages = ref<ChatMessage[]>([])
const chatInput = ref('')
const chatContext = ref<ChatContext | null>(null)
const lastPatch = ref<{ sid: string; patch: MindPatch } | null>(null)
const chatBusy = ref(false)
const chatMsg = ref('')
const chatDeep = ref(false)

const nodes = computed<LayoutNode[]>(() => task.value?.layout.nodes ?? [])
const edges = computed(() => task.value?.layout.edges ?? [])
const metrics = computed(() => task.value?.metrics ?? null)
const selected = computed<MindNode | null>(() => findNode(task.value?.structure ?? null, selectedId.value))
const taskRefs = computed(() => task.value?.references ?? [])
const dirName = (id: string) => dirs.value.find(d => d.id === id)?.name ?? id
const uploadAccept = computed(() => (formats.value?.formats ?? []).join(','))
const importAccept = computed(() => '.json,.md,.markdown,.opml,.xml,.xmind,.mm,.puml,.plantuml')

function findNode(root: MindNode | null, id: string | null): MindNode | null {
  if (!root || !id) return null
  if (root.id === id) return root
  for (const c of root.children) {
    const hit = findNode(c, id)
    if (hit) return hit
  }
  return null
}
function removeNode(parent: MindNode, id: string): boolean {
  const i = parent.children.findIndex(c => c.id === id)
  if (i >= 0) { parent.children.splice(i, 1); return true }
  return parent.children.some(c => removeNode(c, id))
}
function msg(e: unknown): string { return e instanceof Error ? e.message : String(e) }

async function generate() {
  if (!path.value.trim()) { status.value = '请先上传/粘贴资料，或直接写一句主题用「生成导图」'; return }
  busy.value = true
  status.value = '正在解析资料、关联 AI 知识点并生成导图…'
  try {
    const r = await createTask(path.value, {
      dedup_threshold: threshold.value,
      layout_iterations: iterations.value,
      shape: shape.value,
      title: title.value.trim(),
    })
    applyTask(r)
    status.value = `已生成：${r.source}，${r.metrics.node_count} 个节点，${r.references?.length ?? 0} 条参考链接`
  } catch (e) { status.value = '生成失败：' + msg(e) }
  finally { busy.value = false }
}

async function generateKnowledge(direction: string | null = null) {
  busy.value = true
  status.value = '正在用 AI 知识点库生成导图…'
  try {
    const r = await generateKnowledgeTask(direction, shape.value)
    applyTask(r)
    tab.value = 'knowledge'
    status.value = `已由 AI 知识点库生成：${r.metrics.node_count} 个节点，引用覆盖率 ${r.metrics.reference_coverage}`
  } catch (e) { status.value = '生成失败：' + msg(e) }
  finally { busy.value = false }
}

// ---- 模型服务设置 ----
async function loadModel() {
  try { model.value = await modelStatus() }
  catch (e) { status.value = '模型状态读取失败：' + msg(e) }
}
async function openModel() {
  if (!model.value) await loadModel()
  if (model.value) {
    mBase.value = model.value.base_url
    mModel.value = model.value.model
    mDeep.value = model.value.deep_model
  }
  mKey.value = ''
  modelMsg.value = ''
  showModel.value = true
}
async function saveModel() {
  busy.value = true
  modelMsg.value = '正在保存…'
  try {
    model.value = await saveModelSettings({
      mode: 'model', base_url: mBase.value.trim(), api_key: mKey.value.trim(),
      model: mModel.value.trim(), deep_model: mDeep.value.trim(),
    })
    mKey.value = ''
    modelMsg.value = model.value.configured ? '已保存并立即生效，AI 生成可用' : '已保存，但配置不完整'
    status.value = modelMsg.value
  } catch (e) { modelMsg.value = '保存失败：' + msg(e) }
  finally { busy.value = false }
}
async function testConn() {
  busy.value = true
  modelMsg.value = '正在测试连接（会发起一次极小的真实调用）…'
  try {
    const r = await testModel()
    modelMsg.value = r.ok ? `连接成功：${r.reply ?? ''}` : `连接失败：${r.message ?? ''}`
    if (r.configured !== undefined) await loadModel()
  } catch (e) { modelMsg.value = '测试失败：' + msg(e) }
  finally { busy.value = false }
}
async function clearModel() {
  model.value = await clearModelSettings()
  mBase.value = model.value.base_url
  mModel.value = model.value.model
  mDeep.value = model.value.deep_model
  mKey.value = ''
  modelMsg.value = '已清除页面设置，回落到环境变量'
}

// ---- 四段式 AI 生成（SSE 阶段进度 → 对话节点流式显示）----
async function aiGenerate(body: AIGenerateBody, via: 'stream' | 'sync' = 'stream',
                          focusChat = false) {
  busy.value = true
  aiStages.value = []
  lastGenBody.value = { body, focusChat }
  genStreaming.value = true
  genStreamError.value = ''
  genStartInfo.value = null
  showGenChat.value = true
  if (focusChat) tab.value = 'chat'
  const opening = (body.prompt || body.topic || '本次资料').trim()
  const shapeName = body.shape === 'fishbone' ? '鱼骨图'
    : body.shape === 'flowchart' ? '流程图' : '思维导图'
  // 开场就是对话节点，不等模型返回；之后每个阶段到达再追加一条
  genConversation.value = [
    { role: 'user', stage: '用户提示词',
      content: `请围绕「${opening}」生成一张${shapeName}，并给出可核验的参考资料。`, elapsed: 0 },
    { role: 'assistant', stage: '开始',
      content: '正在连接模型服务，准备四段式生成（① 骨架 → ② 结构 → ③ 说明 → ④ 参考链接）…', elapsed: 0 },
  ]
  status.value = 'AI 生成中：① 骨架 → ② 结构 → ③ 说明 → ④ 参考链接…'
  try {
    const r = via === 'stream'
      ? await generateStream(body, s => {
          aiStages.value = [...aiStages.value, s]
          genConversation.value = [...genConversation.value, {
            role: 'assistant', stage: s.stage, content: s.detail, elapsed: s.elapsed ?? 0,
          }]
          status.value = `${s.stage}：${s.detail}`
        }, s => {
          genStartInfo.value = s
          genConversation.value = [...genConversation.value, {
            role: 'assistant', stage: '开始',
            content: `已接收任务「${s.topic}」：${s.has_material ? '含上传/粘贴材料' : '纯提示词'}，` +
              `${s.deep ? '深度思考' : '标准模式'}；按 ${s.stages.join(' → ')} 逐阶段推进，` +
              `每完成一步都会在这里出现一条对话节点。`,
            elapsed: 0,
          }]
        })
      : (body.text || body.path ? await analyzeDocument(body) : await generatePrompt(body))
    applyTask(r)
    if (r.chat_session_id) {
      activeSid.value = r.chat_session_id
      await loadSessions()
      const s = await chatSession(r.chat_session_id)
      chatMessages.value = s.messages ?? []
    }
    const g = r.generation
    const ext = g?.external
    status.value = g
      ? `${g.mode === 'model' ? 'AI 四段式生成' : '本地兜底生成'}：${g.node_count} 个节点，` +
        `引文核验 ${g.quoted_nodes} 处（覆盖率 ${g.quote_coverage}），` +
        `实时资料 ${ext?.returned ?? 0} 条挂 ${ext?.attached ?? 0} 处` +
        `（覆盖 ${ext?.covered_nodes ?? 0}/${ext?.node_count ?? 0} 节点，每节点 ${ext?.refs_per_node ?? 0} 条），` +
        `耗时 ${g.elapsed}s`
      : `已生成：${r.source}`
  } catch (e) {
    const m = msg(e)
    genStreamError.value = m
    genConversation.value = [...genConversation.value, {
      role: 'assistant', stage: '生成中断',
      content: `本轮未完成：${m}。已完成阶段仍保留在上面，可点「重试生成」重新发起。`, elapsed: 0,
    }]
    status.value = 'AI 生成失败：' + m
  } finally { genStreaming.value = false; busy.value = false }
}
function retryGenerate() {
  const last = lastGenBody.value
  if (!last || busy.value) return
  void aiGenerate(last.body, 'stream', last.focusChat)
}
function aiFromPrompt() {
  const p = aiPrompt.value.trim()
  if (!p) { status.value = '请先写一句主题或提示词'; return }
  aiGenerate({ prompt: p, shape: shape.value, deep: deep.value })
}
function aiAnalyzeCurrent() {
  const t = (title.value || aiPrompt.value || '资料分析').trim()
  aiGenerate({ topic: t, path: path.value, shape: shape.value, deep: deep.value })
}
/** 上传/粘贴后只落盘解析，不自动触发生成；由用户手动选择本地规则或 AI 分析。 */
async function afterInput(label: string) {
  status.value = `已解析 ${label} · 点「▤ 本地规则解析」走纯离线规则链，或点「✦ AI 分析当前资料」走四段式 AI 链`
}

// ---- 资料输入：上传文档 / 粘贴文本 / 导入已有导图 ----
async function onUpload(e: Event) {
  const el = e.target as HTMLInputElement
  const f = el.files?.[0]
  if (!f) return
  busy.value = true
  status.value = `正在上传并解析 ${f.name}…`
  try {
    const r = await uploadDocument(f)
    path.value = r.path
    sourceHint.value = `已上传 ${r.filename}（${r.format}，${r.size} 字节）`
    await afterInput(r.filename)
  } catch (err) { status.value = '上传失败：' + msg(err) }
  finally { busy.value = false; el.value = '' }
}
async function onPasteSubmit() {
  if (!pasted.value.trim()) return
  busy.value = true
  status.value = '正在保存粘贴的材料并解析…'
  try {
    const r = await submitText(pasted.value)
    path.value = r.path
    sourceHint.value = `已保存粘贴材料（${r.size} 字节）`
    showText.value = false
    await afterInput('粘贴材料')
  } catch (err) { status.value = '解析失败：' + msg(err) }
  finally { busy.value = false }
}
async function onImport(e: Event) {
  const el = e.target as HTMLInputElement
  const f = el.files?.[0]
  if (!f) return
  busy.value = true
  status.value = `正在导入 ${f.name}…`
  try {
    const r = await importDiagram(f, title.value.trim(), shape.value)
    applyTask(r)
    sourceHint.value = `已导入 ${f.name}（${r.format_label}，${r.metrics.node_count} 个节点，未保存状态）`
    status.value = r.warnings.join('；') || `已导入 ${r.format_label}`
  } catch (err) { status.value = '导入失败：' + msg(err) }
  finally { busy.value = false; el.value = '' }
}

function applyTask(r: TaskData) {
  task.value = r
  viewClosed.value = false
  registerTab(r)
  selectedId.value = null
  collapsed.value = new Set()
  history.value = []
  future.value = []
  genConversation.value = r.generation?.conversation ?? []
  // 启动导图就带参考资料：本次网页搜索收到的链接自动填进「网页搜索」页，无需再点一次检索
  const ext = r.generation?.external
  if (ext?.hits?.length) {
    liveHits.value = ext.hits
    liveDiag.value = ext.diagnostics ?? []
    liveStats.value = { raw: ext.candidates_raw ?? 0,
      gated: ext.after_gate ?? 0, returned: ext.hits.length }
    refreshInfo.value = ext
    liveQuery.value = ext.queries?.[0] ?? ''
    liveMsg.value = `本次生成网页搜索收到 ${ext.hits.length} 条真实资料（国内信源 ${ext.domestic_hits ?? 0} 条，` +
      `${ext.queries?.length ?? 0} 个检索方向），` +
      `覆盖 ${ext.covered_nodes ?? 0}/${ext.node_count ?? 0} 个节点（${Math.round((ext.coverage ?? 0) * 100)}%，` +
      `每节点平均 ${ext.refs_per_node ?? 0} 条），共挂 ${ext.attached ?? 0} 处：` +
      `模型 ${ext.model_attached ?? 0} / 候选补挂 ${ext.auto_attached ?? 0} / 覆盖补足 ${ext.coverage_attached ?? 0}`
  }
}

async function sync(structure: MindNode) {
  if (!task.value) return
  busy.value = true
  try {
    const r = await updateNodes(task.value.id, structure)
    task.value.structure = r.structure
    task.value.layout = r.layout
    task.value.metrics = r.metrics
    task.value.references = r.references
    status.value = '节点已更新并完成自动重排'
  } catch (e) { status.value = '操作失败：' + msg(e) }
  finally { busy.value = false }
}
function snapshot(): string { return JSON.stringify(task.value!.structure) }
function pushHistory() {
  if (!task.value) return
  history.value.push(snapshot())
  future.value = []
}
async function undo() {
  if (!history.value.length || !task.value) return
  future.value.push(snapshot())
  await sync(JSON.parse(history.value.pop()!) as MindNode)
  status.value = '已撤销'
}
async function redo() {
  if (!future.value.length || !task.value) return
  history.value.push(snapshot())
  await sync(JSON.parse(future.value.pop()!) as MindNode)
  status.value = '已重做'
}
async function rename() {
  if (!selected.value || !editLabel.value.trim()) return
  pushHistory()
  selected.value.label = editLabel.value.trim()
  await sync(task.value!.structure)
}
async function addChild() {
  if (!selected.value) return
  pushHistory()
  custom += 1
  selected.value.children.push({
    id: `n_custom_${custom}`, label: '新节点', level: selected.value.level + 1,
    children: [], source_ref: {}, refs: [], knowledge: [], note: '',
  })
  await sync(task.value!.structure)
}
async function remove() {
  if (!selected.value || selected.value.id === 'root' || !task.value) return
  pushHistory()
  removeNode(task.value.structure, selected.value.id)
  selectedId.value = null
  await sync(task.value.structure)
}
async function relayout() { if (task.value) await sync(task.value.structure) }

function onSelect(id: string) {
  selectedId.value = id
  editLabel.value = findNode(task.value?.structure ?? null, id)?.label ?? ''
  tab.value = 'node'
  if (!inspectorOpen.value) status.value = `已选中「${editLabel.value}」· 点右边缘箭头或顶栏「◧ 面板」展开节点详情`
}
function onToggle(id: string) {
  const s = new Set(collapsed.value)
  if (s.has(id)) s.delete(id); else s.add(id)
  collapsed.value = s
}
function onMove(p: { id: string; x: number; y: number }) {
  const n = nodes.value.find(x => x.id === p.id)
  if (n) { n.x = p.x; n.y = p.y }
}
function onRefs(id: string) { onSelect(id) }
function exportName(fmt: Fmt): string {
  const m = EXPORT_META[fmt]
  const base = (task.value?.source || task.value?.id || '导图')
    .replace(/[\\/:*?"<>|\r\n\t]+/g, '_').trim().slice(0, 48)
  return `MindWeaver_${base}_${m.suffix}.${m.ext}`
}

async function fetchExport(fmt: Fmt): Promise<Blob> {
  const url = exportUrl(task.value!.id, fmt)
  const r = await fetch(url)
  if (!r.ok) throw new Error(`服务端返回 HTTP ${r.status}`)
  return r.blob()
}

async function fallbackDownload(fmt: Fmt, name: string) {
  exportBusy.value = true
  status.value = `正在下载 ${EXPORT_META[fmt].label}…`
  try {
    const blob = await fetchExport(fmt)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = name
    a.style.display = 'none'
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000)
    status.value = `已下载 ${name}（如需每次选择目录，请在浏览器下载设置开启「下载前询问保存位置」）`
  } catch (e) { status.value = '导出失败：' + msg(e) }
  finally { exportBusy.value = false }
}

async function doExport(fmt: Fmt) {
  if (!task.value || exportBusy.value) return
  const meta = EXPORT_META[fmt]
  const name = exportName(fmt)
  const picker = (window as unknown as PickerWindow).showSaveFilePicker
  if (picker) {
    let handle: SaveFileHandle
    try {
      // 必须在点击手势内先弹出「选择保存位置」窗口，取到句柄后再拉数据写入
      handle = await picker.call(window, {
        suggestedName: name,
        types: [{ description: meta.label, accept: { [meta.mime]: ['.' + meta.ext] } }],
      })
    } catch (e) {
      if ((e as { name?: string })?.name === 'AbortError') { status.value = '已取消导出'; return }
      await fallbackDownload(fmt, name) // 被策略禁用时退回普通下载
      return
    }
    exportBusy.value = true
    status.value = `正在导出 ${meta.label}…`
    try {
      const blob = await fetchExport(fmt)
      const w = await handle.createWritable()
      await w.write(blob)
      await w.close()
      status.value = `已保存 ${name}`
    } catch (e) { status.value = '导出失败：' + msg(e) }
    finally { exportBusy.value = false }
    return
  }
  await fallbackDownload(fmt, name)
}

// ---- 知识点 ----
async function loadKnowledge() {
  try {
    dirs.value = await knowledgeDirections()
    kbStats.value = await knowledgeStats()
    formats.value = await supportedFormats()
    kbItems.value = await knowledgeList()
    model.value = await modelStatus()
    const r = await allReferences()
    refLinks.value = r.links
  } catch (e) { status.value = '知识点库加载失败：' + msg(e) }
}
async function refreshKbList() {
  try { kbItems.value = await knowledgeList(kbDirection.value, kbQuery.value) }
  catch (e) { status.value = '检索失败：' + msg(e) }
}
async function selectKnowledge(kid: string) {
  try {
    kbDetail.value = await knowledgeGet(kid)
    linkKid.value = kid
  } catch (e) { status.value = '读取知识点失败：' + msg(e) }
}
async function doAnswer() {
  if (!answerQuery.value.trim()) return
  try {
    answer.value = await knowledgeAnswer(answerQuery.value.trim(), 3)
    status.value = `离线检索完成，命中 ${answer.value.hits.length} 个知识点`
  } catch (e) { status.value = '检索失败：' + msg(e) }
}
async function linkToNode() {
  if (!task.value || !selected.value || !linkKid.value) return
  busy.value = true
  try {
    const r = await linkKnowledge(task.value.id, selected.value.id, linkKid.value)
    task.value.structure = r.structure
    task.value.layout = r.layout
    task.value.metrics = r.metrics
    task.value.references = r.references
    status.value = `已把 ${linkKid.value} 挂到节点 ${selected.value.id}，参考链接同步更新`
  } catch (e) { status.value = '关联失败：' + msg(e) }
  finally { busy.value = false }
}

// ---- 知识库管理：知识点 / 参考链接 / 方向的增删改查 ----
function splitList(s: string): string[] {
  return s.split(/[,，、;；\n]/).map(x => x.trim()).filter(Boolean)
}
async function reloadKb(selectId?: string) {
  try {
    dirs.value = await knowledgeDirections()
    kbStats.value = await knowledgeStats()
    kbItems.value = await knowledgeList(kbDirection.value, kbQuery.value)
    const r = await allReferences()
    refLinks.value = r.links
    const id = selectId ?? kbDetail.value?.id
    if (id) kbDetail.value = await knowledgeGet(id)
  } catch (e) { status.value = '知识库刷新失败：' + msg(e) }
}
function openKbNew() {
  kbEditMode.value = 'add'
  kbForm.value = { name: '', summary: '', direction: dirs.value[0]?.id ?? 'agent',
    difficulty: 2, key_tech: '', prerequisites: '', related: '' }
  kbMsg.value = ''
  showKbEdit.value = true
}
function openKbEdit() {
  const k = kbDetail.value
  if (!k) return
  kbEditMode.value = 'edit'
  kbForm.value = { name: k.name, summary: k.summary, direction: k.direction,
    difficulty: k.difficulty, key_tech: k.key_tech.join('、'),
    prerequisites: k.prerequisites.join('、'), related: k.related.join('、') }
  kbMsg.value = ''
  showKbEdit.value = true
}
async function saveKb() {
  const f = kbForm.value
  const payload = { name: f.name.trim(), summary: f.summary.trim(), direction: f.direction,
    difficulty: Number(f.difficulty), key_tech: splitList(f.key_tech),
    prerequisites: splitList(f.prerequisites), related: splitList(f.related) }
  kbMsg.value = '正在保存…'
  try {
    const r = kbEditMode.value === 'add'
      ? await knowledgeAdd(payload)
      : await knowledgeUpdate(kbDetail.value!.id, payload)
    await reloadKb(r.id)
    linkKid.value = r.id
    showKbEdit.value = false
    kbDataMsg.value = `已${kbEditMode.value === 'add' ? '新增' : '更新'}知识点 ${r.id} ${r.name}`
    status.value = kbDataMsg.value
  } catch (e) { kbMsg.value = '保存失败：' + msg(e) }
}
async function deleteKb() {
  const k = kbDetail.value
  if (!k) return
  try {
    await knowledgeDelete(k.id)
    kbDetail.value = null
    await reloadKb()
    kbDataMsg.value = `已删除知识点 ${k.id}`
    status.value = kbDataMsg.value
  } catch (e) { kbDataMsg.value = '删除失败：' + msg(e) }
}
function openRefNew() {
  refEditMode.value = 'add'
  refForm.value = { title: '', url: '', type: 'doc' }
  showRefEdit.value = true
}
function openRefEdit(r: ReferenceItem) {
  refEditMode.value = 'edit'
  refForm.value = { title: r.title, url: r.url, type: r.type, original_url: r.url }
  showRefEdit.value = true
}
async function saveRef() {
  const k = kbDetail.value
  if (!k) return
  const f = refForm.value
  const body: RefWrite = { title: f.title.trim() || f.url.trim(), url: f.url.trim(), type: f.type }
  try {
    if (refEditMode.value === 'add') await referenceAdd(k.id, body)
    else await referenceUpdate(k.id, f.original_url ?? f.url, body)
    await reloadKb(k.id)
    showRefEdit.value = false
    status.value = `已${refEditMode.value === 'add' ? '新增' : '更新'}参考链接`
  } catch (e) { kbDataMsg.value = '链接保存失败：' + msg(e) }
}
async function deleteRef(url: string) {
  const k = kbDetail.value
  if (!k) return
  try {
    await referenceDelete(k.id, url)
    await reloadKb(k.id)
    status.value = `已删除参考链接 ${url}`
  } catch (e) { kbDataMsg.value = '链接删除失败：' + msg(e) }
}
async function addDir() {
  const d = dirForm.value
  if (!d.id.trim()) return
  try {
    await directionAdd({ id: d.id.trim(), name: d.name.trim() || d.id.trim(),
      tech: d.tech.trim(), scene: d.scene.trim() })
    dirForm.value = { id: '', name: '', tech: '', scene: '' }
    await reloadKb()
    status.value = '已新增方向'
  } catch (e) { kbDataMsg.value = '方向新增失败：' + msg(e) }
}
async function deleteDir(did: string) {
  try {
    await directionDelete(did)
    await reloadKb()
    status.value = `已删除方向 ${did}`
  } catch (e) { kbDataMsg.value = '方向删除失败：' + msg(e) }
}

// ---- AI 多轮对话（选中节点资料 + 最新大纲进上下文）----
async function loadSessions() {
  try { sessions.value = await chatSessions() }
  catch (e) { chatMsg.value = '会话列表加载失败：' + msg(e) }
}
async function newSession() {
  try {
    const s = await chatSessionCreate(task.value?.id ?? '', '')
    await loadSessions()
    activeSid.value = s.id
    chatMessages.value = []
    chatContext.value = null
    lastPatch.value = null
    chatMsg.value = '新会话已创建，可直接提问；选中画布节点后会自动带上它的资料'
  } catch (e) { chatMsg.value = '创建会话失败：' + msg(e) }
}
async function selectSession(sid: string) {
  activeSid.value = sid
  try {
    const s = await chatSession(sid)
    chatMessages.value = s.messages ?? []
    chatContext.value = null
    lastPatch.value = null
  } catch (e) { chatMsg.value = '读取会话失败：' + msg(e) }
}
async function sendChat(text?: string) {
  const content = (text ?? chatInput.value).trim()
  if (!content) return
  if (!activeSid.value) await newSession()
  if (!activeSid.value) return
  chatBusy.value = true
  chatMsg.value = '模型思考中（本轮带上选中节点资料与最新导图大纲）…'
  try {
    const r = await chatSend(activeSid.value, content, selectedId.value ?? '', chatDeep.value,
                             task.value?.id ?? '')
    const s = await chatSession(activeSid.value)
    chatMessages.value = s.messages ?? []
    chatContext.value = r.context
    lastPatch.value = r.patch ? { sid: activeSid.value, patch: r.patch } : null
    chatInput.value = ''
    chatMsg.value = (r.patch
      ? `已回复，并给出 ${r.patch.operations.length} 条导图修改建议（可一键应用）`
      : `已回复 · 上下文 ${r.context.history_turns} 条消息 / 大纲 ${r.context.outline_nodes} 节点`) +
      (r.context.rebound ? '（会话已绑定到当前导图）' : '')
    await loadSessions()
  } catch (e) { chatMsg.value = '对话失败：' + msg(e) }
  finally { chatBusy.value = false }
}
function quickChat(text: string) {
  assistantOpen.value = true
  chatInput.value = text
  void sendChat(text)
}
async function applyChat() {
  if (!lastPatch.value) return
  chatBusy.value = true
  try {
    const anchor = selectedId.value ?? ''
    const query = `${task.value?.structure?.label ?? ''} ${chatContext.value?.node_label ?? ''}`.trim()
    const r = await chatApply(lastPatch.value.sid, lastPatch.value.patch,
                              task.value?.id ?? '', anchor, query)
    if (task.value && r.id === task.value.id) {
      task.value.structure = r.structure
      task.value.layout = r.layout
      task.value.metrics = r.metrics
      task.value.references = r.references
    }
    lastPatch.value = null
    const w = r.web_search
    chatMsg.value = `已应用 ${r.applied} 条修改` +
      (anchor ? `（新增分支挂在选中节点 ${r.anchor || anchor} 下）` : '') +
      `，导图现有 ${r.metrics.node_count} 个节点` +
      (w ? `；网页搜索补 ${w.attached} 条最新资料，覆盖 ${w.covered_nodes}/${w.node_count} 节点，` +
           `网络资料占比 ${(w.web_ratio * 100).toFixed(0)}%、知识库占比 ${(w.kb_ratio * 100).toFixed(0)}%` : '') +
      (r.fixes?.length ? `；位置校正：${r.fixes.join('；')}` : '') +
      (r.skipped.length ? `；跳过：${r.skipped.join('；')}` : '')
    status.value = chatMsg.value
  } catch (e) { chatMsg.value = '应用失败：' + msg(e) }
  finally { chatBusy.value = false }
}
async function deleteChat() {
  if (!activeSid.value) return
  try {
    await chatSessionDelete(activeSid.value)
    activeSid.value = ''
    chatMessages.value = []
    chatContext.value = null
    lastPatch.value = null
    await loadSessions()
    chatMsg.value = '会话已删除'
  } catch (e) { chatMsg.value = '删除会话失败：' + msg(e) }
}

watch(tab, (t) => {
  if (t === 'chat') loadSessions()
})
watch([kbDirection, kbQuery], refreshKbList)
watch(shape, async (s) => {
  if (!task.value) return
  busy.value = true
  status.value = `正在切换为 ${s}（只重排布局，不重新生成）…`
  try {
    const r = await changeShape(task.value.id, s)
    task.value.layout = r.layout
    task.value.metrics = r.metrics
    task.value.params = r.params
    status.value = `已切换为 ${s}，${r.metrics.node_count} 个节点及其资料全部保留`
  } catch (e) { status.value = '图型切换失败：' + msg(e) }
  finally { busy.value = false }
})
// ---- 刷新恢复：按上次打开的多标签恢复（无效任务自动剔除），绝不自动触发生成 ----
async function restoreLatestTask(fromUser = false) {
  try {
    const list = await listTasks()
    if (!list.length) {
      if (!docTabs.value.length)
        status.value = '欢迎使用：在上方写一句主题后点「生成导图」即可开始（刷新不会自动生成）'
      return
    }
    const valid = new Set(list.map(t => t.id))
    if (!fromUser) {
      try {
        const raw = JSON.parse(localStorage.getItem(TABS_STORE) || 'null') as
          { activeKey?: string; tabs?: Array<{ key?: string; taskId?: string; title?: string }> } | null
        const tabs: DocTab[] = (raw?.tabs ?? [])
          .filter(t => t?.taskId && valid.has(String(t.taskId)))
          .map(t => ({ key: String(t.key || tabKey()), taskId: String(t.taskId), title: String(t.title || '未命名导图') }))
        if (tabs.length) {
          docTabs.value = tabs
          const want = tabs.find(t => t.key === raw?.activeKey) ?? tabs[0]
          activeKey.value = want.key
          await loadTab(want)
          status.value = `已恢复 ${tabs.length} 个标签页：${tabs.map(t => `「${t.title}」`).join('、')}；` +
            `新导图点底部「＋」（不会自动生成）`
          return
        }
      } catch { /* 本地记录损坏则回落为只恢复最近一次导图 */ }
    }
    const r = await getTask(list[0].id)
    applyTask(r)
    // 一并回放这次生成的对话与可继续追问的会话
    try {
      const conv = await taskConversation(r.id)
      if (!genConversation.value.length && conv.conversation?.length)
        genConversation.value = conv.conversation
      if (conv.chat_session_id) {
        activeSid.value = conv.chat_session_id
        const s = await chatSession(conv.chat_session_id)
        chatMessages.value = s.messages ?? []
      }
    } catch { /* 早期任务没有会话记录，导图本身已恢复 */ }
    status.value = `已恢复上次导图「${r.source}」（${r.metrics.node_count} 个节点、` +
      `${r.references?.length ?? 0} 条参考链接）；新导图请在上方写主题后点「生成导图」`
  } catch (e) {
    status.value = '未找到可恢复的导图，请在上方写主题后点「生成导图」：' + msg(e)
  }
}

// 根节点改名时同步标签标题；标签增删改标题都自动持久化
watch(() => task.value?.structure?.label, v => {
  const label = (v ?? '').trim()
  if (!label || GENERIC_TITLES.has(label)) return
  const t = docTabs.value.find(x => x.key === activeKey.value)
  if (t && t.taskId && t.title !== label) t.title = label
})
watch(docTabs, saveTabs, { deep: true })

onMounted(async () => {
  await loadModel()
  await loadKnowledge()
  await selectKnowledge('K12')
  await loadSessions()
  // 刷新只恢复上次导图；四段式生成一律由用户点「生成导图」/回车手动触发
  await restoreLatestTask()
})
</script>
<template>
  <div class="app" @click.capture="onRootCapture">
    <header class="topbar">
      <button class="icon-btn" :class="{ on: assistantOpen }" title="AI 智能体面板" @click="assistantOpen = !assistantOpen">☰</button>
      <div class="doc-title">思维导图 <span class="star">☆</span></div>
      <span class="brand-full" title="MindWeaver 基于大模型的多源资料结构化导图生成与可视化编辑系统">MindWeaver · 基于大模型的多源资料结构化导图生成与可视化编辑系统</span>
      <span class="tb-sep"></span>
      <div class="tb-group">
        <button class="tb" :disabled="!task" title="选中中心主题" @click="onSelect('root')">▣ <span>中心主题</span></button>
        <button class="tb" :disabled="!selected" title="在选中节点下新增分支" @click="addChild">⊕ <span>分支主题</span></button>
        <span class="tb-sep slim"></span>
        <button class="tb" :disabled="!task || !history.length" title="撤销" @click="undo">↶</button>
        <button class="tb" :disabled="!task || !future.length" title="重做" @click="redo">↷</button>
        <button class="tb" :disabled="!task" title="重新布局" @click="relayout">⌗ <span>重新布局</span></button>
        <div class="dropdown">
          <button class="tb" @click="menu('insert')">插入 <span class="caret">⌄</span></button>
          <div v-if="showInsert" class="menu" @click="closeMenus">
            <div class="menu-title">编辑</div>
            <button :disabled="!selected" @click="addChild">⊕ 新增子节点</button>
            <button :disabled="!selected || selected.id === 'root'" @click="remove">✕ 删除节点</button>
            <button :disabled="!selected" @click="rename">✎ 保存标签修改</button>
            <button :disabled="!selected || !linkKid" @click="linkToNode">⌁ 关联知识点</button>
            <div class="menu-title">视图</div>
            <button :disabled="!task" @click="relayout">⌗ 重新布局</button>
            <button @click="showMiniMap = !showMiniMap">{{ showMiniMap ? '隐藏' : '显示' }}全图导航</button>
            <button @click="showOutline = true">☰ 打开大纲</button>
          </div>
        </div>
      </div>
      <span class="tb-grow"></span>
      <div class="tb-group right">
        <div class="dropdown">
          <button class="tb" @click="menu('import')">导入 <span class="caret">⌄</span></button>
          <div v-if="showImportMenu" class="menu" @click="closeMenus">
            <div class="menu-title">资料与导图</div>
            <button @click="fileInput?.click()">📄 上传文档</button>
            <button @click="showText = true">✎ 粘贴材料</button>
            <button @click="importInput?.click()">⇲ 导入导图</button>
            <button @click="showLocalSources = !showLocalSources">{{ showLocalSources ? '收起' : '展开' }}本地资料条</button>
            <button :disabled="busy" @click="generate">▤ 本地规则解析</button>
            <button :disabled="busy" @click="aiAnalyzeCurrent">✦ AI 分析当前资料</button>
            <button :disabled="busy" @click="generateKnowledge(null)">◈ 知识点导图</button>
          </div>
        </div>
        <div class="dropdown">
          <button class="tb" @click="menu('export')">导出 <span class="caret">⌄</span></button>
          <div v-if="showExportMenu" class="menu" @click="closeMenus">
            <div class="menu-title">选择保存位置后下载</div>
            <button :disabled="!task || exportBusy" @click="doExport('svg')">SVG 矢量图</button>
            <button :disabled="!task || exportBusy" @click="doExport('markdown')">Markdown 大纲</button>
            <button :disabled="!task || exportBusy" @click="doExport('references/markdown')">参考链接清单</button>
            <button :disabled="!task || exportBusy" @click="doExport('json')">JSON 任务数据</button>
          </div>
        </div>
        <div class="dropdown">
          <button class="tb" @click="menu('params')">⚙ <span>生成参数</span></button>
          <div v-if="showParams" class="menu params">
            <div class="menu-title">生成参数</div>
            <label class="menu-field">图型
              <select v-model="shape" class="sel wide">
                <option value="mindmap">思维导图</option>
                <option value="flowchart">流程图</option>
                <option value="fishbone">鱼骨图</option>
              </select>
            </label>
            <label class="menu-field">去重阈值<input v-model.number="threshold" type="number" step="0.05" min="0" max="1" class="num wide" /></label>
            <label class="menu-field">布局迭代<input v-model.number="iterations" type="number" min="0" max="300" class="num wide" /></label>
            <p class="hint">参数只影响下一次「解析生成」；AI 一句话生成走四段式链路。</p>
          </div>
        </div>
        <button class="tb" @click="openModel">模型服务</button>
        <div v-if="!inspectorOpen" class="dropdown">
          <button class="tb" title="面板入口（点选后自动展开右侧属性面板）" @click="menu('panels')">⋯</button>
          <div v-if="showPanels" class="menu right" @click="closeMenus">
            <div class="menu-title">面板入口（自动展开右栏）</div>
            <button @click="showPanel('node')">节点</button>
            <button @click="showPanel('refs')">资料</button>
            <button @click="showPanel('web')">网页搜索</button>
            <button @click="showPanel('knowledge')">知识库</button>
            <button @click="showPanel('stats')">项目统计与质量指标</button>
            <button @click="showGenerationChat">查看生成对话</button>
            <button @click="showOutline = true">打开大纲</button>
            <button @click="openModel">模型服务设置</button>
          </div>
        </div>
        <button class="tb" :class="{ on: inspectorOpen }"
                :title="inspectorOpen ? '收起右侧属性面板' : '展开右侧属性面板'"
                @click="toggleInspector">◧ <span>面板</span></button>
        <button class="share" @click="showAbout = true">分享</button>
      </div>
      <input ref="fileInput" type="file" class="hidden-file" :accept="uploadAccept" @change="onUpload" />
      <input ref="importInput" type="file" class="hidden-file" :accept="importAccept" @change="onImport" />
    </header>
    <!-- WPS 式文档标签条：所有已打开的导图并排显示，当前标签为白色卡片，＋ 只追加不覆盖 -->
    <nav class="tabstrip">
      <div class="tabstrip-list">
        <div v-for="t in docTabs" :key="t.key" class="tab-card" :class="{ on: t.key === activeKey }"
             :title="t.title + (t.taskId ? '' : '（空白标签）')" @click="selectTab(t.key)">
          <svg class="tab-ico" viewBox="0 0 16 16" aria-hidden="true">
            <rect x="1" y="1" width="14" height="14" rx="3.5" fill="#6a5cf0" />
            <circle cx="4.4" cy="8" r="1.5" fill="#fff" />
            <circle cx="11.4" cy="4.4" r="1.25" fill="#fff" />
            <circle cx="11.4" cy="11.6" r="1.25" fill="#fff" />
            <path d="M5.8 8 L10.3 5 M5.8 8 L10.3 11" stroke="#fff" stroke-width="1" fill="none" />
          </svg>
          <span class="tab-title">{{ t.title }}</span>
          <button class="tab-x" title="关闭这个标签（数据不删除，其它标签不受影响）" @click.stop="closeTab(t.key)">✕</button>
        </div>
        <span v-if="!docTabs.length" class="tab-empty">还没有打开的导图标签 · 点右侧 ＋ 新建</span>
      </div>
      <div class="tabstrip-actions">
        <button class="tab-add" title="新建空白导图标签（写主题后手动生成，已有标签保留）" @click="newDocument">＋</button>
        <div class="dropdown">
          <button class="tab-more-btn" title="全部已打开的导图标签" @click="menu('tabs')">⌄</button>
          <div v-if="showTabsMenu" class="menu right tabs-menu" @click="closeMenus">
            <div class="menu-title">已打开的导图标签（{{ docTabs.length }}）</div>
            <button v-for="t in docTabs" :key="t.key" :class="{ on: t.key === activeKey }"
                    @click="selectTab(t.key)">{{ t.title }}</button>
          </div>
        </div>
      </div>
    </nav>
    <main class="body">
      <aside v-if="assistantOpen" class="assistant">
        <div class="assistant-head">
          <span class="a-logo">✦</span><b>智能体</b>
          <span class="a-sub">编辑导图 / 先聊一聊</span>
          <label class="chk" title="深度思考模型"><input v-model="chatDeep" type="checkbox" /> 深度</label>
        </div>
        <div class="assistant-scroll">
          <div v-if="showGuide" class="guide-card">
            <b>智能体的两种用法</b>
            <p>1　编辑导图：让智能体补充内容、展开思路或调整样式。</p>
            <p>2　或者先聊一聊：开启讨论模式，只讨论，不修改导图。</p>
            <div class="guide-foot"><span class="dots"><i></i><i></i><i></i></span><button class="mini" @click="showGuide = false">跳过</button></div>
          </div>
          <div class="gen-chat-card" :class="{ streaming: genStreaming }">
            <div class="gen-chat-head">
              <b>生成导图的对话（{{ genConversation.length }} 节点）</b>
              <span v-if="genStreaming" class="gen-live"><i></i> 正在流式生成</span>
              <span v-else-if="genStreamError" class="gen-state bad">未完成</span>
              <span v-else-if="genConversation.length" class="gen-state ok">已完成</span>
              <button class="mini" @click="showGenChat = !showGenChat">{{ showGenChat ? '收起' : '展开' }}</button>
            </div>
            <p class="hint" v-if="showGenChat && genStartInfo">
              主题「{{ genStartInfo.topic }}」· {{ genStartInfo.shape }} ·
              {{ genStartInfo.deep ? '深度思考' : '标准模式' }} ·
              {{ genStartInfo.has_material ? '含上传/粘贴材料' : '纯提示词' }} ·
              {{ genStartInfo.stages.join(' → ') }}
            </p>
            <div v-if="showGenChat" class="gen-chat" ref="genChatEl">
              <div v-for="(t, i) in genConversation" :key="i" class="gen-bubble"
                   :class="[t.role, { streaming: genStreaming && i === genConversation.length - 1 }]">
                <span class="stage-chip">{{ t.stage }}</span>
                <span class="turn-time" v-if="t.elapsed">{{ t.elapsed }}s</span>
                <div class="bubble-text">{{ t.content }}</div>
              </div>
              <p v-if="!genConversation.length" class="hint">等待生成开始…</p>
            </div>
            <div v-if="genStreamError" class="gen-error">
              <span>本轮未完成：{{ genStreamError }}</span>
              <button class="mini" :disabled="busy" @click="retryGenerate">重试生成</button>
            </div>
            <p class="hint" v-if="showGenChat">下方会话已自动带上本次生成结果，可直接继续多轮追问。</p>
          </div>
          <details class="fold">
            <summary>会话与上下文</summary>
            <div class="btns">
              <button class="primary" @click="newSession">＋ 新会话</button>
              <button :disabled="!activeSid" @click="deleteChat">删除会话</button>
            </div>
            <select v-model="activeSid" class="sel wide" @change="selectSession(activeSid)">
              <option value="">选择会话…</option>
              <option v-for="s in sessions" :key="s.id" :value="s.id">{{ s.title }}（{{ s.n ?? 0 }} 条）</option>
            </select>
            <p class="hint">每轮自动带上：最新导图大纲（带节点 id）＋ 选中节点的说明/原文片段/参考链接/知识点 ＋ 最近 12 条历史消息。</p>
          <div class="chat-context" v-if="chatContext">
            <b>本轮上下文</b>
            <p class="hint">模型 {{ chatContext.model }} · 大纲 {{ chatContext.outline_nodes }} 节点 · 历史 {{ chatContext.history_turns }} 条 · 图型 {{ chatContext.shape }}</p>
            <p class="hint" v-if="chatContext.rebound">会话原先绑定的是另一张导图，本轮已自动改绑到当前画布导图</p>
            <p class="hint" v-if="chatContext.node_label">选中节点：{{ chatContext.node_label }}（{{ chatContext.node_id }}）</p>
            <p class="hint" v-if="chatContext.live_hits">本轮网页实时资料 {{ chatContext.live_hits }} 条（国内 {{ chatContext.live_domestic }} 条优先），答复以网络最新资料为主，知识库/本地资料只作印证</p>
            <details v-if="chatContext.live_material" class="live-details">
              <summary>查看本轮网页最新资料</summary>
              <p class="snippet">{{ chatContext.live_material }}</p>
            </details>
            <p class="snippet" v-if="chatContext.node_material">{{ chatContext.node_material }}</p>
            <p class="hint" v-else>未选中节点，本轮按整张导图作答</p>
          </div>
          </details>
          <div class="chat-log">
            <div v-for="m in chatMessages" :key="m.id" class="bubble" :class="m.role">
              <b>{{ m.role === 'user' ? '我' : 'AI' }}</b>
              <div class="bubble-text">{{ m.content }}</div>
              <span v-if="m.patch" class="tag">含 {{ m.patch.operations.length }} 条导图修改建议</span>
            </div>
            <p v-if="!chatMessages.length" class="hint">还没有消息。选中画布节点后问一句，或点下方快捷指令。</p>
          </div>
          <div v-if="lastPatch" class="card">
            <b>导图修改建议（{{ lastPatch.patch.operations.length }} 条）</b>
            <ul><li v-for="(op, i) in lastPatch.patch.operations" :key="i">{{ op.op }} · {{ op.label ?? op.id ?? op.parent }}</li></ul>
            <p class="hint" v-if="selectedId">新增分支会挂到选中节点 {{ selectedId }} 下，并自动触发网页搜索补齐最新资料</p>
            <p class="hint" v-else>未选中节点时新增分支挂到根节点；应用后仍会为每个节点补网页资料</p>
            <button class="primary" :disabled="chatBusy" @click="applyChat">应用修改到当前导图</button>
          </div>
          <p class="hint" :class="chatMsg.includes('失败') ? 'bad' : 'ok'">{{ chatMsg }}</p>
          <p v-if="model?.configured !== true" class="hint bad">模型未配置：AI 对话不可用，请先在「模型服务」里填配置。</p>
        </div>
        <div class="assistant-input">
          <details class="fold quick">
            <summary>快捷指令</summary>
            <div class="btns">
              <button class="mini" @click="quickChat('请解释这个节点，并说明它的原文依据与参考链接')">解释选中节点</button>
              <button class="mini" @click="quickChat('在选中节点下补充两个子分支（add 的 parent 用选中节点 id），并为新增节点实时网页搜索最新资料，输出 mindmap-patch 补丁')">扩充分支</button>
              <button class="mini" @click="quickChat('这张导图分了哪些方向？各举一个关键节点')">梳理全图</button>
            </div>
          </details>
          <div class="chat-input">
            <textarea v-model="chatInput" rows="2" placeholder="围绕当前导图连续追问…（Enter 发送）"
                      @keyup.enter.exact.prevent="sendChat()"></textarea>
            <div class="btns">
              <button class="primary" :disabled="chatBusy || model?.configured !== true" @click="sendChat()">发送</button>
              
            </div>
          </div>
        </div>
      </aside>
      <section class="center">
        <div class="generate-bar">
          <span class="gb-label">✦ AI 生成</span>
          <input v-model="aiPrompt" ref="promptRef" class="prompt-in"
                 placeholder="写一句主题/提示词，例如：用思维导图讲清 MCP 协议与 Agent 记忆"
                 title="写一句主题即可出图；生成时自动网页搜索参考资料并挂到节点"
                 @keyup.enter="aiFromPrompt" />
          <button class="primary" :disabled="busy" @click="aiFromPrompt">{{ busy ? '生成中…' : '生成导图' }}</button>
          <label class="chk"><input v-model="deep" type="checkbox" /> 深度思考</label>
          <span class="gb-status" :title="model?.hint ?? ''">
            {{ lastStage ? lastStage.stage + '：' + lastStage.detail
               : (model?.configured ? '模型就绪 · 骨架 → 结构 → 说明 → 实时链接' : '未配置模型 · 用本地兜底并明确标注') }}
          </span>
          <span v-if="liveHits.length" class="tag live">网页资料 {{ liveHits.length }} 条 · 覆盖 {{ liveExternal?.covered_nodes ?? 0 }}/{{ liveExternal?.node_count ?? 0 }} 节点</span>
        </div>
        <div v-if="showLocalSources" class="local-bar">
          <span class="sb-step">本地资料</span>
          <input v-model="path" class="path" placeholder="资料路径（可选）" @keyup.enter="generate" />
          <button class="src" :disabled="busy" @click="fileInput?.click()">📄 上传文档</button>
          <button class="src" :disabled="busy" @click="showText = true">✎ 粘贴材料</button>
          <button class="src" :disabled="busy" @click="importInput?.click()">⇲ 导入导图</button>
          <input v-model="title" class="title-in" placeholder="中心主题（可选）" />
          <button :disabled="busy" @click="generate">本地规则解析</button>
          <button :disabled="busy" @click="aiAnalyzeCurrent">AI 分析当前资料</button>
          <button :disabled="busy" @click="generateKnowledge(null)">知识点导图</button>
          <span class="sb-hint" :title="formats?.hint ?? ''">
            {{ sourceHint || (formats ? `支持 ${formats.formats.length} 种资料格式 · ${Object.keys(formats.import_formats).length} 种导图导入` : '加载格式…') }}
          </span>
        </div>
        <div v-if="viewClosed || !task" class="empty-canvas">
          <b>{{ viewClosed ? '空白导图标签页' : '还没有导图' }}</b>
          <p v-if="viewClosed">这是一个新的空白标签页，<b>其它标签里的导图仍然保留</b>，点底部对应标签即可切回。在上方写一句主题后点「生成导图」即可出图，不会自动生成。</p>
          <template v-else>
            <p>在上方「✦ AI 生成」条写一句主题或提示词，点「生成导图」开始；刷新页面只会恢复上次打开的标签页，不会自动生成。</p>
            <p class="hint">也可以在「导入 ⌄」里上传文档、粘贴材料或导入已有导图。</p>
          </template>
          <div v-if="viewClosed && docTabs.some(t => t.taskId)" class="btns">
            <button @click="openDocument">↩ 打开最近的导图</button>
          </div>
        </div>
        <MindMapCanvas v-else :nodes="nodes" :edges="edges" :selected-id="selectedId"
                       :collapsed="collapsed" :mini="showMiniMap" ref="canvasRef" @zoom="zoomLabel = $event" :reset-key="`${task?.id ?? ''}|${metrics?.shape ?? ''}`"
                       @select="onSelect" @toggle="onToggle"
                       @move="onMove" @refs="onRefs" />
      </section>
      <aside v-if="inspectorOpen" class="inspector">
        <div class="inspector-tabs">
          <button :class="{ on: tab === 'node' }" @click="tab = 'node'">节点</button>
          <button :class="{ on: tab === 'refs' }" @click="tab = 'refs'">资料</button>
          <button :class="{ on: tab === 'web' }" @click="tab = 'web'">网页搜索</button>
          <button :class="{ on: tab === 'knowledge' }" @click="tab = 'knowledge'">知识库</button>
          <div class="dropdown">
            <button class="tab-more" @click="menu('more')">更多 <span class="caret">⌄</span></button>
            <div v-if="showMore" class="menu right" @click="closeMenus">
              <div class="menu-title">更多面板</div>
              <button @click="tab = 'stats'">项目统计与质量指标</button>
              <button @click="showGenerationChat">查看生成对话</button>
              <button @click="showOutline = true">打开大纲</button>
              <button @click="openModel">模型服务设置</button>
            </div>
          </div>
          <button class="insp-collapse" :title="'收起右侧属性面板（右边缘箭头或顶栏 ◧ 面板 可再展开）'"
                  @click="toggleInspector">»</button>
        </div>
        <!-- 节点详情与溯源 -->
        <template v-if="tab === 'node'">
          <h3>节点详情与溯源</h3>
          <template v-if="selected">
            <div class="kv"><span>节点 ID</span><b>{{ selected.id }}</b></div>
            <div class="kv"><span>层级</span><b>{{ selected.level }}</b></div>
            <label class="field">标签<input v-model="editLabel" @keyup.enter="rename" /></label>
            <div class="btns">
              <button @click="rename">保存标签</button>
              <button @click="addChild">新增子节点</button>
              <button :disabled="selected.id === 'root'" @click="remove">删除节点</button>
            </div>
            <h3>原文溯源</h3>
            <div class="kv"><span>来源文件</span><b>{{ selected.source_ref?.file || '人工新增' }}</b></div>
            <div class="kv"><span>位置</span><b>{{ selected.source_ref?.position ?? '—' }}{{ selected.source_ref?.page ? `（第 ${selected.source_ref.page} 页）` : '' }}</b></div>
            <p class="snippet">{{ selected.source_ref?.snippet || '该节点由用户编辑产生，无原文片段。' }}</p>
            <h3>参考链接（{{ selected.refs?.length ?? 0 }}）<span class="tag live">只挂相关</span></h3>
            <p class="hint">每条资料都要与该节点的词面、英文术语、分支或节点定向检索对得上才挂，不相关的不会为凑数出现在这里。</p>
            <div v-for="(r, i) in selected.refs ?? []" :key="i" class="node-ref">
              <a class="link" :href="r.url" target="_blank" rel="noopener">
                {{ r.title }} <span class="tag">{{ r.type }}</span>
                <span class="tag live" v-if="r.relevance">相关度 {{ r.relevance }}</span>
              </a>
              <small v-if="r.match">匹配依据：{{ r.match }}</small>
            </div>
            <p v-if="!selected.refs?.length" class="hint">该节点暂无相关参考资料；可在「网页搜索」页换个检索词重新检索并挂到当前导图。</p>
            <h3>节点自带的资料（切图/对话都不丢）</h3>
            <div class="material">
              <p class="hint" v-if="selected.note"><b>说明</b>：{{ selected.note }}</p>
              <p class="snippet" v-if="selected.source_ref?.snippet">原文：{{ selected.source_ref.snippet }}</p>
              <p class="hint">参考链接 {{ selected.refs?.length ?? 0 }} 条 · 关联知识点 {{ selected.knowledge?.length ?? 0 }} 个
                · 层级 {{ selected.level }}</p>
              <div class="btns">
                <button @click="quickChat('请解释节点「' + selected.label + '」并给出原文依据')">带入对话追问这个节点</button>
              </div>
            </div>
            <h3>关联 AI 知识点</h3>
            <p v-if="selected.knowledge?.length" class="hint">{{ selected.knowledge.join('、') }}　{{ selected.note }}</p>
            <p v-else class="hint">尚未关联知识点。</p>
            <div class="btns">
              <select v-model="linkKid" class="sel wide">
                <option v-for="k in kbItems" :key="k.id" :value="k.id">{{ k.id }} {{ k.name }}</option>
              </select>
              <button @click="linkToNode">关联到本节点</button>
            </div>
          </template>
          <p v-else class="hint">点击画布上的节点查看溯源、参考链接与知识点。</p>
        </template>
        <!-- AI 知识点库 -->
        <template v-else-if="tab === 'knowledge'">
          <h3>AI 知识点库（可增删改查）</h3>
          <div class="btns">
            <button class="primary" @click="openKbNew">＋ 新增知识点</button>
            <button :disabled="!kbDetail" @click="openKbEdit">编辑当前</button>
            <button :disabled="!kbDetail" @click="deleteKb">删除当前</button>
            <button @click="showDirBox = !showDirBox">方向管理</button>
          </div>
          <div v-if="showDirBox" class="card">
            <b>方向管理</b>
            <div class="filters">
              <input v-model="dirForm.id" placeholder="方向 id（小写英文）" />
              <input v-model="dirForm.name" placeholder="方向名称" />
              <button @click="addDir">新增方向</button>
            </div>
            <input v-model="dirForm.tech" class="wide" placeholder="涉及技术（可选）" />
            <input v-model="dirForm.scene" class="wide" placeholder="参考场景（可选）" />
            <div v-for="d in dirs" :key="d.id" class="dir-row">
              <span>{{ d.name }}（{{ d.id }}，{{ d.count }} 个知识点）</span>
              <button class="mini" :disabled="d.count > 0" @click="deleteDir(d.id)">删</button>
            </div>
          </div>
          <p class="hint" :class="kbDataMsg.includes('失败') ? 'bad' : 'ok'">{{ kbDataMsg }}</p>
          <div class="filters">
            <select v-model="kbDirection" class="sel wide">
              <option value="">全部方向（{{ dirs.length }}）</option>
              <option v-for="d in dirs" :key="d.id" :value="d.id">{{ d.name }}（{{ d.count }}）</option>
            </select>
            <input v-model="kbQuery" class="wide" placeholder="搜索知识点 / 关键技术" />
          </div>
          <div class="kb-list">
            <button v-for="k in kbItems" :key="k.id" class="kb-item"
                    :class="{ on: kbDetail?.id === k.id }" @click="selectKnowledge(k.id)">
              <b>{{ k.id }} {{ k.name }} <span class="tag live" v-if="k.origin === 'collected'">⭐ 收藏</span></b>
              <small>{{ dirName(k.direction) }} · 难度 {{ k.difficulty }} · {{ k.references.length }} 条链接</small>
            </button>
          </div>
          <template v-if="kbDetail">
            <h3>{{ kbDetail.name }} <span class="tag">{{ kbDetail.id }}</span>
              <span class="tag live" v-if="kbDetail.origin === 'collected'">⭐ 由网页搜索转化</span></h3>
            <p class="desc">{{ kbDetail.summary }}</p>
            <div class="kv"><span>所属方向</span><b>{{ kbDetail.direction_name ?? dirName(kbDetail.direction) }}</b></div>
            <div class="kv"><span>难度</span><b>{{ kbDetail.difficulty }} / 3</b></div>
            <p class="hint">关键技术：{{ kbDetail.key_tech.join('、') }}</p>
            <p class="hint">前置：{{ kbDetail.prerequisites.join('、') || '无' }}　关联：{{ kbDetail.related.join('、') || '无' }}</p>
            <h3>参考链接（{{ kbDetail.references.length }}，可增删改）</h3>
            <div v-for="(r, i) in kbDetail.references" :key="i" class="ref-row">
              <a class="link" :href="r.url" target="_blank" rel="noopener">
                {{ r.title }} <span class="tag">{{ r.type }}</span>
              </a>
              <button class="mini" @click="openRefEdit(r)">改</button>
              <button class="mini" @click="deleteRef(r.url)">删</button>
            </div>
            <div class="btns"><button @click="openRefNew">＋ 新增参考链接</button></div>
            <div class="btns">
              <button @click="generateKnowledge(kbDetail.direction)">按本方向生成导图</button>
            </div>
            <h3>离线知识点问答</h3>
            <div class="filters">
              <input v-model="answerQuery" class="wide" placeholder="如：节点引用溯源怎么做" @keyup.enter="doAnswer" />
              <button @click="doAnswer">检索</button>
            </div>
            <p class="hint">{{ answer?.strategy ?? '字符 bigram + TF-IDF 余弦稀疏检索（无在线模型）' }}</p>
            <div v-for="h in answer?.hits ?? []" :key="h.id" class="card">
              <b>{{ h.id }} {{ h.name }}</b><span class="tag">{{ h.score }}</span>
              <p class="hint">{{ h.evidence }}</p>
              <a v-for="(r, i) in h.references" :key="i" class="link" :href="r.url" target="_blank" rel="noopener">{{ r.title }}</a>
            </div>
          </template>
        </template>
        <!-- 网页搜索 -->
        <template v-else-if="tab === 'web'">
          <h3>网页搜索 <span class="tag live">参考资料从这里来</span> <span class="tag live">国内信源优先</span></h3>
          <p class="hint">参考资料是<b>网页搜索得来的真实网页</b>，且<b>国内信源优先</b>——
            360 搜索（取 data-mdurl 原始地址）、必应中国 cn.bing.com、DeepSeek Web Search 排在最前，Bing 国际版与学术源只作补充；
            命中按站点域名标「国内 / 境外」，国内站点在候选排序与配额里优先占位，节点定向补检索同样先走国内源。
            生成导图时第 ④ 阶段按主题与各分支定向检索并交给模型挂到节点；URL 只来自搜索结果，模型绝不自己写地址。
            <b>本地知识库是另一套独立逻辑</b>：这里搜到的资料由你点「⭐ 转化为知识库」才收藏进知识点页，
            知识库不会反过来给导图节点塞链接。</p>
          <div class="live-bar">
            <input v-model="liveQuery" class="wide" placeholder="检索词（留空用当前导图主题）"
                   @keyup.enter="doLiveSearch" />
            <select v-model="webScope" class="sel" title="检索范围">
              <option value="web">国内优先（推荐）</option>
              <option value="cn">仅国内信源</option>
              <option value="all">网页＋学术源</option>
            </select>
            <button :disabled="liveBusy" @click="doLiveSearch">{{ liveBusy ? '检索中…' : '网页搜索' }}</button>
            <button class="primary" :disabled="!task || refreshBusy" @click="doRefresh">
              {{ refreshBusy ? '挂接中…' : '挂到当前导图' }}
            </button>
          </div>
          <p class="hint" :class="liveMsg.includes('失败') ? 'bad' : 'ok'" v-if="liveMsg">{{ liveMsg }}</p>
          <div class="card">
            <b>本次网页搜索</b>
            <div class="metrics">
              <div><span>搜到资料</span><b>{{ liveHits.length }} 条</b></div>
              <div><span>其中国内信源</span><b>{{ domesticHitCount }} 条</b></div>
              <div><span>网页结果</span><b>{{ webHitCount }} 条</b></div>
              <div><span>候选 → 过门 → 入选</span><b>{{ liveStats.raw }} → {{ liveStats.gated }} → {{ liveStats.returned }}</b></div>
              <div><span>知识库知识点</span><b>{{ kbStats.knowledge_count ?? 0 }} 个</b></div>
            </div>
          </div>

          <h3>搜到的资料（{{ liveHits.length }}）<span class="tag">选择性转化为知识库</span></h3>
          <div class="kb-list" v-if="liveHits.length">
            <div v-for="h in liveHits" :key="h.rank" class="collect-hit">
              <a class="link" :href="h.url" target="_blank" rel="noopener">
                #{{ h.rank }} {{ h.title }} <span class="tag">{{ h.source_label }}</span>
                <span class="tag live" v-if="h.search_engine">🔎 {{ h.search_engine }}</span>
                <span class="tag" v-if="h.site_name">{{ h.site_name }}</span>
                <span class="tag live" v-if="h.branch">定向·{{ h.branch }}</span>
                <span class="tag live" v-if="h.domestic">🇨🇳 国内信源</span>
                <span class="tag" v-else>境外补充</span>
                <span class="tag live" v-if="h.targeted">节点定向补检索</span>
              </a>
              <small>{{ h.url }} · 相关度 {{ h.score }}<span v-if="h.query"> · 检索词 {{ h.query }}</span></small>
              <small v-if="h.snippet">{{ h.snippet.slice(0, 180) }}</small>
              <div class="btns">
                <button v-if="!isCollected(h.url)" class="mini star" @click="openCollect(h)">⭐ 转化为知识库</button>
                <span v-else class="tag live">⭐ 已转化</span>
                <button v-if="isCollected(h.url)" class="mini" @click="uncollect(h)">取消收藏</button>
              </div>
            </div>
          </div>
          <p v-else class="hint">生成导图后这里自动列出本次网页搜索收到的资料，也可自己换个检索词再搜。</p>

          <div class="diag" v-if="liveDiag.length">
            <b>逐源诊断</b>（{{ liveStats.raw }} 候选 → {{ liveStats.gated }} 过门 → {{ liveStats.returned }} 入选）
            <span v-for="(d, i) in liveDiag" :key="i" class="src-tag" :class="d.status"
                  :title="`${d.query ?? ''}${d.branch ? ' · 定向 ' + d.branch : ''}${d.error ? ' · ' + d.error : ''}`">
              {{ d.label }} {{ d.status }} {{ d.count }} · {{ d.elapsed }}s
            </span>
          </div>

          <div class="card">
            <b>知识库：独立的一套逻辑</b>
            <p class="hint">知识库里是<b>你自己搜到并选择性收藏</b>的资料（可增删改查、可作检索问答），
              不参与导图节点的参考链接挂载；收藏来源会打「⭐ 由网页搜索转化」。</p>
            <div class="btns"><button @click="tab = 'knowledge'">打开知识库管理</button></div>
          </div>
        </template>
        <!-- 参考链接 -->
        <template v-else-if="tab === 'refs'">
          <h3>参考链接 <span class="tag live">网页搜索实时挂载</span> <span class="tag live">国内信源优先</span></h3>
          <p class="hint">生成导图时第 ④ 阶段按主题与各分支定向做网页搜索，按分支分批交给模型挂接；
            每条挂接都要过<b>相关性护栏</b>（节点词面 / 跨语言英文术语 / 分支定向 / 节点定向），
            零证据或低于门槛的一律剔除；仍缺资料的节点用自己的英文检索词补检索（同样先走国内源）。
            <b>本地知识库不会给导图提供链接</b>，看中的网页资料在「网页搜索」页单独转化为知识库。</p>
          <div class="card" v-if="liveExternal || refreshInfo">
            <b>资料覆盖</b>
            <div class="metrics">
              <div><span>收到真实资料</span><b>{{ (refreshInfo ?? liveExternal)?.returned ?? liveHits.length }} 条</b></div>
              <div><span>有资料的节点</span><b>{{ (refreshInfo ?? liveExternal)?.covered_nodes ?? 0 }} / {{ (refreshInfo ?? liveExternal)?.node_count ?? 0 }}</b></div>
              <div><span>节点覆盖率</span><b>{{ Math.round(((refreshInfo ?? liveExternal)?.coverage ?? 0) * 100) }}%</b></div>
              <div><span>每节点平均</span><b>{{ (refreshInfo ?? liveExternal)?.refs_per_node ?? 0 }} 条</b></div>
              <div><span>平均相关度</span><b>{{ (refreshInfo ?? liveExternal)?.avg_relevance ?? 0 }}（门槛 {{ (refreshInfo ?? liveExternal)?.relevance_gate ?? 1 }}）</b></div>
              <div><span>因不相关剔除</span><b>{{ rejectedCount }} 处</b></div>
              <div><span>节点定向补检索</span><b>{{ (refreshInfo ?? liveExternal)?.targeted_attached ?? 0 }} 处 / {{ (refreshInfo ?? liveExternal)?.targeted_queries?.length ?? 0 }} 节点</b></div>
              <div><span>检索方向 / 挂接批次</span><b>{{ (refreshInfo ?? liveExternal)?.queries?.length ?? 0 }} / {{ (refreshInfo ?? liveExternal)?.batches ?? 0 }}</b></div>
              <div><span>国内资料 / 挂接占比</span><b>{{ (refreshInfo ?? liveExternal)?.domestic_hits ?? 0 }} 条 / {{ Math.round(((refreshInfo ?? liveExternal)?.domestic_ratio ?? 0) * 100) }}%</b></div>
            </div>
          </div>

          <div class="card" v-if="liveExternal || refreshInfo">
            <b>本次挂接诊断</b>
            <p class="hint">
              模式 {{ (refreshInfo ?? liveExternal)?.mode }} · 收到 {{ (refreshInfo ?? liveExternal)?.returned ?? liveHits.length }} 条
              · 挂载 {{ (refreshInfo ?? liveExternal)?.attached }} 处
              （模型 {{ (refreshInfo ?? liveExternal)?.model_attached ?? 0 }} / 候选补挂 {{ (refreshInfo ?? liveExternal)?.auto_attached ?? 0 }}
              / 覆盖补足 {{ (refreshInfo ?? liveExternal)?.coverage_attached ?? 0 }}
              / 节点定向补检索 {{ (refreshInfo ?? liveExternal)?.targeted_attached ?? 0 }}）
              · 相关性护栏剔除 {{ rejectedCount }} 处（无证据 {{ activeExternal?.rejected?.['无相关证据'] ?? 0 }} / 低于门槛 {{ activeExternal?.rejected?.['相关度不足'] ?? 0 }}）
              <span v-if="(refreshInfo ?? liveExternal)?.model"> · {{ (refreshInfo ?? liveExternal)?.model }}</span>
            </p>
            <p class="hint" v-if="(refreshInfo ?? liveExternal)?.queries?.length">
              检索方向：{{ (refreshInfo ?? liveExternal)?.queries?.join(' ｜ ') }}
            </p>
            <p class="hint" v-if="(refreshInfo ?? liveExternal)?.reason">
              降级原因：{{ (refreshInfo ?? liveExternal)?.reason }}
            </p>
          </div>

          <h3>当前导图引用（{{ taskRefs.length }}）<span class="tag live">收到的网页已挂上</span></h3>
          <p class="hint">带「网页搜索」标签的是本次联网检索得到的真实网页，点标题可直达原文；
            每条都标出<b>相关度与匹配依据</b>，看得出凭什么挂到这个节点。</p>
          <a v-for="(r, i) in taskRefs" :key="i" class="link block" :href="r.url" target="_blank" rel="noopener">
            {{ r.title }} <span class="tag">{{ r.type }}</span>
            <span class="tag" :class="r.origin === 'web_search' ? 'live' : ''">{{ r.origin === 'web_search' ? '网页搜索' : (r.origin === 'collected' ? '知识库收藏' : '资料') }}</span>
            <span class="tag live" v-if="r.domestic">🇨🇳 国内信源</span>
            <span class="tag live" v-if="r.relevance">相关度 {{ r.relevance }}</span>
            <small v-if="r.search_engine">🔎 {{ r.search_engine }}<span v-if="r.site_name"> · {{ r.site_name }}</span></small>
            <small v-if="r.match">匹配依据：{{ r.match }}</small>
            <small v-if="r.origin === 'web_search'">
              {{ r.source_label }}　·　{{ r.model }} {{ r.generated_at }}
              <span v-if="r.reason">　·　理由：{{ r.reason }}</span>
              <span v-if="r.nodes?.length">　·　关联节点：{{ r.nodes.slice(0, 3).join('、') }}</span>
            </small>
          </a>

          <details class="old-box">
            <summary>知识库全库参考链接（{{ refLinks.length }}，独立逻辑，可增删改）</summary>
            <div class="kb-list">
              <a v-for="(r, i) in refLinks" :key="i" class="link block" :href="r.url" target="_blank" rel="noopener">
                {{ r.title }} <span class="tag">{{ r.type }}</span>
                <span class="tag live" v-if="r.origin === 'collected'">⭐ 由网页搜索转化</span>
                <small>{{ (r.directions ?? []).map(dirName).join('、') }}</small>
              </a>
            </div>
          </details>
        </template>
        <!-- 收敛后的统计指标 -->
        <template v-else-if="tab === 'stats'">
        <h3>任务信息</h3>
        <div class="kv"><span>资料</span><b>{{ task?.source ?? '—' }}</b></div>
        <div class="kv"><span>任务 ID</span><b>{{ task?.id ?? '—' }}</b></div>
        <div class="kv"><span>图型</span><b>{{ metrics?.shape ?? '—' }}</b></div>
        <h3>AI 生成</h3>
        <div class="metrics">
          <div><span>生成方式</span><b>{{ generation ? (generation.mode === 'model' ? '四段式模型' : '本地兜底') : '—' }}</b></div>
          <div><span>模型</span><b>{{ generation?.model || '—' }}</b></div>
          <div><span>参考链接</span><b>{{ generation?.reference_mode === 'ai_live' ? '网页搜索 ' + (generation?.external?.returned ?? 0) + ' 条（国内 ' + (generation?.external?.domestic_hits ?? 0) + '）/ 覆盖 ' + Math.round((generation?.external?.coverage ?? 0) * 100) + '%' : (generation ? '本轮无网页资料' : '—') }}</b></div>
          <div><span>引文核验</span><b>{{ generation ? generation.quoted_nodes + ' 处 / ' + generation.quote_coverage : '—' }}</b></div>
          <div><span>耗时</span><b>{{ generation ? generation.elapsed + 's' : '—' }}</b></div>
        </div>
        <div v-if="generation || genStreaming" class="gen-mini">
          <span class="tag live" v-if="liveHits.length">收到 {{ liveHits.length }} 条（国内信源 {{ domesticHitCount }} 条，优先）· 已挂 {{ liveExternal?.attached ?? 0 }} 处 · 覆盖 {{ liveExternal?.covered_nodes ?? 0 }}/{{ liveExternal?.node_count ?? 0 }} 节点</span>
          <span class="tag live" v-if="genStreaming">● 四段式生成中，对话页实时显示各阶段（{{ genConversation.length }} 节点）</span>
          <button class="mini" @click="showGenerationChat">{{ genStreaming ? '查看流式生成对话' : '查看生成对话' }}（{{ genConversation.length }} 节点）</button>
        </div>
        <details v-if="generation" class="stage-details">
          <summary>四段式阶段记录（{{ generation.stages?.length ?? 0 }}）</summary>
          <ul class="log">
            <li v-for="(s, i) in generation.stages" :key="i">{{ s.stage }} · {{ s.detail }}</li>
          </ul>
        </details>
        <h3>布局质量</h3>
        <div v-if="metrics" class="metrics">
          <div><span>节点 / 边</span><b>{{ metrics.node_count }} / {{ metrics.edge_count }}</b></div>
          <div><span>重叠对数</span><b>{{ metrics.overlap_pairs }}</b></div>
          <div><span>交叉边</span><b>{{ metrics.crossing_edges }}</b></div>
          <div><span>画布利用率</span><b>{{ metrics.canvas_utilization }}</b></div>
        </div>
        <h3>可核验覆盖</h3>
        <div v-if="metrics" class="metrics">
          <div><span>引用覆盖率</span><b>{{ metrics.reference_coverage ?? 0 }}</b></div>
          <div><span>知识点覆盖率</span><b>{{ metrics.knowledge_coverage ?? 0 }}</b></div>
          <div><span>参考链接</span><b>{{ taskRefs.length }} 条</b></div>
          <div><span>知识点命中</span><b>{{ task?.knowledge_hits?.length ?? 0 }} 处</b></div>
        </div>
        <h3>知识库</h3>
        <p class="hint">{{ kbStats.knowledge_count ?? 0 }} 个知识点 · {{ kbStats.direction_count ?? 0 }} 个方向 ·
          {{ kbStats.reference_link_count ?? 0 }} 条参考链接</p>
        <h3>节点合并日志</h3>
        <p class="hint">{{ task?.merge_log?.length ? `合并 ${task.merge_log.length} 个近似节点` : '无近似节点合并' }}</p>
        <ul v-if="task?.merge_log?.length" class="log">
          <li v-for="(m, i) in task.merge_log" :key="i">{{ m.label }} → {{ m.kept }}（{{ m.score }}）</li>
        </ul>
        </template>
      </aside>

    </main>

    <div v-if="showOutline" class="drawer" @click.self="showOutline = false">
      <div class="drawer-box">
        <div class="drawer-head"><b>大纲</b><span class="hint">{{ outlineRows.length }} 个节点</span><button class="mini" @click="showOutline = false">关闭</button></div>
        <div class="outline-list">
          <button v-for="r in outlineRows" :key="r.id" class="outline-row" :class="{ on: selectedId === r.id }"
                  :style="{ paddingLeft: 10 + r.depth * 18 + 'px' }" @click="onSelect(r.id); showOutline = false">
            <span class="outline-dot" :class="'d' + Math.min(r.depth, 3)"></span>{{ r.label }}
          </button>
          <p v-if="!outlineRows.length" class="hint">还没有导图，先在上方写一句主题生成。</p>
        </div>
      </div>
    </div>

    <div v-if="showText" class="modal" @click.self="showText = false">
      <div class="modal-box">
        <h3>粘贴材料</h3>
        <textarea v-model="pasted" rows="14"
                  placeholder="# 中心主题&#10;## 一级分支&#10;- 要点一&#10;- 要点二&#10;正文行会作为最近的要点说明"></textarea>
        <p class="hint">用 # / ## / ### 或缩进列表表示层级；文字会先落盘为临时资料。
          已配置模型时走三段式 AI 分析（节点引文逐字核验），未配置时走本地规则解析并明确标注。</p>
        <div class="btns">
          <button class="primary" :disabled="busy" @click="onPasteSubmit">
            {{ model?.configured ? 'AI 分析并生成导图' : '解析并生成导图' }}
          </button>
          <button @click="showText = false">取消</button>
        </div>
      </div>
    </div>

    <div v-if="showModel" class="modal" @click.self="showModel = false">
      <div class="modal-box model-box">
        <h3>模型服务（OpenAI Chat Completions 兼容配置）</h3>
        <p class="hint">需要 Chat Completions 兼容的<b>文本</b>模型：Base URL、API Key、模型名三项齐全后 AI 生成才可用。
          图片/视频专用端点不能用于导图生成。密钥只回显打码值，保存在本地 data/model_settings.json。</p>
        <label class="field">Base URL
          <input v-model="mBase" placeholder="https://api.deepseek.com 或 https://dashscope.aliyuncs.com/compatible-mode/v1" />
        </label>
        <label class="field">API Key
          <input v-model="mKey" type="password" :placeholder="model?.api_key_masked ? '已保存：' + model.api_key_masked + '（留空沿用）' : 'sk-...'" />
        </label>
        <label class="field">模型名
          <input v-model="mModel" placeholder="deepseek-chat / qwen-plus / gpt-4o-mini" />
        </label>
        <label class="field">深度思考模型（可选）
          <input v-model="mDeep" placeholder="deepseek-reasoner，留空则用上面的模型" />
        </label>
        <p class="hint">也可用环境变量：MINDMAP_LLM_MODE=model、MINDMAP_LLM_BASE_URL、
          MINDMAP_LLM_API_KEY、MINDMAP_LLM_MODEL；页面设置优先，改完立即生效、无需重启。</p>
        <p class="hint" :class="modelMsg.includes('成功') || modelMsg.includes('已保存') ? 'ok' : ''">{{ modelMsg }}</p>
        <div class="btns">
          <button class="primary" :disabled="busy" @click="saveModel">保存设置</button>
          <button :disabled="busy" @click="testConn">测试连接</button>
          <button :disabled="busy" @click="clearModel">清除设置</button>
          <button @click="showModel = false">关闭</button>
        </div>
      </div>
    </div>

    <div v-if="showKbEdit" class="modal" @click.self="showKbEdit = false">
      <div class="modal-box model-box">
        <h3>{{ kbEditMode === 'add' ? '新增知识点' : '编辑知识点 ' + (kbDetail?.id ?? '') }}</h3>
        <p class="hint">改动原地写回 <b>backend/data/ai_knowledge.json</b> 并立即重建检索索引；知识点、参考链接、方向都可在界面里增删改查。</p>
        <label class="field">名称<input v-model="kbForm.name" placeholder="如：MCP 工具协议" /></label>
        <label class="field">摘要<textarea v-model="kbForm.summary" rows="3" placeholder="一句话讲清这个知识点"></textarea></label>
        <div class="filters">
          <label class="field">方向
            <select v-model="kbForm.direction" class="sel wide">
              <option v-for="d in dirs" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
          </label>
          <label class="field">难度
            <select v-model.number="kbForm.difficulty" class="sel wide">
              <option :value="1">1（入门）</option><option :value="2">2（进阶）</option><option :value="3">3（深入）</option>
            </select>
          </label>
        </div>
        <label class="field">关键技术（顿号/逗号分隔）<input v-model="kbForm.key_tech" /></label>
        <label class="field">前置知识点 ID<input v-model="kbForm.prerequisites" placeholder="K01、K02" /></label>
        <label class="field">关联知识点 ID<input v-model="kbForm.related" /></label>
        <p class="hint" :class="kbMsg.includes('失败') ? 'bad' : 'ok'">{{ kbMsg }}</p>
        <div class="btns">
          <button class="primary" @click="saveKb">保存</button>
          <button @click="showKbEdit = false">取消</button>
        </div>
      </div>
    </div>

    <div v-if="showRefEdit" class="modal" @click.self="showRefEdit = false">
      <div class="modal-box model-box">
        <h3>{{ refEditMode === 'add' ? '新增参考链接' : '编辑参考链接' }}</h3>
        <p class="hint">链接挂在知识点 {{ kbDetail?.id }} {{ kbDetail?.name }} 下，保存后立即出现在知识点详情与参考链接总表里。</p>
        <label class="field">标题<input v-model="refForm.title" /></label>
        <label class="field">URL<input v-model="refForm.url" placeholder="https://..." /></label>
        <label class="field">类型
          <select v-model="refForm.type" class="sel wide">
            <option value="doc">doc（官方文档）</option><option value="paper">paper（论文）</option>
            <option value="repo">repo（仓库）</option>
          </select>
        </label>
        <div class="btns">
          <button class="primary" @click="saveRef">保存</button>
          <button @click="showRefEdit = false">取消</button>
        </div>
      </div>
    </div>

    <div v-if="showCollect" class="modal" @click.self="showCollect = false">
      <div class="modal-box model-box">
        <h3>转化为知识库</h3>
        <p class="hint">知识库是独立的一套逻辑：这条<b>网页搜索得到的真实网页</b>由你选择性收藏，转成可编辑、可删除的知识点/参考链接入库，之后不会自动挂到导图节点上。</p>
        <div v-if="collectTarget" class="card">
          <a class="link" :href="collectTarget.url" target="_blank" rel="noopener">{{ collectTarget.title }}</a>
          <small>{{ collectTarget.url }}</small>
          <small>{{ collectTarget.source_label }} · 相关度 {{ collectTarget.score }}</small>
          <small v-if="collectTarget.snippet">{{ collectTarget.snippet.slice(0, 160) }}</small>
        </div>
        <div class="btns">
          <button :class="{ primary: collectMode === 'new' }" @click="collectMode = 'new'">新建知识点</button>
          <button :class="{ primary: collectMode === 'existing' }" @click="collectMode = 'existing'">追加到已有知识点</button>
        </div>
        <template v-if="collectMode === 'new'">
          <label class="field">知识点名称<input v-model="collectName" /></label>
          <label class="field">归属方向
            <select v-model="collectDirection" class="sel wide">
              <option v-for="d in dirs" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
          </label>
          <p class="hint">摘要取检索结果的片段，可在「知识点」页随时改。</p>
        </template>
        <label v-else class="field">追加到
          <select v-model="collectKid" class="sel wide">
            <option v-for="k in kbItems" :key="k.id" :value="k.id">{{ k.id }} {{ k.name }}</option>
          </select>
        </label>
        <p class="hint" :class="collectMsg.includes('失败') ? 'bad' : 'ok'">{{ collectMsg }}</p>
        <div class="btns">
          <button class="primary" @click="doCollect">确认收藏</button>
          <button @click="showCollect = false">取消</button>
        </div>
      </div>
    </div>

    <div v-if="showAbout" class="modal" @click.self="showAbout = false">
      <div class="modal-box model-box">
        <h3>分享与项目信息</h3>
        <p class="hint"><b>基于大模型的多源资料结构化导图生成与可视化编辑系统</b>（MindWeaver）。</p>
        <div class="card">
          <a class="link" href="https://github.com/jhinih/MindWeaver" target="_blank" rel="noopener">GitHub 仓库：jhinih/MindWeaver</a>
          <small>四段式生成链 · 国内优先网页搜索 · 相关度护栏 · 可视化编辑与导出</small>
        </div>
        <div class="btns">
          <button @click="copyProjectLink">复制项目链接</button>
          <button @click="showAbout = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- 右栏收起后，右边缘常驻一个展开把手 -->
    <button v-if="!inspectorOpen" class="insp-restore" title="展开右侧属性面板（节点 / 资料 / 网页搜索 / 知识库）"
            @click="toggleInspector"><span class="insp-arrow">‹</span><span>属性面板</span></button>
    <footer class="statusbar">
      <span class="sb-grow"></span>
      <span class="sb-status" :title="status">{{ status }}</span>
      <button class="sb" @click="showOutline = !showOutline">☰ 大纲</button>
      <button class="sb" @click="showMiniMap = !showMiniMap">▦ 全图导航</button>
      <div class="dropdown">
        <button class="sb" @click="menu('zoom')">{{ zoomLabel }} <span class="caret">⌄</span></button>
        <div v-if="showZoomMenu" class="menu up" @click="closeMenus">
          <button :disabled="viewClosed" @click="zoomStep(1.3)">放大</button>
          <button :disabled="viewClosed" @click="zoomStep(1 / 1.3)">缩小</button>
          <button :disabled="viewClosed" @click="zoomReset">1:1 原始大小</button>
          <button :disabled="viewClosed" @click="zoomFit">适应全图</button>
        </div>
      </div>
      <span class="badge" :class="model?.configured ? 'on' : 'off'">{{ model?.configured ? '模型已配置' : '未配置模型' }}</span>
      <span v-if="sourceHint" class="sb-hint">· {{ sourceHint }}</span>
    </footer>
  </div>
</template>

<style>
:root {
  --ink: #2b2f36; --muted: #8a9099; --line: #e8eaed; --bg: #f5f6f8;
  --panel: #fff; --accent: #ff6b4a; --accent-soft: #fff1ed; --teal: #14b8a6;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  color: var(--ink); background: var(--bg); font-size: 13px; }
body.mw-no-select, body.mw-no-select * { user-select: none !important; -webkit-user-select: none !important; }
body.mw-no-select input, body.mw-no-select textarea { user-select: text !important; -webkit-user-select: text !important; }
body.mw-no-select { cursor: grabbing; }
.app { height: 100vh; display: flex; flex-direction: column; }
button { padding: 6px 10px; border: 1px solid var(--line); background: #fff; border-radius: 6px;
  cursor: pointer; font-size: 12px; color: var(--ink); font-family: inherit; }
button:hover:not(:disabled) { border-color: #cdd2d9; background: #f7f8fa; }
button:disabled { opacity: .4; cursor: not-allowed; }
button.primary { background: var(--accent); color: #fff; border-color: var(--accent); font-weight: 600; }
button.primary:hover:not(:disabled) { background: #f05736; color: #fff; border-color: #f05736; }
input, textarea, select { font-family: inherit; color: var(--ink); }
.sel { padding: 6px 8px; border: 1px solid var(--line); border-radius: 6px; background: #fff; font-size: 12px; }
.wide { width: 100%; }
.num { padding: 6px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
.hint { font-size: 11px; color: #9aa1aa; line-height: 1.65; }
.hint.ok { color: #0f766e; } .hint.bad { color: #dc2626; }
.hint b { color: #475569; }
.tag { background: #eef1f5; color: #64748b; font-size: 10px; border-radius: 4px; padding: 1px 5px; margin-left: 4px; white-space: nowrap; }
.generate-bar > .tag { flex: none; }
.tag.live { background: #e6f7f4; color: #0f766e; font-weight: 600; }
.badge { font-size: 10px; padding: 3px 8px; border-radius: 20px; border: 1px solid var(--line); color: var(--muted); white-space: nowrap; }
.badge.on { background: #e6f7f4; border-color: #b7e9df; color: #0f766e; font-weight: 600; }
.badge.off { background: #fff7ed; border-color: #fed7aa; color: #c2410c; }

/* 顶部：XMind 式紧凑工具栏 */
.topbar { height: 48px; flex: none; display: flex; align-items: center; gap: 8px; padding: 0 12px;
  background: #fff; border-bottom: 1px solid var(--line); position: relative; z-index: 10; }
.icon-btn { border: 0; background: transparent; font-size: 15px; color: #6b7280; padding: 6px 8px; border-radius: 6px; }
.icon-btn:hover, .icon-btn.on { background: #f2f3f5; color: var(--ink); border: 0; }
.doc-title { font-size: 13px; font-weight: 600; white-space: nowrap; }
.star { color: #c3c9d1; margin-left: 3px; cursor: default; }
.brand-full { font-size: 10px; color: #b2b8c0; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; max-width: 300px; }
.tb-sep { width: 1px; height: 20px; background: var(--line); margin: 0 4px; flex: none; }
.tb-sep.slim { height: 16px; margin: 0 2px; }
.tb-grow { flex: 1; }
.tb-group { display: flex; align-items: center; gap: 2px; }
.tb-group.right { gap: 4px; }
.tb { border: 0; background: transparent; color: #656c76; font-size: 12px; padding: 6px 8px;
  border-radius: 6px; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.tb:hover:not(:disabled) { background: #f2f3f5; color: var(--ink); border: 0; }
.tb.on { background: #f0eeff; color: #6a5cf0; }
.caret { color: #aab1ba; font-size: 10px; }
.share { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600;
  padding: 6px 14px; border-radius: 6px; font-size: 12px; }
.share:hover { background: #f05736; color: #fff; border-color: #f05736; }
.hidden-file { display: none; }
.dropdown { position: relative; }
.menu { position: absolute; top: calc(100% + 6px); left: 0; min-width: 210px; z-index: 40;
  background: #fff; border: 1px solid var(--line); border-radius: 10px;
  box-shadow: 0 12px 34px rgba(24, 30, 40, .14); padding: 6px; }
.menu.right { right: 0; left: auto; }
.menu.up { top: auto; bottom: calc(100% + 6px); left: auto; right: 0; min-width: 160px; }
.menu button { display: block; width: 100%; text-align: left; border: 0; background: transparent;
  padding: 8px 10px; border-radius: 6px; font-size: 12px; color: var(--ink); }
.menu button:hover:not(:disabled) { background: #f5f6f8; border: 0; }
.menu-title { font-size: 10px; color: #aab1ba; padding: 6px 10px 4px; letter-spacing: .3px; }
.menu + .menu-title, .menu-title:not(:first-child) { border-top: 1px solid var(--line); margin-top: 4px; padding-top: 8px; }
.menu.params { min-width: 240px; }
.menu-field { display: block; font-size: 11px; color: #656c76; margin: 8px 10px; }
.menu-field .sel, .menu-field .num { margin-top: 4px; }
.menu .hint { padding: 4px 10px 8px; }

/* 三栏 */
.body { flex: 1; display: flex; min-height: 0; }
.assistant { width: 320px; flex: none; display: flex; flex-direction: column; min-height: 0;
  background: #fff; border-right: 1px solid var(--line); }
.assistant-head { height: 46px; flex: none; display: flex; align-items: center; gap: 8px;
  padding: 0 14px; border-bottom: 1px solid var(--line); }
.a-logo { width: 22px; height: 22px; border-radius: 6px; background: linear-gradient(135deg,#8b7cf6,#6a5cf0);
  color: #fff; display: grid; place-items: center; font-size: 12px; }
.assistant-head b { font-size: 13px; }
.a-sub { font-size: 10px; color: #b2b8c0; flex: 1; }
.assistant-scroll { flex: 1; overflow: auto; padding: 12px; min-height: 0; }
.assistant-input { flex: none; border-top: 1px solid var(--line); padding: 8px 12px 10px; background: #fff; }
.guide-card { background: #f7f6ff; border: 1px solid #ece9ff; border-radius: 10px; padding: 12px; margin-bottom: 12px; }
.guide-card b { font-size: 12px; }
.guide-card p { font-size: 11px; color: #7c8190; line-height: 1.7; margin: 8px 0 0; }
.guide-foot { display: flex; align-items: center; justify-content: space-between; margin-top: 10px; }
.dots { display: inline-flex; gap: 4px; }
.dots i { width: 5px; height: 5px; border-radius: 50%; background: #d6d2f5; display: block; }
.dots i:first-child { background: #8b7cf6; }
.fold { border: 1px solid var(--line); border-radius: 8px; padding: 6px 9px; margin: 8px 0; background: #fff; }
.fold summary { cursor: pointer; font-size: 11px; color: #656c76; font-weight: 600; }
.fold[open] summary { margin-bottom: 8px; }
.fold.quick { border: 0; padding: 0; margin: 0 0 4px; }
.fold.quick summary { color: #aab1ba; font-weight: 400; }
.mini { padding: 3px 8px; font-size: 11px; }
.chk { font-size: 11px; color: #656c76; display: flex; align-items: center; gap: 3px; white-space: nowrap; }

/* 中央：生成条 + 画布 */
.center { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; background: #fff; }
.generate-bar { display: flex; align-items: center; gap: 8px; padding: 9px 14px;
  background: #fff; border-bottom: 1px solid var(--line); flex: none; }
.gb-label { font-size: 11px; font-weight: 600; color: #8b7cf6; white-space: nowrap; }
.prompt-in { flex: 1; min-width: 160px; max-width: 560px; padding: 8px 12px; border: 1px solid var(--line);
  border-radius: 8px; background: #fafbfc; font-size: 12px; }
.prompt-in:focus { outline: none; border-color: #c8bffa; background: #fff; }
.gb-status { font-size: 10px; color: #aab1ba; margin-left: auto; max-width: 300px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.local-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 14px;
  background: #fafbfc; border-bottom: 1px solid var(--line); flex: none; }
.sb-step { font-size: 11px; font-weight: 700; color: #8b7cf6; white-space: nowrap; }
.path { width: 170px; padding: 7px 9px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
.title-in { width: 150px; padding: 7px 9px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
.src { background: #fff; }
.sb-hint { font-size: 10px; color: #aab1ba; }
.empty-canvas { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 8px; padding: 30px; text-align: center; color: #656c76; background: #fff; }
.empty-canvas b { font-size: 16px; color: var(--ink); }
.empty-canvas p { margin: 0; max-width: 540px; font-size: 12px; line-height: 1.8; }
.canvas { width: 100%; height: 100%; display: block; touch-action: none; cursor: grab; }
.canvas.panning { cursor: grabbing; }
.node { cursor: grab; } .node:active { cursor: grabbing; }

/* 右侧属性面板 */
.inspector { width: 330px; flex: none; background: #fff; border-left: 1px solid var(--line);
  overflow: auto; padding: 0 14px 16px; min-height: 0; }
.inspector-tabs { display: flex; align-items: center; gap: 2px; padding: 10px 0 8px;
  position: sticky; top: 0; background: #fff; z-index: 3; border-bottom: 1px solid var(--line); margin-bottom: 10px; }
.inspector-tabs > button, .tab-more { flex: 1 0 auto; min-width: 0; padding: 6px 4px; font-size: 11px;
  border: 0; background: transparent; color: #7b828c; border-radius: 6px; white-space: nowrap; }
.inspector-tabs > button:hover, .tab-more:hover { background: #f2f3f5; color: var(--ink); border: 0; }
.inspector-tabs > button.on { background: #f0eeff; color: #6a5cf0; font-weight: 600; }
.inspector-tabs .dropdown { flex: none; }
.inspector-tabs > button.insp-collapse { flex: none; width: 24px; min-width: 24px; padding: 5px 0; font-size: 14px;
  line-height: 1; color: #8a9099; border-left: 1px solid var(--line); border-radius: 0 6px 6px 0; background: transparent; }
.inspector-tabs > button.insp-collapse:hover { background: #f2f3f5; color: #1f2329; border-left-color: var(--line); }
/* 右栏收起后的边缘展开把手 */
.insp-restore { position: fixed; right: 0; top: 46%; transform: translateY(-50%); z-index: 30;
  display: flex; flex-direction: column; align-items: center; gap: 5px; width: 26px; padding: 10px 0;
  background: #fff; border: 1px solid var(--line); border-right: 0; border-radius: 8px 0 0 8px;
  box-shadow: -2px 2px 10px rgba(15,23,42,.08); color: #5b4bd6; font-size: 11px; letter-spacing: 1px;
  writing-mode: vertical-rl; }
.insp-restore:hover { background: #f0eeff; border-color: #dcd9fb; border-right: 0; color: #4c3fd0; }
.insp-arrow { writing-mode: horizontal-tb; font-size: 13px; line-height: 1; }
.tab-more { padding: 6px 6px; }
h3 { font-size: 12px; margin: 14px 0 8px; padding-bottom: 6px; border-bottom: 1px solid var(--line); font-weight: 600; }
h3:first-child { margin-top: 0; }
.kv { display: flex; justify-content: space-between; gap: 8px; font-size: 11px; margin: 7px 0; }
.kv span { color: #9aa1aa; }
.kv b { font-weight: 600; text-align: right; word-break: break-all; }
.metrics div { display: flex; justify-content: space-between; font-size: 11px; padding: 5px 0; border-bottom: 1px dashed var(--line); }
.metrics span { color: #9aa1aa; }
.snippet { font-size: 11px; background: #f7f8fa; padding: 9px; border-radius: 6px; line-height: 1.65; color: #565d67; }
.desc { font-size: 11px; line-height: 1.75; background: #f7f6ff; padding: 9px; border-radius: 6px; color: #4b456e; }
.log { font-size: 10px; color: #7b828c; padding-left: 16px; line-height: 1.8; }
.field { display: block; font-size: 11px; color: #7b828c; margin: 10px 0; }
.field input, textarea { width: 100%; padding: 7px; margin-top: 4px; border: 1px solid var(--line);
  border-radius: 6px; font-size: 12px; }
.btns { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
.filters { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; }
.filters input { padding: 7px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
.kb-list { max-height: 210px; overflow: auto; border: 1px solid var(--line); border-radius: 6px; }
.kb-item { display: block; width: 100%; text-align: left; border: none; border-bottom: 1px dashed var(--line);
  border-radius: 0; padding: 7px 9px; }
.kb-item b { display: block; font-size: 11px; font-weight: 600; }
.kb-item small, .card small, .block small { display: block; color: #aab1ba; font-size: 10px; margin-top: 2px; }
.kb-item.on { background: #f0eeff; border-left: 3px solid #8b7cf6; }
.link { display: inline-block; color: #4a6cf7; font-size: 11px; text-decoration: none; margin: 3px 0; word-break: break-all; }
.link:hover { text-decoration: underline; }
.link.block { display: block; padding: 6px 8px; border-bottom: 1px dashed var(--line); }
.card { border: 1px solid var(--line); border-radius: 8px; padding: 9px; margin: 8px 0; font-size: 11px; }
.card b { font-size: 11px; }
.card ul { margin: 6px 0 0; padding-left: 16px; color: #656c76; line-height: 1.7; }
.opt { display: block; font-size: 11px; margin: 5px 0; line-height: 1.6; color: #565d67; }
.rep { width: 100%; border-collapse: collapse; font-size: 10px; }
.rep th, .rep td { border-bottom: 1px solid var(--line); padding: 6px 4px; text-align: left; vertical-align: top; }
.rep small { display: block; color: #aab1ba; line-height: 1.5; margin-top: 2px; }
.ref-row { display: flex; align-items: center; gap: 5px; border-bottom: 1px dashed var(--line); }
.ref-row .link { flex: 1; margin: 5px 0; }
.dir-row { display: flex; justify-content: space-between; align-items: center; font-size: 11px; padding: 4px 0; border-bottom: 1px dashed var(--line); }
.material { background: #fafbfc; border: 1px solid var(--line); border-radius: 6px; padding: 8px; }
.explain { background: #fff8ed; border: 1px solid #fce7c3; border-radius: 6px; padding: 8px; margin: 8px 0; }
.chat-context { background: #f7f6ff; border: 1px solid #ece9ff; border-radius: 6px; padding: 8px; margin: 8px 0; font-size: 11px; }
.live-details { margin: 6px 0; } .live-details summary { cursor: pointer; color: #6a5cf0; font-size: 11px; }
.live-details .snippet { white-space: pre-wrap; word-break: break-word; margin: 6px 0 0; }
.chat-log { display: flex; flex-direction: column; gap: 8px; padding: 8px 0; }
.bubble { border-radius: 9px; padding: 8px 10px; font-size: 11px; line-height: 1.7; }
.bubble.user { background: #f0eeff; align-self: flex-end; max-width: 92%; }
.bubble.assistant { background: #f5f6f8; align-self: flex-start; max-width: 96%; }
.bubble b { display: block; font-size: 10px; color: #9aa1aa; margin-bottom: 4px; }
.bubble-text { white-space: pre-wrap; word-break: break-word; }
.chat-input textarea { width: 100%; padding: 9px; border: 1px solid var(--line); border-radius: 8px;
  font-size: 12px; resize: vertical; background: #fafbfc; }
.live-bar { display: flex; gap: 6px; align-items: center; margin: 8px 0; }
.live-bar input { min-width: 0; flex: 1; padding: 7px 9px; border: 1px solid var(--line); border-radius: 6px; font-size: 11px; }
.live-bar button { white-space: nowrap; }
.diag { background: #fafbfc; border: 1px solid var(--line); border-radius: 6px; padding: 8px; font-size: 10px; margin: 8px 0; line-height: 2; }
.src-tag { display: inline-block; border-radius: 4px; padding: 1px 6px; margin: 0 3px; background: #eef1f5; color: #656c76; }
.src-tag.ok { background: #e6f7f4; color: #0f766e; }
.src-tag.empty { background: #fef3c7; color: #92400e; }
.src-tag.error, .src-tag.skipped { background: #fee2e2; color: #b91c1c; }
.collect-hit { border-bottom: 1px dashed var(--line); padding: 7px 9px; }
.collect-hit .link { display: inline; }
.collect-hit small { display: block; color: #aab1ba; font-size: 10px; margin-top: 2px; word-break: break-all; }
.collect-hit .btns { margin: 5px 0 2px; }
.node-ref { border-bottom: 1px dashed var(--line); padding: 5px 0; }
.node-ref small { display: block; color: #7b828c; font-size: 10px; margin-top: 2px; }
button.star { background: #fff8ed; border-color: #fce7c3; color: #b45309; font-weight: 600; }
.old-box { margin: 14px 0; border: 1px dashed #d9dee5; border-radius: 6px; padding: 8px; }
.old-box summary { cursor: pointer; font-size: 11px; color: #7b828c; font-weight: 600; }
.gen-mini { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 8px 0; }
.stage-details { font-size: 10px; color: #7b828c; margin: 8px 0; }
.stage-details summary { cursor: pointer; padding: 4px 0; }
.gen-chat-card { border: 1px solid #ece9ff; border-radius: 9px; background: #faf9ff; padding: 9px; margin: 0 0 8px; }
.gen-chat-head { display: flex; justify-content: space-between; align-items: center; font-size: 11px; gap: 6px; }
.gen-chat-head b { margin-right: auto; font-size: 11px; }
.gen-chat { max-height: 240px; overflow: auto; display: flex; flex-direction: column; gap: 7px; padding: 8px 2px; margin: 6px 0; }
.gen-bubble { position: relative; border-radius: 8px; padding: 8px 10px; font-size: 11px; line-height: 1.7; animation: gen-in .28s ease-out; }
.gen-bubble.user { background: #f0eeff; align-self: flex-end; max-width: 92%; }
.gen-bubble.assistant { background: #fff; border: 1px solid var(--line); align-self: flex-start; max-width: 96%; }
.stage-chip { display: inline-block; font-size: 10px; font-weight: 600; color: #6a5cf0;
  background: #eae6ff; border-radius: 4px; padding: 1px 6px; margin-right: 6px; }
.turn-time { font-size: 10px; color: #aab1ba; }
.gen-bubble .bubble-text { margin-top: 5px; }
.gen-chat-card.streaming { border-color: #b7a9ff; box-shadow: 0 0 0 2px rgba(139,124,246,.1); }
.gen-live { display: inline-flex; align-items: center; gap: 5px; font-size: 10px; color: #6a5cf0; font-weight: 600; white-space: nowrap; }
.gen-live i { width: 6px; height: 6px; border-radius: 50%; background: #8b7cf6; animation: gen-pulse 1.2s ease-in-out infinite; }
.gen-state { font-size: 10px; font-weight: 600; white-space: nowrap; }
.gen-state.ok { color: #0f766e; } .gen-state.bad { color: #dc2626; }
.gen-bubble.streaming::after { content: '▍'; color: #8b7cf6; margin-left: 3px; animation: gen-blink .9s step-end infinite; }
.gen-error { display: flex; align-items: center; justify-content: space-between; gap: 8px;
  font-size: 10px; color: #b91c1c; background: #fef2f2; border: 1px solid #fecaca; border-radius: 6px; padding: 6px 8px; margin: 6px 0; }
@keyframes gen-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes gen-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .4; transform: scale(.7); } }
@keyframes gen-blink { 50% { opacity: 0; } }

/* 弹窗与抽屉 */
.modal { position: fixed; inset: 0; z-index: 50; background: rgba(24, 30, 40, .42);
  display: flex; align-items: center; justify-content: center; }
.modal-box { width: min(620px, 90vw); background: #fff; border-radius: 12px; padding: 20px;
  box-shadow: 0 16px 48px rgba(24, 30, 40, .22); }
.modal-box textarea { width: 100%; padding: 10px; border: 1px solid var(--line); border-radius: 8px;
  font-size: 13px; line-height: 1.7; resize: vertical; }
.model-box { width: min(560px, 92vw); max-height: 86vh; overflow: auto; }
.model-box .field { margin: 8px 0; }
.drawer { position: fixed; inset: 0; z-index: 45; background: rgba(24, 30, 40, .32);
  display: flex; justify-content: flex-end; }
.drawer-box { width: min(360px, 90vw); height: 100%; background: #fff; padding: 16px;
  box-shadow: -8px 0 30px rgba(24, 30, 40, .14); display: flex; flex-direction: column; }
.drawer-head { display: flex; align-items: center; gap: 10px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.drawer-head b { font-size: 14px; } .drawer-head .hint { flex: 1; }
.outline-list { flex: 1; overflow: auto; padding: 8px 0; }
.outline-row { display: block; width: 100%; text-align: left; border: 0; background: transparent;
  border-radius: 6px; padding: 7px 10px; font-size: 12px; color: #565d67; }
.outline-row:hover { background: #f5f6f8; border: 0; }
.outline-row.on { background: #f0eeff; color: #6a5cf0; font-weight: 600; }
.outline-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; margin-right: 8px; background: #c8cdd5; }
.outline-dot.d0 { background: #8b7cf6; } .outline-dot.d1 { background: #ff6b4a; } .outline-dot.d2 { background: #14b8a6; }

/* 顶部文档标签条（WPS 式） */
.tabstrip { flex: none; display: flex; align-items: flex-end; gap: 8px; height: 38px; padding: 0 10px;
  background: #edf0f4; border-bottom: 1px solid var(--line); }
.tabstrip-list { flex: 1; min-width: 0; display: flex; align-items: flex-end; gap: 4px;
  overflow-x: auto; overflow-y: hidden; scrollbar-width: thin; }
.tabstrip-list::-webkit-scrollbar { height: 3px; }
.tabstrip-list::-webkit-scrollbar-thumb { background: #cfd4dc; border-radius: 2px; }
.tab-card { flex: 0 1 auto; min-width: 112px; max-width: 208px; height: 31px; display: flex; align-items: center;
  gap: 6px; padding: 0 7px 0 9px; margin-bottom: -1px; cursor: pointer; font-size: 12px; color: #6b7280;
  background: transparent; border: 1px solid transparent; border-bottom: 0; border-radius: 8px 8px 0 0;
  transition: background .12s, color .12s; }
.tab-card:hover { background: #e2e6ed; color: #2b2f36; }
.tab-card.on { background: #fff; color: #1f2329; font-weight: 600; border-color: var(--line);
  box-shadow: 0 -2px 0 #6a5cf0 inset; }
.tab-ico { flex: none; width: 15px; height: 15px; }
.tab-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tab-x { flex: none; border: 0; background: transparent; color: #9aa1ab; font-size: 11px; line-height: 1;
  padding: 2px 3px; border-radius: 4px; opacity: 0; }
.tab-card:hover .tab-x, .tab-card.on .tab-x { opacity: 1; }
.tab-x:hover { color: #dc2626; background: #fdecec; border: 0; }
.tab-empty { font-size: 11px; color: #98a0aa; padding: 0 2px 9px; }
.tabstrip-actions { flex: none; display: flex; align-items: center; gap: 2px; padding-bottom: 5px; }
.tab-add, .tab-more-btn { border: 0; background: transparent; color: #4b5563; font-size: 15px; line-height: 1;
  padding: 5px 8px; border-radius: 6px; font-weight: 500; }
.tab-add:hover, .tab-more-btn:hover { background: #dde2e9; color: #111827; border: 0; }
.menu.tabs-menu { min-width: 236px; max-height: 320px; overflow-y: auto; }
.menu.tabs-menu button.on { color: #5b4bd6; font-weight: 600; }

/* 底部状态栏 */
.statusbar { height: 34px; flex: none; display: flex; align-items: center; gap: 6px; padding: 0 12px;
  background: #fff; border-top: 1px solid var(--line); font-size: 11px; color: #8a9099; }
.sb-add.on { background: #f0eeff; color: #6a5cf0; }
.sb-add, .sb { border: 0; background: transparent; color: #8a9099; font-size: 11px; padding: 5px 8px; border-radius: 5px; }
.sb-add:hover, .sb:hover { background: #f2f3f5; color: var(--ink); border: 0; }
.sb-grow { flex: 1; }
.sb-status { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #aab1ba; }
.sb-hint { color: #b2b8c0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px; }
</style>
