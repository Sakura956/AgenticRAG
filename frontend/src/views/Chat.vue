<template>
  <div class="page">
    <!-- 顶部栏 -->
    <header class="page-header">
      <div class="brand">Agentic RAG 知识库平台</div>
      <nav class="nav">
        <router-link class="nav-link" :to="{ name: 'kb' }">知识库</router-link>
        <router-link class="nav-link" :to="{ name: 'chat' }">对话</router-link>
        <router-link class="nav-link" :to="{ name: 'model-configs' }">模型配置</router-link>
      </nav>
      <div class="header-right">
        <span class="email">{{ auth.email }}</span>
        <el-button link type="danger" @click="handleLogout">退出登录</el-button>
      </div>
    </header>

    <main class="page-main">
      <!-- 左侧：会话列表 -->
      <aside class="conv-panel">
        <div class="panel-header">
          <span class="panel-title">会话</span>
          <el-button link type="primary" size="small" @click="newConversation">新建会话</el-button>
        </div>
        <ul class="conv-list">
          <li
            v-for="conv in conversations"
            :key="conv.id"
            class="conv-item"
            :class="{ active: activeId === conv.id }"
            @click="selectConversation(conv.id)"
          >
            <span class="conv-title" :title="conv.title">{{ conv.title }}</span>
            <el-button
              class="conv-delete"
              link
              type="danger"
              size="small"
              @click.stop="handleDeleteConversation(conv)"
            >
              删除
            </el-button>
          </li>
        </ul>
      </aside>

      <!-- 右侧：聊天区 -->
      <section class="chat-panel">
        <div class="message-list" ref="messageList" @click="handleSourceClick">
          <el-empty v-if="messages.length === 0" description="开始新的对话吧" />
          <div
            v-for="msg in messages"
            :key="msg.id"
            class="message"
            :class="msg.role === 'human' ? 'message-human' : 'message-ai'"
          >
            <div class="message-body">
              <div
                v-if="msg.role === 'ai'"
                class="bubble markdown-body"
                :class="{ sending: msg.id === streamingId && !msg.content }"
                v-html="renderAiContent(msg)"
              ></div>
              <div v-else class="bubble">{{ msg.content }}</div>

              <!-- 每个回答各自的引用来源，点击正文 [n] 可定位到这里 -->
              <div v-if="sourceList(msg).length" class="sources-panel">
                <div class="sources-title">引用来源</div>
                <ol class="sources-list">
                  <li
                    v-for="s in sourceList(msg)"
                    :key="s.index"
                    class="source-item"
                    :data-source-index="s.index"
                  >
                    <span class="source-index">[{{ s.index }}]</span>
                    <el-tag
                      v-if="s.source_type === 'web'"
                      class="source-tag"
                      size="small"
                      type="success"
                    >
                      网络
                    </el-tag>
                    <a
                      v-if="s.source_type === 'web' && s.url"
                      class="source-name source-link"
                      :href="s.url"
                      target="_blank"
                      rel="noopener"
                    >
                      {{ s.filename }}
                    </a>
                    <span v-else class="source-name">
                      {{ s.filename }}<template v-if="s.chunk_index != null"> #{{ s.chunk_index }}</template>
                    </span>
                    <p class="source-excerpt">{{ s.excerpt }}</p>
                  </li>
                </ol>
              </div>
            </div>
          </div>
        </div>

        <!-- 检索能力开关：知识库检索范围 + 联网兜底 -->
        <div class="kb-bar">
          <el-select
            v-model="folderId"
            class="folder-select"
            clearable
            placeholder="全部知识库"
            :disabled="!useKb"
          >
            <el-option
              v-for="folder in folders"
              :key="folder.id"
              :label="folder.name"
              :value="folder.id"
            />
          </el-select>
          <el-switch v-model="useKb" active-text="知识库检索" />
          <el-tooltip content="知识库无相关结果时联网搜索（需配置 Tavily Key）" placement="top">
            <el-switch
              v-model="useWeb"
              active-text="联网兜底"
              :disabled="!useKb"
            />
          </el-tooltip>
        </div>

        <div class="input-bar">
          <el-input
            v-model="input"
            type="textarea"
            :rows="3"
            resize="none"
            placeholder="输入消息，Enter 发送，Shift+Enter 换行"
            @keydown.enter.exact.prevent="handleSend"
          />
          <el-button type="primary" :loading="sending" @click="handleSend">发送</el-button>
        </div>
      </section>
    </main>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'

