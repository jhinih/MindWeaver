<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import MindMapCanvas from './components/MindMapCanvas.vue'
import {
  allReferences, analyzeDocument, changeShape, chatApply, chatSend, chatSession,
  chatSessionCreate, chatSessionDelete, chatSessions, clearModelSettings, collectHit,
  createTask, directionAdd, directionDelete, exportUrl, generateKnowledgeTask,
  generatePrompt, generateStream, getTask, importDiagram, knowledgeAdd, knowledgeAnswer,
  knowledgeDelete, knowledgeDirections, knowledgeGet, knowledgeList, knowledgeStats,
  knowledgeUpdate, linkKnowledge, listTasks, liveReferences, masteryData, modelStatus,
  practiceCheck, practiceGenerate, referenceAdd, referenceDelete, referenceUpdate,
  refreshReferences, saveModelSettings, submitText, supportedFormats, taskConversation,
  taskReport, testModel, updateNodes, uploadDocument,
} from './api'
import type { FormatsResult } from './api'
import type {
  AIGenerateBody, AnswerData, ChatContext, ChatMessage, ChatSession, CheckResult,
  ConversationTurn, Direction, ExternalHit, ExternalInfo, GenerateStartEvent, KnowledgeItem, LayoutNode,
  MasteryData, MindNode, MindPatch, ModelStatus, PracticeBank, Project, ReferenceItem,
  RefWrite, ReportData, SourceDiagnostic, StageEvent, TaskData,
} from './types'

type Tab = 'node' | 'knowledge' | 'web' | 'refs' | 'practice' | 'report' | 'chat'
type Fmt = 'svg' | 'markdown' | 'json' | 'references/markdown' | 'report/markdown' | 'radar'

// 导出元信息：文件名后缀、扩展名、MIME 与提示文案
const EXPORT_META: Record<Fmt, { label: string; suffix: string; ext: string; mime: string }> = {
  svg: { label: 'SVG 矢量图', suffix: '导图', ext: 'svg', mime: 'image/svg+xml' },
  markdown: { label: 'Markdown 大纲', suffix: '大纲', ext: 'md', mime: 'text/markdown' },
  'references/markdown': { label: '参考链接清单', suffix: '参考链接', ext: 'md', mime: 'text/markdown' },
  'report/markdown': { label: '五维评测报告', suffix: '评测报告', ext: 'md', mime: 'text/markdown' },
  json: { label: 'JSON 任务数据', suffix: '任务数据', ext: 'json', mime: 'application/json' },
  radar: { label: '五维雷达图', suffix: '雷达图', ext: 'svg', mime: 'image/svg+xml' },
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
const tab = ref<Tab>('chat')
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
const refProjects = ref<Project[]>([])
const linkKid = ref('')

// 练习与掌握度
const practiceKid = ref('K12')
const bank = ref<PracticeBank | null>(null)
const answers = ref<Record<string, unknown>>({})
const checkResults = ref<Record<string, CheckResult>>({})
const masters = ref<MasteryData | null>(null)

// 评测
const report = ref<ReportData | null>(null)
const radarUrl = computed(() => task.value ? exportUrl(task.value.id, 'radar') : '')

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
const showGenChat = ref(true)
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
  tab.value = 'chat'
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
  key_tech: '', prerequisites: '', related: '', projects: '' })
