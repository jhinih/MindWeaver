export interface Reference {
  title: string; url: string; type: string; nodes?: string[]
  origin?: string; source?: string; source_label?: string
  channel?: string; search_engine?: string; site_name?: string
  model?: string; generated_at?: string; reason?: string; score?: number
  collected_at?: string; snippet?: string
  relevance?: number; match?: string; branch?: string; query?: string; knowledge?: string
  domestic?: boolean; region?: string
}

export interface SourceRef {
  file?: string
  position?: number
  page?: number | null
  snippet?: string
}

export interface MindNode {
  id: string
  label: string
  level: number
  children: MindNode[]
  source_ref: SourceRef
  refs?: Reference[]
  knowledge?: string[]
  note?: string
}

export interface LayoutNode {
  id: string
  label: string
  level: number
  x: number
  y: number
  width: number
  height: number
  parent: string | null
  ref_count?: number
  knowledge_count?: number
}

export interface Edge { from: string; to: string }

export interface Metrics {
  shape?: string
  node_count: number
  edge_count: number
  overlap_pairs: number
  overlap_rate: number
  crossing_edges: number
  geometric_crossings?: number
  depth_deviation: number
  canvas_utilization: number
  reference_node_count?: number
  reference_coverage?: number
  knowledge_node_count?: number
  knowledge_coverage?: number
}

export interface KnowledgeHit { node: string; label?: string; knowledge: string; name: string; score: number }

export interface StageEvent {
  event: string; stage: string; detail: string; index?: number; elapsed?: number
}
export interface GenerateStartEvent {
  event: string; topic: string; shape: string; deep: boolean; detail: boolean
  has_material: boolean; stages: string[]
}
export interface ConversationTurn {
  role: 'user' | 'assistant'; stage: string; content: string; elapsed: number
}
export interface GenerationInfo {
  mode: string; topic: string; shape: string; deep: boolean
  stages: Array<{ stage: string; detail: string; elapsed: number }>
  conversation?: ConversationTurn[]
  elapsed: number; model: string; full_text: boolean; material_chars: number
  threshold: number; quoted_nodes: number; node_count: number; quote_coverage: number
  config: Record<string, unknown>
  reference_mode?: string; external?: ExternalInfo
}

// ---- 网页搜索得到的实时参考链接 ----
export interface SourceDiagnostic {
  source: string; label: string; status: string; count: number
  elapsed: number; error: string; query?: string; branch?: string
}
export interface ExternalHit {
  rank: number; title: string; url: string; snippet: string
  source: string; source_label: string; type: string; score: number
  kind?: 'web' | 'academic'; channel?: string
  search_engine?: string; site_name?: string
  domestic?: boolean; region?: string
  branch?: string; query?: string; node_id?: string; targeted?: boolean
}
export interface ExternalInfo {
  mode: string; attached: number; queries: string[]; diagnostics: SourceDiagnostic[]
  candidates_raw: number; after_gate: number; reason?: string
  model?: string; generated_at?: string; sources?: string[]; elapsed?: number
  model_attached?: number; auto_attached?: number; returned?: number
  coverage_attached?: number; covered_nodes?: number; node_count?: number
  coverage?: number; refs_per_node?: number; batches?: number
  targeted_attached?: number; targeted_queries?: Array<{ node: string; label: string; query: string; returned: number }>
  relevance_gate?: number; avg_relevance?: number; rejected?: Record<string, number>
  query_pairs?: Array<{ query: string; branch: string }>
  hits?: ExternalHit[]
  domestic_priority?: boolean; domestic_sources?: string[]
  domestic_quota?: number; domestic_hits?: number
  domestic_attached?: number; domestic_ratio?: number
}
export interface LiveResult {
  query: string; hits: ExternalHit[]; diagnostics: SourceDiagnostic[]
  limit: number; candidates_raw: number; after_gate: number; returned: number
  sources: string[]; channel?: string; web_sources?: string[]
  scope?: string; domestic_priority?: boolean; domestic_sources?: string[]
  domestic_count?: number; domestic_raw?: number; domestic_ratio?: number
  knowledge_base_separate?: boolean
}
export interface RefreshResult {
  total: number; attached: number; mode: string; topic: string
  references: Reference[]; external: ExternalInfo
  structure: MindNode; layout: TaskData['layout']; metrics: TaskData['metrics']
}
export interface ModelStatus {
  configured: boolean; online: boolean; mode: string; base_url: string
  model: string; deep_model: string; api_key_masked: string; source: string
  env_names: string[]; hint: string
}
export interface AIGenerateBody {
  prompt?: string; topic?: string; text?: string; path?: string
  shape?: string; deep?: boolean; detail?: boolean; params?: Record<string, unknown>
}

export interface TaskSummary {
  id: string; source: string; created_at: number
}

