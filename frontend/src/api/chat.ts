import http from './http'
import { useAuthStore } from '@/stores/auth'
import type { Conversation } from '@/types/conversation'
import type {
  ChatMessage,
  ChatReply,
  KbScope,
  StreamEvent,
  StreamEventData,
  StreamEventType,
} from '@/types/chat'

// 与 http.ts 保持一致的后端基础地址
const baseURL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

/** 会话列表 */
export function listConversations() {
  return http.get<Conversation[]>('/conversations')
}

/** 创建会话（title 可空） */
export function createConversation(title?: string | null) {
  return http.post<Conversation>('/conversations', { title: title ?? null })
}

/** 删除会话 */
export function deleteConversation(id: number) {
  return http.delete<void>(`/conversations/${id}`)
}

/** 查询会话消息 */
export function listMessages(conversationId: number) {
  return http.get<ChatMessage[]>(`/conversations/${conversationId}/messages`)
}

/** 发送对话（非流式；保留给不使用流式渲染的调用方） */
export function sendMessage(
  conversationId: number | null,
  message: string,
  useKb = false,
  folderId: number | null = null,
  useWeb = false,
  kbScope: KbScope = 'personal',
  orgId: number | null = null,
) {
  return http.post<ChatReply>('/chat', {
    conversation_id: conversationId,
    message,
    use_kb: useKb,
    use_web: useWeb,
    folder_id: folderId,
    kb_scope: kbScope,
    org_id: orgId,
  })
}

/** 解析一个 SSE 事件块（event: xxx + data: {...}） */
function parseSseBlock(block: string): StreamEvent | null {
  let type = 'message'
  const dataLines: string[] = []
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('event:')) {
      type = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).replace(/^ /, ''))
    }
  }
  if (dataLines.length === 0) return null
  try {
    const data = JSON.parse(dataLines.join('\n')) as StreamEventData
    return { type: type as StreamEventType, data }
  } catch {
    return null
  }
}

/**
 * 流式对话：用 fetch + ReadableStream 手动解析 SSE。
 * 流式接口是 POST 且需带 Authorization 头，EventSource 不支持，故必须用 fetch。
 */
export async function* streamChat(
  conversationId: number | null,
  message: string,
  useKb = false,
  folderId: number | null = null,
  useWeb = false,
  kbScope: KbScope = 'personal',
  orgId: number | null = null,
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const auth = useAuthStore()
  const resp = await fetch(`${baseURL}/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(auth.token ? { Authorization: `Bearer ${auth.token}` } : {}),
    },
    body: JSON.stringify({
      conversation_id: conversationId,
      message,
      use_kb: useKb,
      use_web: useWeb,
      folder_id: folderId,
      kb_scope: kbScope,
      org_id: orgId,
    }),
    signal,
  })

  if (!resp.ok || !resp.body) {
    if (resp.status === 401) {
      auth.logout()
    }
    let detail = '流式请求失败'
    try {
      const payload = (await resp.json()) as { detail?: unknown }
      if (typeof payload.detail === 'string') detail = payload.detail
    } catch {
      // 非 JSON 错误体，忽略
    }
    throw new Error(detail)
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    // 兼容 \r\n 换行
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')

    let sep = buffer.indexOf('\n\n')
    while (sep !== -1) {
      const block = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      const event = parseSseBlock(block)
      if (event) yield event
      sep = buffer.indexOf('\n\n')
    }
  }

  const tail = buffer.trim()
  if (tail) {
    const event = parseSseBlock(tail)
    if (event) yield event
  }
}