const kbMsg = ref('')
const showRefEdit = ref(false)
const refEditMode = ref<'add' | 'edit'>('add')
const refForm = ref<RefWrite & { original_url?: string }>({ title: '', url: '', type: 'doc' })
const showDirBox = ref(false)
const dirForm = ref({ id: '', name: '', tech: '', scene: '' })
const kbDataMsg = ref('')
const showExplanations = ref<Record<string, boolean>>({})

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
function openModel() {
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
/** 上传/粘贴后：配了模型就走 AI 分析，没配就明确用本地规则（不冒充 AI）。 */
async function afterInput(label: string, text?: string) {
  if (model.value?.configured) {
    await aiGenerate({
      topic: (title.value || aiPrompt.value || label).trim(),
      ...(text ? { text } : { path: path.value }),
      shape: shape.value, deep: deep.value,
    })
  } else {
    await generate()
  }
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
    await afterInput('粘贴材料', pasted.value)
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
  selectedId.value = null
  collapsed.value = new Set()
  history.value = []
  future.value = []
  report.value = null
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
  // radar 默认内联给页面 <img> 用，下载时显式带 download=1 取附件响应
  const url = exportUrl(task.value!.id, fmt) + (fmt === 'radar' ? '?download=1' : '')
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
    refProjects.value = r.projects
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
    practiceKid.value = kid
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

// ---- 练习 ----
function goPractice(kid?: string) {
  if (kid) practiceKid.value = kid
  tab.value = 'practice'
  loadPractice()
}
async function loadPractice() {
  try {
    bank.value = await practiceGenerate(practiceKid.value)
    answers.value = {}
    checkResults.value = {}
    masters.value = await masteryData()
  } catch (e) { status.value = '练习生成失败：' + msg(e) }
}
async function submit(qid: string, qtype: string) {
  try {
    const a = answers.value[qid]
    const r = await practiceCheck(practiceKid.value, qid, a === undefined ? (qtype === 'short' ? '' : -1) : a)
    checkResults.value = { ...checkResults.value, [qid]: r }
    masters.value = await masteryData()
    status.value = r.correct ? '回答正确，掌握度已更新' : '回答有误，参考答案与查证链接已显示'
  } catch (e) { status.value = '判定失败：' + msg(e) }
}

// ---- 评测 ----
async function loadReport() {
  if (!task.value) return
  try {
    report.value = await taskReport(task.value.id)
  } catch (e) { status.value = '评测加载失败：' + msg(e) }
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
    refProjects.value = r.projects
    const id = selectId ?? kbDetail.value?.id
    if (id) kbDetail.value = await knowledgeGet(id)
  } catch (e) { status.value = '知识库刷新失败：' + msg(e) }
}
function openKbNew() {
  kbEditMode.value = 'add'
  kbForm.value = { name: '', summary: '', direction: dirs.value[0]?.id ?? 'agent',
    difficulty: 2, key_tech: '', prerequisites: '', related: '', projects: '' }
  kbMsg.value = ''
  showKbEdit.value = true
}
function openKbEdit() {
  const k = kbDetail.value
  if (!k) return
  kbEditMode.value = 'edit'
  kbForm.value = { name: k.name, summary: k.summary, direction: k.direction,
    difficulty: k.difficulty, key_tech: k.key_tech.join('、'),
    prerequisites: k.prerequisites.join('、'), related: k.related.join('、'),
    projects: k.projects.join('、') }
  kbMsg.value = ''
  showKbEdit.value = true
}
async function saveKb() {
  const f = kbForm.value
  const payload = { name: f.name.trim(), summary: f.summary.trim(), direction: f.direction,
    difficulty: Number(f.difficulty), key_tech: splitList(f.key_tech),
    prerequisites: splitList(f.prerequisites), related: splitList(f.related),
    projects: splitList(f.projects) }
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
  tab.value = 'chat'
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
  if (t === 'report') loadReport()
  if (t === 'practice') {
    if (!bank.value) loadPractice()
    else if (!masters.value) masteryData().then(d => masters.value = d).catch(() => {})
  }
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
// ---- 刷新恢复：只加载最近一次已保存的导图，绝不自动触发生成 ----
async function restoreLatestTask() {
  try {
    const list = await listTasks()
    if (!list.length) {
      status.value = '欢迎使用：在上方写一句主题后点「生成导图」即可开始（刷新不会自动生成）'
      return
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

onMounted(async () => {
  await loadKnowledge()
  await selectKnowledge('K12')
  await loadSessions()
  // 刷新只恢复上次导图；四段式生成一律由用户点「生成导图」/回车手动触发
  await restoreLatestTask()
})
</script>

<template>
  <div class="app">
    <header class="top">
      <div class="brand">MindWeaver <span>基于大模型的多源资料结构化导图生成与可视化编辑系统</span></div>
      <div class="tools">
        <label>图型
          <select v-model="shape" class="sel">
            <option value="mindmap">思维导图</option>
            <option value="flowchart">流程图</option>
            <option value="fishbone">鱼骨图</option>
          </select>
        </label>
        <label>去重 <input v-model.number="threshold" type="number" step="0.05" min="0" max="1" class="num" /></label>
        <label>迭代 <input v-model.number="iterations" type="number" min="0" max="300" class="num" /></label>
        <span class="param-tip">生成参数</span>
      </div>
      <div class="model-tools">
        <span class="badge" :class="model?.configured ? 'on' : 'off'">
          {{ model?.configured ? '模型已配置' : '未配置模型' }}
        </span>
        <button @click="openModel">模型服务</button>
      </div>
    </header>

    <main class="body">
      <aside class="left panel">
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
          {{ kbStats.reference_link_count ?? 0 }} 条参考链接 · {{ kbStats.reference_project_count ?? 0 }} 个课程参考项目</p>
        <h3>节点合并日志</h3>
        <p class="hint">{{ task?.merge_log?.length ? `合并 ${task.merge_log.length} 个近似节点` : '无近似节点合并' }}</p>
        <ul v-if="task?.merge_log?.length" class="log">
          <li v-for="(m, i) in task.merge_log" :key="i">{{ m.label }} → {{ m.kept }}（{{ m.score }}）</li>
        </ul>
      </aside>

      <section class="center">
        <div class="source-bar">
          <span class="sb-step">① AI 生成</span>
          <input v-model="aiPrompt" class="prompt-in"
                 placeholder="写一句主题/提示词，例如：用思维导图讲清 MCP 协议与 Agent 记忆"
                 title="写一句主题即可出图；生成时自动网页搜索参考资料并挂到节点"
                 @keyup.enter="aiFromPrompt" />
          <button class="primary" :disabled="busy" @click="aiFromPrompt">
            {{ busy ? '生成中…' : '生成导图' }}
          </button>
          <label class="chk"><input v-model="deep" type="checkbox" /> 深度思考</label>
          <button class="src" @click="showLocalSources = !showLocalSources">
            {{ showLocalSources ? '收起本地资料' : '本地资料 / 导入（可选）' }}
          </button>
          <span v-if="liveHits.length" class="tag live">本次网页资料 {{ liveHits.length }} 条 · 覆盖 {{ liveExternal?.covered_nodes ?? 0 }}/{{ liveExternal?.node_count ?? 0 }} 节点</span>
          <span class="ai-stage" :title="model?.hint ?? ''">
            {{ lastStage ? lastStage.stage + '：' + lastStage.detail
               : (model?.configured ? '模型就绪 · 骨架 → 结构 → 说明 → 实时链接'
                                   : '未配置模型 · 用本地兜底并明确标注') }}
          </span>
        </div>
        <div v-if="showLocalSources" class="local-bar">
          <span class="sb-step">本地资料</span>
          <input v-model="path" class="path" placeholder="资料路径（可选）" @keyup.enter="generate" />
          <button class="src" :disabled="busy" @click="fileInput?.click()">📄 上传文档</button>
          <input ref="fileInput" type="file" class="hidden-file" :accept="uploadAccept" @change="onUpload" />
          <button class="src" :disabled="busy" @click="showText = true">✎ 粘贴材料</button>
          <button class="src" :disabled="busy" @click="importInput?.click()">⇲ 导入导图</button>
          <input ref="importInput" type="file" class="hidden-file" :accept="importAccept" @change="onImport" />
          <input v-model="title" class="title-in" placeholder="中心主题（可选）" />
          <button :disabled="busy" @click="generate">解析生成</button>
          <button :disabled="busy" @click="aiAnalyzeCurrent">AI 分析当前资料</button>
          <button :disabled="busy" @click="generateKnowledge(null)">知识点导图</button>
          <span class="sb-hint" :title="formats?.hint ?? ''">
            {{ sourceHint || (formats ? `支持 ${formats.formats.length} 种资料格式 · ${Object.keys(formats.import_formats).length} 种导图导入` : '加载格式…') }}
          </span>
        </div>
        <div class="canvas-bar">
          <button :disabled="!task || !history.length" @click="undo">撤销</button>
          <button :disabled="!task || !future.length" @click="redo">重做</button>
          <button :disabled="!task" @click="relayout">重新布局</button>
          <span class="spacer"></span>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('svg')">SVG</button>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('markdown')">大纲</button>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('references/markdown')">参考链接</button>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('report/markdown')">评测报告</button>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('radar')">雷达图</button>
          <button :disabled="!task || exportBusy" title="选择保存位置后下载" @click="doExport('json')">JSON</button>
        </div>
        <div v-if="!task" class="empty-canvas">
          <b>还没有导图</b>
          <p>在上方「① AI 生成」条写一句主题或提示词，点「生成导图」开始；刷新页面只会恢复上次导图，不会自动生成。</p>
          <p class="hint">也可以点「本地资料 / 导入（可选）」上传文档、粘贴材料或导入已有导图。</p>
        </div>
        <MindMapCanvas v-else :nodes="nodes" :edges="edges" :selected-id="selectedId"
                       :collapsed="collapsed" :reset-key="`${task?.id ?? ''}|${metrics?.shape ?? ''}`"
                       @select="onSelect" @toggle="onToggle"
                       @move="onMove" @refs="onRefs" />
      </section>

      <aside class="right panel">
        <div class="tabs">
          <button v-for="t in (['node','chat','knowledge','web','refs','practice','report'] as Tab[])" :key="t"
                  :class="{ on: tab === t }" @click="tab = t">
            {{ { node: '节点', chat: '对话', knowledge: '知识点', web: '网页搜索', refs: '参考链接', practice: '练习', report: '评测' }[t] }}
          </button>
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

        <!-- AI 多轮对话：带着导图大纲与选中节点资料 -->
        <template v-else-if="tab === 'chat'">
          <h3>AI 多轮对话（带着导图与节点资料）</h3>
          <div class="gen-chat-card" :class="{ streaming: genStreaming }">
            <div class="gen-chat-head">
              <b>生成导图的对话（{{ genConversation.length }} 节点）</b>
              <span v-if="genStreaming" class="gen-live"><i></i> 正在流式生成</span>
              <span v-else-if="genStreamError" class="gen-state bad">未完成</span>
              <span v-else-if="genConversation.length" class="gen-state ok">已完成</span>
              <button class="mini" @click="showGenChat = !showGenChat">{{ showGenChat ? '收起' : '展开' }}</button>
            </div>
            <p class="hint" v-if="genStartInfo">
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
            <p class="hint">下方会话已自动带上本次生成结果，可直接继续多轮追问。</p>
          </div>
          <div class="btns">
            <button class="primary" @click="newSession">＋ 新会话</button>
            <button :disabled="!activeSid" @click="deleteChat">删除会话</button>
          </div>
          <select v-model="activeSid" class="sel wide" @change="selectSession(activeSid)">
            <option value="">选择会话…</option>
            <option v-for="s in sessions" :key="s.id" :value="s.id">{{ s.title }}（{{ s.n ?? 0 }} 条）</option>
          </select>
          <p class="hint">每轮自动带上：最新导图大纲（带节点 id）＋ 选中节点的说明/原文片段/参考链接/知识点 ＋ 最近 12 条历史消息。模型可给出导图修改补丁，一键应用。</p>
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
          <div class="chat-log">
            <div v-for="m in chatMessages" :key="m.id" class="bubble" :class="m.role">
              <b>{{ m.role === 'user' ? '我' : 'AI' }}</b>
              <div class="bubble-text">{{ m.content }}</div>
              <span v-if="m.patch" class="tag">含 {{ m.patch.operations.length }} 条导图修改建议</span>
            </div>
            <p v-if="!chatMessages.length" class="hint">还没有消息。选中画布节点后问一句，或点下方快捷指令。</p>
          </div>
          <div class="chat-input">
            <textarea v-model="chatInput" rows="2" placeholder="围绕当前导图连续追问…（Enter 发送）"
                      @keyup.enter.exact.prevent="sendChat()"></textarea>
            <div class="btns">
              <button class="primary" :disabled="chatBusy || model?.configured !== true" @click="sendChat()">发送</button>
              <label class="chk"><input v-model="chatDeep" type="checkbox" /> 深度思考</label>
            </div>
          </div>
          <div class="btns">
            <button class="mini" @click="quickChat('请解释这个节点，并说明它的原文依据与参考链接')">解释选中节点</button>
            <button class="mini" @click="quickChat('在选中节点下补充两个子分支（add 的 parent 用选中节点 id），并为新增节点实时网页搜索最新资料，输出 mindmap-patch 补丁')">扩充分支</button>
            <button class="mini" @click="quickChat('这张导图分了哪些方向？各举一个关键节点')">梳理全图</button>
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
        </template>

        <!-- AI 知识点 -->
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
            <h3>课程参考项目可借鉴点</h3>
            <div v-for="p in kbDetail.reference_projects ?? []" :key="p.name" class="card">
              <a class="link" :href="p.url" target="_blank" rel="noopener">{{ p.name }}</a>
              <small>{{ p.stack }}</small>
              <ul><li v-for="(b, i) in p.borrow" :key="i">{{ b }}</li></ul>
            </div>
            <p v-if="!kbDetail.reference_projects?.length" class="hint">该知识点未标注参考项目。</p>
            <div class="btns">
              <button @click="generateKnowledge(kbDetail.direction)">按本方向生成导图</button>
              <button @click="goPractice(kbDetail?.id)">生成巩固练习</button>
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

        <!-- 网页搜索：参考链接的唯一来源；搜到的资料可选择性转化为知识库 -->
        <template v-else-if="tab === 'web'">
          <h3>网页搜索 <span class="tag live">参考资料从这里来</span> <span class="tag live">国内信源优先</span></h3>
          <p class="hint">与 genai-mindmap 同款逻辑：参考资料是<b>网页搜索得来的真实网页</b>，且<b>国内信源优先</b>——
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
            <p class="hint">知识库里是<b>你自己搜到并选择性收藏</b>的资料（可增删改查、可用来出练习），
              不参与导图节点的参考链接挂载；收藏来源会打「⭐ 由网页搜索转化」。</p>
            <div class="btns"><button @click="tab = 'knowledge'">打开知识库管理</button></div>
          </div>
        </template>

        <!-- 参考链接：导图节点上已挂接的网页搜索资料 -->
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
            <h3>课程参考项目（{{ refProjects.length }}）</h3>
            <div v-for="p in refProjects" :key="p.name" class="card">
              <a class="link" :href="p.url" target="_blank" rel="noopener">{{ p.name }}</a>
              <small>{{ p.stack }}</small>
              <ul><li v-for="(b, i) in p.borrow" :key="i">{{ b }}</li></ul>
            </div>
          </details>
        </template>

        <!-- 练习与掌握度 -->
        <template v-else-if="tab === 'practice'">
          <h3>巩固练习与掌握度</h3>
          <div class="filters">
            <select v-model="practiceKid" class="sel wide">
              <option v-for="k in kbItems" :key="k.id" :value="k.id">{{ k.id }} {{ k.name }}</option>
            </select>
            <button @click="loadPractice">生成 3 道同类题</button>
          </div>
          <p class="hint" v-if="masters">已练习 {{ masters.stats.practiced }} / {{ masters.stats.total_knowledge }} 个知识点，
            已掌握 {{ masters.stats.mastered }} 个，平均掌握度 {{ masters.stats.average_mastery }}</p>
          <div v-for="(q, i) in bank?.questions ?? []" :key="q.qid" class="card">
            <b>{{ i + 1 }}. {{ q.question }}</b>
            <template v-if="q.type === 'single'">
              <label v-for="(o, j) in q.options ?? []" :key="j" class="opt">
                <input type="radio" :name="q.qid" :value="j" v-model="answers[q.qid]" /> {{ o }}
              </label>
            </template>
            <textarea v-else v-model="answers[q.qid]" class="wide" rows="3" placeholder="结合参考链接简述" />
            <div class="btns"><button @click="submit(q.qid, q.type)">提交判定</button></div>
            <div v-if="checkResults[q.qid]" class="explain">
              <p class="hint" :class="checkResults[q.qid].correct ? 'ok' : 'bad'">
                {{ checkResults[q.qid].correct ? '回答正确' : '回答有误' }} · 参考答案：{{ checkResults[q.qid].answer }}
              </p>
              <p class="hint"><b>解析注释</b>：{{ checkResults[q.qid].explanation }}</p>
              <p class="hint">判定依据：{{ checkResults[q.qid].evidence }}
                <template v-if="checkResults[q.qid].keywords_hit?.length">
                  · 命中关键词：{{ checkResults[q.qid].keywords_hit?.join('、') }}</template>
              </p>
            </div>
            <div class="btns">
              <button class="mini" @click="showExplanations = { ...showExplanations, [q.qid]: !showExplanations[q.qid] }">
                {{ showExplanations[q.qid] ? '收起解析' : '查看解析注释（不判分）' }}
              </button>
            </div>
            <p v-if="showExplanations[q.qid]" class="snippet">{{ q.explanation }}</p>
            <div v-for="(r, j) in q.references" :key="j">
              <a class="link" :href="r.url" target="_blank" rel="noopener">{{ r.title }}</a>
            </div>
          </div>
        </template>

        <!-- 五维评测 -->
        <template v-else-if="tab === 'report'">
          <h3>五维可解释评测</h3>
          <template v-if="report">
            <div class="radar"><img :src="radarUrl" alt="五维能力雷达" /></div>
            <div class="kv"><span>综合得分</span><b>{{ report.total }}</b></div>
            <div class="kv"><span>重点关注</span><b>{{ report.focus.name }}</b></div>
            <p class="hint">{{ report.focus.action }}</p>
            <table class="rep">
              <thead><tr><th>维度</th><th>得分</th><th>权重</th></tr></thead>
              <tbody>
                <tr v-for="d in report.dimensions" :key="d.name">
                  <td>{{ d.name }}<small>{{ d.evidence }}</small></td>
                  <td>{{ d.score }}</td><td>{{ d.weight }}</td>
                </tr>
              </tbody>
            </table>
            <h3>能力覆盖</h3>
            <p class="hint">{{ report.capabilities.join(' · ') }}</p>
            <div class="btns"><button :disabled="exportBusy" title="选择保存位置后下载" @click="doExport('report/markdown')">导出评测报告</button></div>
          </template>
          <p v-else class="hint">生成导图后显示五维评测与雷达图。</p>
        </template>
      </aside>
    </main>

    <div v-if="showText" class="modal" @click.self="showText = false">
      <div class="modal-box">
        <h3>粘贴材料（复用 genai-mindmap 的「材料」输入范式）</h3>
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
        <h3>模型服务（复用 genai-mindmap 的 Chat Completions 兼容配置）</h3>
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
        <label class="field">参考项目名<input v-model="kbForm.projects" /></label>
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
        <p class="hint">链接挂在知识点 {{ kbDetail?.id }} {{ kbDetail?.name }} 下，保存后立即出现在知识点详情、参考链接总表与练习查证依据里。</p>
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

    <footer class="status" :title="status">{{ status }}<span v-if="sourceHint" class="status-src">　·　{{ sourceHint }}</span></footer>
  </div>
</template>

<style>
* { box-sizing: border-box; }
body { margin: 0; font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif; color: #0f172a; background: #eef2f7; }
/* 拖拽画布期间全局禁选，避免鼠标途经的文字被刷成蓝色高亮；拖拽结束即恢复，平时仍可复制内容 */
body.mw-no-select, body.mw-no-select * { user-select: none !important; -webkit-user-select: none !important; }
body.mw-no-select input, body.mw-no-select textarea { user-select: text !important; -webkit-user-select: text !important; }
body.mw-no-select { cursor: grabbing; }
.app { height: 100vh; display: flex; flex-direction: column; }
.top { display: flex; align-items: center; gap: 18px; padding: 10px 16px; background: #fff; border-bottom: 1px solid #e2e8f0; flex-wrap: wrap; }
.brand { font-weight: 700; font-size: 17px; color: #0d9488; white-space: nowrap; }
.brand span { font-weight: 400; font-size: 12px; color: #64748b; margin-left: 8px; }
.tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: #475569; }
.path { width: 270px; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; }
.num { width: 58px; padding: 6px; border: 1px solid #cbd5e1; border-radius: 6px; }
.sel { padding: 6px; border: 1px solid #cbd5e1; border-radius: 6px; background: #fff; font-size: 12px; }
.wide { width: 100%; }
button { padding: 7px 12px; border: 1px solid #cbd5e1; background: #fff; border-radius: 6px; cursor: pointer; font-size: 12px; color: #0f172a; }
button:hover:not(:disabled) { border-color: #0d9488; color: #0d9488; }
button:disabled { opacity: .45; cursor: not-allowed; }
button.primary { background: #0d9488; color: #fff; border-color: #0d9488; }
button.primary:hover:not(:disabled) { background: #0f766e; color: #fff; }
.body { flex: 1; display: grid; grid-template-columns: 220px 1fr 350px;
  grid-template-rows: minmax(0, 1fr); min-height: 0; }
/* grid 行高必须锁在容器高度内，否则长内容会把 panel 撑出视口，底部状态栏变成悬浮白条遮挡右栏对话框 */
.panel { background: #fff; padding: 14px; min-height: 0; overflow: auto; border-right: 1px solid #e2e8f0; }
.right { border-right: none; border-left: 1px solid #e2e8f0; padding: 0 14px 14px; }
h3 { font-size: 13px; margin: 14px 0 8px; padding-bottom: 6px; border-bottom: 1px solid #e2e8f0; }
h3:first-child { margin-top: 0; }
.kv { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; margin: 7px 0; }
.kv span { color: #64748b; }
.kv b { font-weight: 600; text-align: right; word-break: break-all; }
.metrics div { display: flex; justify-content: space-between; font-size: 12px; padding: 5px 0; border-bottom: 1px dashed #e2e8f0; }
.metrics span { color: #64748b; }
.hint { font-size: 12px; color: #94a3b8; line-height: 1.7; }
.hint.ok { color: #0d9488; } .hint.bad { color: #e11d48; }
.snippet { font-size: 12px; background: #f1f5f9; padding: 10px; border-radius: 6px; line-height: 1.7; color: #334155; }
.desc { font-size: 12px; line-height: 1.8; background: #f0fdfa; padding: 10px; border-radius: 6px; color: #134e4a; }
.log { font-size: 11px; color: #475569; padding-left: 16px; line-height: 1.8; }
.field { display: block; font-size: 12px; color: #64748b; margin: 10px 0; }
.field input, textarea { width: 100%; padding: 7px; margin-top: 4px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; }
.btns { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
.filters { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; }
.filters input { padding: 7px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; }
.tabs { display: flex; flex-wrap: wrap; gap: 4px; padding: 10px 0 8px; position: sticky; top: 0; background: #fff; z-index: 2; }
.tabs button { flex: 1 0 auto; min-width: 44px; padding: 6px 3px; font-size: 11px; }
.tabs button.on { background: #0d9488; color: #fff; border-color: #0d9488; }
.kb-list { max-height: 210px; overflow: auto; border: 1px solid #e2e8f0; border-radius: 6px; }
.kb-item { display: block; width: 100%; text-align: left; border: none; border-bottom: 1px dashed #e2e8f0; border-radius: 0; padding: 7px 9px; }
.kb-item b { display: block; font-size: 12px; font-weight: 600; }
.kb-item small, .card small, .block small { display: block; color: #94a3b8; font-size: 11px; margin-top: 2px; }
.kb-item.on { background: #f0fdfa; border-left: 3px solid #0d9488; }
.link { display: inline-block; color: #0284c7; font-size: 12px; text-decoration: none; margin: 3px 0; word-break: break-all; }
.link:hover { text-decoration: underline; }
.link.block { display: block; padding: 6px 8px; border-bottom: 1px dashed #e2e8f0; }
.tag { background: #e0f2fe; color: #0369a1; font-size: 10px; border-radius: 4px; padding: 1px 5px; margin-left: 4px; }
.card { border: 1px solid #e2e8f0; border-radius: 6px; padding: 9px; margin: 8px 0; font-size: 12px; }
.card b { font-size: 12px; }
.card ul { margin: 6px 0 0; padding-left: 16px; color: #475569; line-height: 1.7; }
.opt { display: block; font-size: 12px; margin: 5px 0; line-height: 1.6; color: #334155; }
.radar { text-align: center; }
.radar img { width: 260px; height: 260px; }
.rep { width: 100%; border-collapse: collapse; font-size: 11px; }
.rep th, .rep td { border-bottom: 1px solid #e2e8f0; padding: 6px 4px; text-align: left; vertical-align: top; }
.rep small { display: block; color: #94a3b8; line-height: 1.5; margin-top: 2px; }
.center { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.source-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 12px;
  background: #f0fdfa; border-bottom: 1px solid #99f6e4; }
.sb-step { font-size: 12px; font-weight: 700; color: #0f766e; white-space: nowrap; }
.sb-sep { width: 1px; height: 18px; background: #99f6e4; margin: 0 2px; }
.source-bar .path { width: 200px; }
.title-in { width: 165px; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; }
.source-bar .src { background: #fff; border-color: #5eead4; color: #0f766e; font-weight: 600; }
.source-bar .src:hover:not(:disabled) { border-color: #0d9488; color: #0d9488; }
.hidden-file { display: none; }
.param-tip { font-size: 11px; color: #94a3b8; }
.sb-hint { font-size: 11px; color: #64748b; margin-left: 4px; }
.status-src { color: #0d9488; }
.modal { position: fixed; inset: 0; z-index: 20; background: rgba(15,23,42,.45);
  display: flex; align-items: center; justify-content: center; }
.modal-box { width: min(620px, 90vw); background: #fff; border-radius: 10px; padding: 18px;
  box-shadow: 0 12px 40px rgba(15,23,42,.25); }
.modal-box textarea { width: 100%; padding: 10px; border: 1px solid #cbd5e1; border-radius: 6px;
  font-size: 13px; line-height: 1.7; resize: vertical; font-family: inherit; }
.canvas-bar { display: flex; gap: 6px; padding: 8px 12px; background: #fff; border-bottom: 1px solid #e2e8f0; flex-wrap: wrap; }
.empty-canvas { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 8px; padding: 30px; text-align: center; color: #475569; background: #f8fafc; }
.empty-canvas b { font-size: 16px; color: #0f766e; }
.empty-canvas p { margin: 0; max-width: 560px; font-size: 13px; line-height: 1.8; }
.spacer { flex: 1; }
.canvas { width: 100%; height: 100%; display: block; touch-action: none; cursor: grab; }
.canvas.panning { cursor: grabbing; }
.node { cursor: grab; }
.node:active { cursor: grabbing; }
.status { flex: none; padding: 7px 16px; font-size: 12px; color: #475569; background: #fff;
  border-top: 1px solid #e2e8f0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.model-tools { margin-left: auto; display: flex; align-items: center; gap: 8px; }
.badge { font-size: 11px; padding: 4px 9px; border-radius: 20px; border: 1px solid #cbd5e1; color: #64748b; }
.badge.on { background: #f0fdfa; border-color: #5eead4; color: #0f766e; font-weight: 600; }
.badge.off { background: #fff7ed; border-color: #fed7aa; color: #c2410c; }
.ai-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 12px;
  background: #fffbeb; border-bottom: 1px solid #fde68a; }
.ai-step { font-size: 12px; font-weight: 700; color: #b45309; white-space: nowrap; }
.prompt-in { width: 330px; padding: 7px 10px; border: 1px solid #fcd34d; border-radius: 6px; font-size: 12px; }
.ai-bar .primary { background: #d97706; border-color: #d97706; }
.ai-bar .primary:hover:not(:disabled) { background: #b45309; }
.chk { font-size: 11px; color: #92400e; display: flex; align-items: center; gap: 3px; white-space: nowrap; }
.ai-stage { font-size: 11px; color: #92400e; margin-left: auto; max-width: 380px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.model-box { width: min(560px, 92vw); max-height: 88vh; overflow: auto; }
.model-box .field { margin: 8px 0; }
.hint b { color: #0f766e; }
/* 知识库增删改查 */
.mini { padding: 3px 7px; font-size: 11px; }
.ref-row { display: flex; align-items: center; gap: 5px; border-bottom: 1px dashed #e2e8f0; }
.ref-row .link { flex: 1; margin: 5px 0; }
.dir-row { display: flex; justify-content: space-between; align-items: center; font-size: 12px; padding: 4px 0; border-bottom: 1px dashed #e2e8f0; }
.material { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px; }
.explain { background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 8px; margin: 8px 0; }
/* AI 多轮对话 */
.chat-context { background: #f0fdfa; border: 1px solid #99f6e4; border-radius: 6px; padding: 8px; margin: 8px 0; font-size: 12px; }
.live-details { margin: 6px 0; }
.live-details summary { cursor: pointer; color: #0f766e; font-size: 12px; }
.live-details .snippet { white-space: pre-wrap; word-break: break-word; margin: 6px 0 0; }
.chat-log { max-height: 300px; min-height: 90px; overflow: auto; display: flex; flex-direction: column; gap: 8px; padding: 8px 0; }
.bubble { border-radius: 8px; padding: 8px 10px; font-size: 12px; line-height: 1.7; }
.bubble.user { background: #e0f2fe; align-self: flex-end; max-width: 90%; }
.bubble.assistant { background: #f1f5f9; align-self: flex-start; max-width: 95%; }
.bubble b { display: block; font-size: 11px; color: #64748b; margin-bottom: 4px; }
.bubble-text { white-space: pre-wrap; word-break: break-word; }
/* 输入区吸附在右栏底部，长对话滚动时也始终可输入；有独立边框与按钮，不会变成空白悬浮条 */
.chat-input { position: sticky; bottom: 0; z-index: 1; background: #fff;
  padding: 6px 0 8px; border-top: 1px solid #e2e8f0; }
.chat-input textarea { width: 100%; padding: 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; resize: vertical; font-family: inherit; }
/* 网页搜索得到的参考链接 */
.live-bar { display: flex; gap: 6px; align-items: center; margin: 8px 0; }
.live-bar input { min-width: 0; flex: 1; padding: 7px 9px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; }
.live-bar button { white-space: nowrap; }
.tag.live { background: #ccfbf1; color: #0f766e; font-weight: 600; }
.diag { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px; font-size: 11px; margin: 8px 0; line-height: 2; }
.src-tag { display: inline-block; border-radius: 4px; padding: 1px 6px; margin: 0 3px; background: #e2e8f0; color: #475569; }
.src-tag.ok { background: #ccfbf1; color: #0f766e; }
.src-tag.empty { background: #fef3c7; color: #92400e; }
.src-tag.error, .src-tag.skipped { background: #fee2e2; color: #b91c1c; }
.live-hit small { display: block; color: #94a3b8; font-size: 10px; margin-top: 2px; }
/* 启动即生成：主入口 + 可选的本地资料折叠区 */
.chk { color: #0f766e; }
.source-bar .prompt-in { width: min(420px, 38vw); }
.local-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 12px;
  background: #f8fafc; border-bottom: 1px solid #e2e8f0; }
.local-bar .path { width: 170px; }
.gen-mini { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 8px 0; }
.stage-details { font-size: 11px; color: #64748b; margin: 8px 0; }
.stage-details summary { cursor: pointer; padding: 4px 0; }
/* 生成导图对话：按轮次呈现的用户提示词与四段式各阶段回答 */
.gen-chat-card { border: 1px solid #99f6e4; border-radius: 8px; background: #f0fdfa;
  padding: 9px; margin: 10px 0; }
.gen-chat-head { display: flex; justify-content: space-between; align-items: center; font-size: 12px; }
.gen-chat { max-height: 260px; overflow: auto; display: flex; flex-direction: column;
  gap: 7px; padding: 8px 2px; margin: 6px 0; }
.gen-bubble { position: relative; border-radius: 8px; padding: 8px 10px; font-size: 12px;
  line-height: 1.7; white-space: normal; }
.gen-bubble.user { background: #e0f2fe; align-self: flex-end; max-width: 92%; }
.gen-bubble.assistant { background: #fff; border: 1px solid #e2e8f0; align-self: flex-start; max-width: 96%; }
.stage-chip { display: inline-block; font-size: 10px; font-weight: 600; color: #0f766e;
  background: #ccfbf1; border-radius: 4px; padding: 1px 6px; margin-right: 6px; }
.turn-time { font-size: 10px; color: #94a3b8; }
.gen-bubble .bubble-text { margin-top: 5px; }
/* 生成初始阶段：对话节点随 SSE 逐条流式出现 */
.gen-chat-card.streaming { border-color: #14b8a6; box-shadow: 0 0 0 2px rgba(20,184,166,.1); }
.gen-chat-head { gap: 6px; }
.gen-chat-head b { margin-right: auto; }
.gen-live { display: inline-flex; align-items: center; gap: 5px; font-size: 10px;
  color: #0f766e; font-weight: 600; white-space: nowrap; }
.gen-live i { width: 6px; height: 6px; border-radius: 50%; background: #14b8a6;
  animation: gen-pulse 1.2s ease-in-out infinite; }
.gen-state { font-size: 10px; font-weight: 600; white-space: nowrap; }
.gen-state.ok { color: #0f766e; }
.gen-state.bad { color: #b91c1c; }
.gen-bubble { animation: gen-in .28s ease-out; }
.gen-bubble.streaming::after { content: '▍'; color: #0d9488; margin-left: 3px;
  animation: gen-blink .9s step-end infinite; }
.gen-error { display: flex; align-items: center; justify-content: space-between; gap: 8px;
  font-size: 11px; color: #b91c1c; background: #fef2f2; border: 1px solid #fecaca;
  border-radius: 6px; padding: 6px 8px; margin: 6px 0; }
@keyframes gen-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes gen-pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: .4; transform: scale(.7); } }
@keyframes gen-blink { 50% { opacity: 0; } }
/* 参考资料：收到的链接可一键收藏成知识库 */
.collect-hit { border-bottom: 1px dashed #e2e8f0; padding: 7px 9px; }
.collect-hit .link { display: inline; }
.collect-hit small { display: block; color: #94a3b8; font-size: 10px; margin-top: 2px; word-break: break-all; }
.collect-hit .btns { margin: 5px 0 2px; }
.node-ref { border-bottom: 1px dashed #e2e8f0; padding: 5px 0; }
.node-ref small { display: block; color: #64748b; font-size: 10px; margin-top: 2px; }
button.star { background: #fffbeb; border-color: #fcd34d; color: #b45309; font-weight: 600; }
.old-box { margin: 14px 0; border: 1px dashed #cbd5e1; border-radius: 6px; padding: 8px; }
.old-box summary { cursor: pointer; font-size: 12px; color: #64748b; font-weight: 600; }
</style>