export interface TaskData {
  id: string
  source: string
  params: Record<string, unknown>
  structure: MindNode
  layout: { nodes: LayoutNode[]; edges: Edge[]; metrics: Metrics }
  metrics: Metrics
  merge_log: Array<{ kept: string; removed: string; label: string; score: number }>
  references?: Reference[]
  knowledge_hits?: KnowledgeHit[]
  generation?: GenerationInfo
  chat_session_id?: string
}
export interface ConversationResult {
  task_id: string; topic: string; conversation: ConversationTurn[]
  stages: Array<{ stage: string; detail: string; elapsed: number }>
  chat_session_id: string
}

export interface ReferenceItem {
  title: string; url: string; type: string; knowledge?: string[]; directions?: string[]
  origin?: string; source?: string; source_label?: string
  collected_at?: string; reason?: string; score?: number; snippet?: string
}
export interface Project { name: string; url: string; stack: string; borrow: string[]; knowledge: string[] }
export interface Direction { id: string; name: string; tech: string; scene: string; count: number }
export interface KnowledgeItem {
  id: string; name: string; direction: string; summary: string; key_tech: string[]
  difficulty: number; prerequisites: string[]; related: string[]
  references: ReferenceItem[]; projects: string[]
  direction_name?: string; related_items?: KnowledgeItem[]; reference_projects?: Project[]
  origin?: string; collected_at?: string
}
export interface CollectResult { mode: 'new' | 'existing'; knowledge: KnowledgeItem; reference: ReferenceItem }
export interface AnswerHit {
  id: string; name: string; score: number; direction: string; direction_name: string
  evidence: string; key_tech: string[]; references: ReferenceItem[]; projects: string[]
}
export interface AnswerData { question: string; offline: boolean; strategy: string; hits: AnswerHit[] }
export interface Question {
  qid: string; type: 'single' | 'short'; question: string; options?: string[]
  answer_index?: number; keywords?: string[]; reference_answer?: string
  evidence: string; explanation?: string; references: ReferenceItem[]
}
export interface PracticeBank { knowledge: string; name: string; direction: string; offline: boolean; questions: Question[] }
export interface MasteryItem { knowledge_id: string; attempts: number; correct: number; mastery: number; status: string }
export interface MasteryStats { practiced: number; total_knowledge: number; coverage: number; mastered: number; average_mastery: number; per_direction: Record<string, number> }
export interface MasteryData { items: MasteryItem[]; stats: MasteryStats }
export interface CheckResult {
  qid: string; correct: boolean; answer: string; references: ReferenceItem[]; mastery: MasteryItem
  explanation?: string; evidence?: string; keywords?: string[]; keywords_hit?: string[]
  knowledge?: string; name?: string; type?: string
}

// ---- 知识库增删改查 ----
export interface KnowledgeWrite {
  id?: string; name: string; summary: string; direction: string; difficulty: number
  key_tech?: string[]; prerequisites?: string[]; related?: string[]
  references?: ReferenceItem[]; projects?: string[]
}
export interface RefWrite { title: string; url: string; type: string }

// ---- AI 多轮对话 ----
export interface PatchOperation {
  op: 'add' | 'update' | 'delete'; parent?: string; id?: string; label?: string; note?: string
}
export interface MindPatch { operations: PatchOperation[] }
export interface ChatMessage {
  id: string; session_id: string; role: 'user' | 'assistant'; content: string
  node_id: string; patch: MindPatch | null; created_at: number
}
export interface ChatSession {
  id: string; task_id: string; title: string; created_at: number; updated_at: number
  messages?: ChatMessage[]; n?: number
}
export interface ChatContext {
  task_id: string; shape: string; node_id: string; node_label: string
  node_material: string; outline_nodes: number; history_turns: number; model: string
  rebound?: boolean
  live_hits?: number; live_domestic?: number; live_queries?: string[]
  live_material?: string; web_primary?: boolean
}
export interface ChatReply {
  session_id: string; message: ChatMessage; reply: string; patch: MindPatch | null
  context: ChatContext
}
export interface PatchWebSearch {
  channel: string; searched_nodes: number; attached: number
  covered_nodes: number; node_count: number; coverage: number
  web_refs: number; kb_refs: number; web_ratio: number; kb_ratio: number
  domestic_attached: number; domestic_priority: boolean
  queries: { node: string; label: string; query: string; returned: number }[]
}
export interface ChatApplyResult {
  id: string; structure: MindNode; layout: TaskData['layout']; metrics: TaskData['metrics']
  references: Reference[]; applied: number; skipped: string[]
  added_ids?: string[]; anchor?: string; fixes?: string[]; web_search?: PatchWebSearch | null
}
export interface Dimension { name: string; score: number; weight: number; evidence: string; action: string }
export interface ReportData { task_id: string; source: string; shape: string; total: number; dimensions: Dimension[]; focus: { name: string; action: string }; capabilities: string[] }