import { deleteConversation, listConversations, listMessages, streamChat } from '@/api/chat'
import { listFolders } from '@/api/kb'
import { useAuthStore } from '@/stores/auth'
import { renderMarkdown } from '@/utils/markdown'
import type { Conversation } from '@/types/conversation'
import type { ChatMessage, Source, SourceSnapshot } from '@/types/chat'
import type { Folder } from '@/types/folder'

const router = useRouter()
const auth = useAuthStore()

const conversations = ref<Conversation[]>([])
const messages = ref<ChatMessage[]>([])
const folders = ref<Folder[]>([])
const activeId = ref<number | null>(null)
const folderId = ref<number | null>(null)
const input = ref('')
const sending = ref(false)
const useKb = ref(true)
const useWeb = ref(false)
/** 当前正在流式输出的占位消息 id（只有它才显示「正在思考」） */
const streamingId = ref<number | null>(null)
const statusHint = ref('正在思考…')
const messageList = ref<HTMLElement>()

/** 加载会话列表 */
async function loadConversations(): Promise<void> {
  const { data } = await listConversations()
  conversations.value = data
}

/** 加载知识库文件夹，供检索范围选择 */
async function loadFolders(): Promise<void> {
  try {
    const { data } = await listFolders()
    folders.value = data
  } catch {
    // 文件夹加载失败不阻塞聊天，下方选择器保持「全部知识库」
  }
}

/** 加载某会话的消息并滚动到底部 */
async function loadMessages(conversationId: number): Promise<void> {
  const { data } = await listMessages(conversationId)
  messages.value = data
  await scrollToBottom()
}

/** 选中会话 */
async function selectConversation(id: number): Promise<void> {
  activeId.value = id
  streamingId.value = null
  await loadMessages(id)
}

/** 新建会话（清空当前，等待首条消息自动建会话） */
function newConversation(): void {
  activeId.value = null
  streamingId.value = null
  messages.value = []
}

/**
 * 取一条消息的来源列表。
 * 流式期间是 Source[]；历史消息从后端加载时是 { "1": {...}, "2": {...} } 快照。
 */
function sourceList(msg: ChatMessage): Source[] {
  const raw = msg.sources
  if (!raw) return []
  if (Array.isArray(raw)) {
    return [...raw].sort((a, b) => a.index - b.index)
  }
  return Object.entries(raw as SourceSnapshot)
    .map(([index, source]) => ({ ...source, index: Number(index) }))
    .filter((source) => Number.isFinite(source.index))
    .sort((a, b) => a.index - b.index)
}

/** 渲染回答正文（流式占位时显示状态提示） */
function renderAiContent(msg: ChatMessage): string {
  const text = msg.content || (msg.id === streamingId.value ? statusHint.value : '')
  return renderMarkdown(text)
}

/** 点击正文中的 [n] 引用：滚动并高亮同一条消息里的来源项 */
function handleSourceClick(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  const link = target?.closest<HTMLElement>('.citation-ref')
  if (!link) return
  event.preventDefault()

  const index = link.dataset.sourceIndex
  const messageEl = link.closest('.message')
  if (!index || !messageEl) return

  const sourceEl = messageEl.querySelector<HTMLElement>(
    `.source-item[data-source-index="${index}"]`,
  )
  if (!sourceEl) return

  sourceEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  sourceEl.classList.add('source-active')
  window.setTimeout(() => sourceEl.classList.remove('source-active'), 1600)
}

