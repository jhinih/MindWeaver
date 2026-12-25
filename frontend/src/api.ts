import type {
  AIGenerateBody, AnswerData, ChatApplyResult, ChatReply, ChatSession, CheckResult,
  CollectResult, ConversationResult, Direction, ExternalHit, GenerateStartEvent, KnowledgeItem, KnowledgeWrite,
  LiveResult, MasteryData, MindNode, MindPatch, ModelStatus, PracticeBank, Project,
  RefWrite, ReferenceItem, RefreshResult, ReportData, StageEvent, TaskData, TaskSummary,
} from './types'

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    const text = await res.text()
    throw new Error(`${res.status} ${text}`)
  }
  return res.json() as Promise<T>
}

function post<T>(url: string, body: unknown): Promise<T> {
  return request<T>(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
function patch<T>(url: string, body: unknown): Promise<T> {
  return request<T>(url, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}
function del<T>(url: string): Promise<T> {
  return request<T>(url, { method: 'DELETE' })
}

export function createTask(path: string, params: Record<string, unknown> = {}): Promise<TaskData> {
  return post<TaskData>('/api/tasks', { path, params })
}

export function generateKnowledgeTask(direction: string | null, shape: string): Promise<TaskData> {
  return post<TaskData>('/api/generate/knowledge', { direction, shape })
}

/** 任务列表按创建时间倒序，首项即最近一次生成的导图，用于刷新后原样恢复。 */
export function listTasks(): Promise<TaskSummary[]> {
  return request<TaskSummary[]>('/api/tasks')
}

export function getTask(id: string): Promise<TaskData> {
  return request<TaskData>(`/api/tasks/${id}`)
}

export function updateNodes(id: string, structure: MindNode) {
  return request<{ structure: MindNode; layout: TaskData['layout']; metrics: TaskData['metrics']; references: ReferenceItem[] }>(
    `/api/tasks/${id}/nodes`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ structure }),
    },
  )
}

/** 图型就地切换：只重算布局，不重新生成，节点自带资料原样保留。 */
export function changeShape(id: string, shape: string): Promise<TaskData> {
  return patch<TaskData>(`/api/tasks/${id}/shape`, { shape })
}

export function linkKnowledge(id: string, nodeId: string, kid: string) {
  return post<{ structure: MindNode; layout: TaskData['layout']; metrics: TaskData['metrics']; references: ReferenceItem[] }>(
    `/api/tasks/${id}/link`, { node_id: nodeId, knowledge_id: kid },
  )
}

export function exportUrl(id: string, fmt: 'svg' | 'markdown' | 'json' | 'references/markdown' | 'report/markdown' | 'radar'): string {
  return `/api/tasks/${id}/${fmt}`
}

// ---- AI 知识点与参考链接 ----
export function knowledgeStats(): Promise<Record<string, unknown>> {
  return request('/api/knowledge/stats')
}
export function knowledgeDirections(): Promise<Direction[]> {
  return request('/api/knowledge/directions')
}
export function knowledgeList(direction = '', query = ''): Promise<KnowledgeItem[]> {
  return request(`/api/knowledge?direction=${encodeURIComponent(direction)}&query=${encodeURIComponent(query)}`)
}
export function knowledgeGet(kid: string): Promise<KnowledgeItem> {
  return request(`/api/knowledge/${kid}`)
}
export function knowledgeAnswer(question: string, topK = 3): Promise<AnswerData> {
  return post<AnswerData>('/api/knowledge/answer', { question, top_k: topK })
}
export function allReferences(): Promise<{ total_links: number; total_projects: number; links: ReferenceItem[]; projects: Project[]; directions: Direction[] }> {
  return request('/api/references')
}
export function referenceProjects(): Promise<Project[]> {
  return request('/api/projects')
}
/** 网页搜索：国内信源优先；scope=cn 仅国内源，scope=all 才带上学术源。 */
export function liveReferences(query: string, limit = 40, scope: 'web' | 'cn' | 'all' = 'web'): Promise<LiveResult> {
  return request(`/api/references/live?query=${encodeURIComponent(query)}&limit=${limit}&scope=${scope}`)
}
export function refreshReferences(tid: string, query = '', limit = 40): Promise<RefreshResult> {
  return post<RefreshResult>(`/api/tasks/${tid}/references/refresh`, { query, limit })
}
/** 用户从「本次收到的资料」里选择性收藏：新建知识点或追加到已有知识点。 */
export function collectHit(hit: ExternalHit, knowledgeId = '', direction = '', name = ''): Promise<CollectResult> {
  return post<CollectResult>('/api/knowledge/collect',
    { hit, knowledge_id: knowledgeId, direction, name })
}
/** 读取某张导图生成时的完整对话（四段式各轮）。 */
export function taskConversation(tid: string): Promise<ConversationResult> {
  return request<ConversationResult>(`/api/tasks/${tid}/conversation`)
}

