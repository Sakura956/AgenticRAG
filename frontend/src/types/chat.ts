/** 消息角色：human / ai / system */
export type MessageRole = 'human' | 'ai' | 'system'

/** 知识库检索范围：个人 / 组织 / 个人+组织 */
export type KbScope = 'personal' | 'org' | 'both'

/** 落库的来源快照：编号字符串 → 精简来源（历史消息用） */
export type SourceSnapshot = Record<string, Omit<Source, 'index'>>

/** 聊天消息（后端返回） */
export interface ChatMessage {
  id: number
  conversation_id: number
  role: MessageRole
  content: string
  /** 流式过程中是 Source[]，从后端重新加载历史时是 SourceSnapshot */
  sources: Source[] | SourceSnapshot | null
  created_at: string
}

/** 来源类型：知识库命中 / 联网兜底 */
export type SourceType = 'kb' | 'web'

/** 单条引用溯源（RAG 检索命中 / 联网兜底结果） */
export interface Source {
  index: number
  source_type?: SourceType
  document_id?: number | null
  filename: string
  chunk_index?: number | null
  excerpt: string
  score?: number | null
  url?: string | null
  /** 来源范围：个人知识库 / 组织知识库 */
  scope?: 'personal' | 'org'
  org_id?: number | null
}

/** 模型来源 */
export type ModelSource = 'personal' | 'org' | 'system_default'

/** 对话返回 / SSE done 中的额度摘要 */
export interface QuotaSnapshot {
  daily_remaining: number | null
  monthly_remaining: number | null
  total_remaining: number | null
  blocked: boolean
}

/** 对话返回体 */
export interface ChatReply {
  conversation_id: number
  reply: string
  sources: Source[] | null
  model_source?: ModelSource | null
  quota?: QuotaSnapshot | null
}

/** SSE 事件类型 */
export type StreamEventType = 'status' | 'sources' | 'token' | 'done' | 'error' | 'heartbeat'

/** SSE 事件数据（按 type 取不同字段） */
export interface StreamEventData {
  stage?: string
  count?: number
  sources?: Source[]
  text?: string
  conversation_id?: number
  usage?: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number } | null
  model_source?: ModelSource | null
  quota?: QuotaSnapshot | null
  message?: string
}

/** SSE 事件 */
export interface StreamEvent {
  type: StreamEventType
  data: StreamEventData
}