/** 删除会话 */
async function handleDeleteConversation(conv: Conversation): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除会话「${conv.title}」吗？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  await deleteConversation(conv.id)
  ElMessage.success('删除成功')
  if (activeId.value === conv.id) {
    newConversation()
  }
  await loadConversations()
}

/** 发送消息（SSE 流式：本地先占位，token 逐字追加，sources 到达即渲染） */
async function handleSend(): Promise<void> {
  const text = input.value.trim()
  if (!text || sending.value) return

  sending.value = true
  input.value = ''
  statusHint.value = '正在思考…'

  // 本地先追加用户消息 + 空的助手占位消息，实现即时反馈与逐字渲染
  const tempId = -Date.now()
  messages.value.push({
    id: tempId - 1,
    conversation_id: activeId.value ?? 0,
    role: 'human',
    content: text,
    sources: null,
    created_at: new Date().toISOString(),
  })
  messages.value.push({
    id: tempId,
    conversation_id: activeId.value ?? 0,
    role: 'ai',
    content: '',
    sources: null,
    created_at: new Date().toISOString(),
  })
  // 取响应式代理引用，逐字追加才能触发视图更新
  const aiMessage = messages.value[messages.value.length - 1]
  streamingId.value = tempId
  await scrollToBottom()

  let conversationId = activeId.value
  try {
    for await (const event of streamChat(
      activeId.value,
      text,
      useKb.value,
      folderId.value,
      useWeb.value,
    )) {
      if (event.type === 'status') {
        if (event.data.stage === 'retrieving') statusHint.value = '正在检索知识库…'
        else if (event.data.stage === 'web_searching') statusHint.value = '知识库无相关依据，正在联网搜索…'
        else if (event.data.stage === 'reading') statusHint.value = `正在阅读 ${event.data.count ?? 0} 个来源…`
        else if (event.data.stage === 'generating') statusHint.value = '正在生成回答…'
      } else if (event.type === 'sources') {
        // 引用锚点先于答案到达，直接挂到本条回答上
        aiMessage.sources = event.data.sources ?? []
      } else if (event.type === 'token') {
        aiMessage.content += event.data.text ?? ''
        await scrollToBottom()
      } else if (event.type === 'done') {
        conversationId = event.data.conversation_id ?? conversationId
      } else if (event.type === 'error') {
        ElMessage.error(event.data.message ?? '流式生成失败')
      }
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '流式生成失败')
  } finally {
    sending.value = false
    streamingId.value = null
    // 流结束后用后端落库结果刷新，保证本地与后端一致（含会话自动创建后的 id）
    if (conversationId !== null) {
      activeId.value = conversationId
      await loadMessages(conversationId)
      await loadConversations()
    }
  }
}

/** 滚动消息列表到底部 */
async function scrollToBottom(): Promise<void> {
  await nextTick()
  if (messageList.value) {
    messageList.value.scrollTop = messageList.value.scrollHeight
  }
}

/** 退出登录 */
function handleLogout(): void {
  auth.logout()
  router.push({ name: 'login' })
}

onMounted(async () => {
  await Promise.all([loadConversations(), loadFolders()])
})
</script>

<style scoped>
.page {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 24px;
  background-color: #fff;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  flex-shrink: 0;
}

.brand {
  font-size: 16px;
  font-weight: 600;
}

.nav {
  display: flex;
  gap: 20px;
  margin-left: 40px;
  flex: 1;
}

.nav-link {
  color: #606266;
  text-decoration: none;
  font-size: 14px;
  padding: 4px 0;
}

.nav-link.router-link-active {
  color: #409eff;
  font-weight: 600;
  border-bottom: 2px solid #409eff;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.email {
  color: #606266;
  font-size: 14px;
}

.page-main {
  flex: 1;
  display: flex;
  gap: 16px;
  padding: 24px;
  min-height: 0;
}