// ---- 知识库增删改查（页面「知识库管理」）----
export function knowledgeAdd(item: KnowledgeWrite): Promise<KnowledgeItem> {
  return post<KnowledgeItem>('/api/knowledge', item)
}
export function knowledgeUpdate(kid: string, item: Partial<KnowledgeWrite>): Promise<KnowledgeItem> {
  return patch<KnowledgeItem>(`/api/knowledge/${kid}`, item)
}
export function knowledgeDelete(kid: string): Promise<{ deleted: string }> {
  return del<{ deleted: string }>(`/api/knowledge/${kid}`)
}
export function referenceAdd(kid: string, ref: RefWrite): Promise<RefWrite> {
  return post<RefWrite>(`/api/knowledge/${kid}/references`, ref)
}
export function referenceUpdate(kid: string, url: string, ref: RefWrite): Promise<RefWrite> {
  // url 是旧链接定位用，new_url 才是改后的地址
  return patch<RefWrite>(`/api/knowledge/${kid}/references`,
    { ...ref, url, new_url: ref.url })
}
export function referenceDelete(kid: string, url: string): Promise<{ deleted: string }> {
  return del<{ deleted: string }>(`/api/knowledge/${kid}/references?url=${encodeURIComponent(url)}`)
}
export function directionAdd(d: { id: string; name: string; tech?: string; scene?: string }): Promise<Direction> {
  return post<Direction>('/api/directions', d)
}
export function directionUpdate(did: string, d: Record<string, string>): Promise<Direction> {
  return patch<Direction>(`/api/directions/${did}`, d)
}
export function directionDelete(did: string): Promise<{ deleted: string }> {
  return del<{ deleted: string }>(`/api/directions/${did}`)
}

// ---- AI 多轮对话 ----
export function chatSessions(): Promise<ChatSession[]> {
  return request<ChatSession[]>('/api/chat/sessions')
}
export function chatSessionCreate(taskId = '', title = ''): Promise<ChatSession> {
  return post<ChatSession>('/api/chat/sessions', { task_id: taskId, title })
}
export function chatSession(sid: string): Promise<ChatSession> {
  return request<ChatSession>(`/api/chat/sessions/${sid}`)
}
export function chatSend(sid: string, content: string, nodeId = '', deep = false,
                         taskId = ''): Promise<ChatReply> {
  return post<ChatReply>(`/api/chat/sessions/${sid}/message`,
    { content, node_id: nodeId, deep, task_id: taskId })
}
export function chatApply(sid: string, patchData: MindPatch, taskId = '',
                          nodeId = '', query = ''): Promise<ChatApplyResult> {
  return post<ChatApplyResult>(`/api/chat/sessions/${sid}/apply`,
    { patch: patchData, task_id: taskId, node_id: nodeId, query })
}
export function chatSessionDelete(sid: string): Promise<{ deleted: string }> {
  return del<{ deleted: string }>(`/api/chat/sessions/${sid}`)
}

// ---- 资料输入（对齐 genai-mindmap 的多模态输入与 importing 层）----
export interface UploadResult { path: string; filename: string; size: number; format: string }
export interface ImportExtra {
  source_format: string; format_label: string; warnings: string[]; dirty: boolean
}
export interface FormatsResult {
  formats: string[]; import_formats: Record<string, string>; max_upload_mb: number; hint: string
}

export function supportedFormats(): Promise<FormatsResult> {
  return request<FormatsResult>('/api/formats')
}
async function postFile<T>(url: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  const fd = new FormData()
  fd.append('file', file)
  for (const [k, v] of Object.entries(fields)) fd.append(k, v)
  return request<T>(url, { method: 'POST', body: fd })
}
export function uploadDocument(file: File): Promise<UploadResult> {
  return postFile<UploadResult>('/api/upload', file)
}
export function importDiagram(file: File, title = '', shape = 'mindmap'): Promise<TaskData & ImportExtra> {
  return postFile<TaskData & ImportExtra>('/api/import', file, { title, shape })
}
export function submitText(text: string, filename = '粘贴资料.md'): Promise<UploadResult> {
  return post<UploadResult>('/api/text', { text, filename })
}

// ---- 练习与掌握度 ----
export function practiceGenerate(kid: string): Promise<PracticeBank> {
  return post<PracticeBank>('/api/practice/generate', { knowledge_id: kid })
}
export function practiceCheck(kid: string, qid: string, answer: unknown): Promise<CheckResult> {
  return post<CheckResult>('/api/practice/check', { knowledge_id: kid, qid, answer })
}
export function masteryData(): Promise<MasteryData> {
  return request('/api/practice/mastery')
}

// ---- 评测 ----
export function taskReport(id: string): Promise<ReportData> {
  return request(`/api/tasks/${id}/report`)
}

// ---- 模型服务与三段式 AI 生成（复用 genai-mindmap 的生成范式）----
export function modelStatus(): Promise<ModelStatus> {
  return request<ModelStatus>('/api/model/status')
}
export function saveModelSettings(s: {
  mode?: string; base_url?: string; api_key?: string; model?: string; deep_model?: string
}): Promise<ModelStatus> {
  return post<ModelStatus>('/api/model/settings', s)
}
export function clearModelSettings(): Promise<ModelStatus> {
  return post<ModelStatus>('/api/model/settings/clear', {})
}
export function testModel(): Promise<{ ok: boolean; message?: string; reply?: string } & Partial<ModelStatus>> {
  return post('/api/model/test', {})
}
export function generatePrompt(body: AIGenerateBody): Promise<TaskData> {
  return post<TaskData>('/api/generate/prompt', body)
}
export function analyzeDocument(body: AIGenerateBody): Promise<TaskData> {
  return post<TaskData>('/api/generate/analyze', body)
}

/** SSE 版四段式生成：开始事件 + 逐阶段回调（对话节点），最后一帧返回完整任务。 */
export async function generateStream(body: AIGenerateBody,
                                     onStage: (s: StageEvent) => void,
                                     onStart?: (s: GenerateStartEvent) => void): Promise<TaskData> {
  const res = await fetch('/api/generate/stream', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  if (!res.body) throw new Error('当前浏览器不支持流式响应，请改用同步生成')
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result: TaskData | null = null
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let cut = buffer.indexOf('\n\n')
    while (cut >= 0) {
      const frame = buffer.slice(0, cut)
      buffer = buffer.slice(cut + 2)
      const event = /^event:\s*(\S+)/m.exec(frame)?.[1] ?? ''
      const data = frame.split('\n').filter(l => l.startsWith('data:'))
        .map(l => l.slice(5).trim()).join('\n')
      if (data) {
        const payload = JSON.parse(data)
        if (event === 'start') onStart?.(payload as GenerateStartEvent)
        else if (event === 'stage') onStage(payload as StageEvent)
        else if (event === 'error') throw new Error(payload.message ?? '生成失败')
        else if (event === 'done') result = payload as TaskData
      }
      cut = buffer.indexOf('\n\n')
    }
  }
  if (!result) throw new Error('生成流提前结束，未收到完整导图')
  return result
}