.conv-panel {
  width: 240px;
  flex-shrink: 0;
  background-color: #fff;
  border-radius: 6px;
  padding: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.panel-title {
  font-size: 15px;
  font-weight: 600;
}

.conv-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  flex: 1;
}

.conv-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 4px;
  cursor: pointer;
  color: #303133;
  font-size: 14px;
}

.conv-item:hover {
  background-color: #f5f7fa;
}

.conv-item.active {
  background-color: #ecf5ff;
  color: #409eff;
}

.conv-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.conv-delete {
  opacity: 0;
}

.conv-item:hover .conv-delete {
  opacity: 1;
}

.chat-panel {
  flex: 1;
  background-color: #fff;
  border-radius: 6px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
}

.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.message {
  display: flex;
}

.message-human {
  justify-content: flex-end;
}

.message-ai {
  justify-content: flex-start;
}

.message-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-width: 70%;
  min-width: 0;
}

.message-human .message-body {
  align-items: flex-end;
}

.bubble {
  max-width: 100%;
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

/* Markdown 渲染后换行由标签负责，避免 pre-wrap 造成多余空行 */
.markdown-body {
  white-space: normal;
}

.markdown-body :deep(p) {
  margin: 0 0 8px;
}

.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  margin: 0 0 8px;
  padding-left: 20px;
}

.markdown-body :deep(li) {
  margin: 2px 0;
}

.markdown-body :deep(pre) {
  margin: 8px 0;
  padding: 10px 12px;
  border-radius: 6px;
  overflow-x: auto;
}

.markdown-body :deep(pre code) {
  padding: 0;
  background: transparent;
}

.markdown-body :deep(code) {
  padding: 1px 5px;
  border-radius: 3px;
  background-color: #e8eaed;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 13px;
}

.markdown-body :deep(blockquote) {
  margin: 8px 0;
  padding-left: 12px;
  border-left: 3px solid #dcdfe6;
  color: #606266;
}

.markdown-body :deep(table) {
  margin: 8px 0;
  border-collapse: collapse;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  padding: 4px 8px;
  border: 1px solid #dcdfe6;
}

.markdown-body :deep(a.citation-ref) {
  padding: 0 1px;
  color: #409eff;
  font-weight: 600;
  text-decoration: none;
}

.markdown-body :deep(a.citation-ref:hover) {
  text-decoration: underline;
}

.message-human .bubble {
  background-color: #409eff;
  color: #fff;
}

.message-ai .bubble {
  background-color: #f0f2f5;
  color: #303133;
}

.bubble.sending {
  color: #909399;
}

.sources-panel {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background-color: #fafafa;
  max-height: 200px;
  overflow-y: auto;
}

.sources-title {
  font-size: 13px;
  font-weight: 600;
  color: #606266;
  margin-bottom: 8px;
}

.sources-list {
  margin: 0;
  padding-left: 18px;
}

.source-item {
  margin-bottom: 8px;
  padding: 2px 4px;
  border-radius: 4px;
  font-size: 13px;
  transition: background-color 0.2s, box-shadow 0.2s;
}

.source-item:last-child {
  margin-bottom: 0;
}

.source-item.source-active {
  background-color: #ecf5ff;
  box-shadow: 0 0 0 2px #b3d8ff;
}

.source-index {
  color: #409eff;
  margin-right: 6px;
}

.source-name {
  color: #303133;
  font-weight: 500;
}

.source-tag {
  margin-right: 6px;
}

.source-link {
  color: #409eff;
  text-decoration: none;
}

.source-link:hover {
  text-decoration: underline;
}

.source-excerpt {
  margin: 2px 0 0;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

.kb-bar {
  padding: 8px 16px;
  border-top: 1px solid #ebeef5;
  display: flex;
  align-items: center;
  gap: 24px;
}

.folder-select {
  width: 180px;
}

.input-bar {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  padding: 16px;
  border-top: 1px solid #ebeef5;
}

.input-bar .el-textarea {
  flex: 1;
}
</style>