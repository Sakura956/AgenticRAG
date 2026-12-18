<template>
  <div class="page">
    <!-- 顶部栏：品牌 + 导航 + 工作区切换 + 通知 + 用户信息 -->
    <AppHeader />

    <main class="page-main">
      <!-- 左侧：文件夹列表 -->
      <aside class="folder-panel">
        <div class="panel-header">
          <span class="panel-title">文件夹</span>
          <el-button link type="primary" size="small" @click="openCreateFolder">
            新建
          </el-button>
        </div>

        <ul class="folder-list">
          <li
            class="folder-item"
            :class="{ active: selectedFolder === null }"
            @click="selectFolder(null)"
          >
            <span class="folder-name">全部文档</span>
          </li>
          <li
            v-for="folder in folders"
            :key="folder.id"
            class="folder-item"
            :class="{ active: selectedFolder === folder.id }"
            @click="selectFolder(folder.id)"
          >
            <span class="folder-name" :title="folder.description ?? folder.name">
              {{ folder.name }}
            </span>
            <span v-if="canManageFolder" class="folder-actions" @click.stop>
              <el-button link type="primary" size="small" @click="openEditFolder(folder)">
                编辑
              </el-button>
              <el-button link type="danger" size="small" @click="handleDeleteFolder(folder)">
                删除
              </el-button>
            </span>
          </li>
        </ul>
      </aside>

      <!-- 右侧：文档列表 -->
      <section class="doc-panel">
        <!-- 重新上传用的隐藏文件选择器 -->
        <input
          ref="reuploadInput"
          type="file"
          accept=".pdf,.docx,.xlsx,.txt,.md"
          style="display: none"
          @change="handleReuploadFile"
        />

        <div class="toolbar">
          <div class="title-group">
            <h2 class="page-title">{{ currentFolderName }}</h2>
            <el-tag size="small" :type="isOrgWorkspace ? 'warning' : 'info'">
              {{ workspaceLabel }}
            </el-tag>
          </div>
          <el-upload
            :http-request="handleUpload"
            :show-file-list="false"
            accept=".pdf,.docx,.xlsx,.txt,.md"
            multiple
          >
            <el-button type="primary">上传到{{ isOrgWorkspace ? '组织' : '个人' }}知识库</el-button>
            <template #tip>
              <span class="upload-tip">支持 PDF / Word / Excel / Markdown / TXT</span>
            </template>
          </el-upload>
        </div>

        <el-table :data="documents" v-loading="loading" border>
          <el-table-column prop="filename" label="文件名" min-width="220" show-overflow-tooltip />
          <el-table-column label="格式" width="90">
            <template #default="{ row }">
              {{ row.file_ext.toUpperCase().replace('.', '') }}
            </template>
          </el-table-column>
          <el-table-column v-if="isOrgWorkspace" label="上传者" width="140">
            <template #default="{ row }">
              <span :title="row.uploader_email || ''">
                {{ row.uploader_nickname || row.uploader_email || `用户${row.user_id}` }}{{
                  row.user_id === auth.userId ? '（我）' : ''
                }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="110">
            <template #default="{ row }">{{ formatSize(row.file_size) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="120" align="center">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.parse_status)" size="small">
                {{ statusLabel(row.parse_status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="chunk_count" label="切片数" width="90" align="center" />
          <el-table-column label="上传时间" min-width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <template v-if="canManageDocument(row)">
                <el-button link type="primary" size="small" @click="triggerReupload(row)">
                  重新上传
                </el-button>
                <el-button link type="danger" size="small" @click="handleDeleteDocument(row)">
                  删除
                </el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </main>

    <!-- 新建 / 编辑文件夹对话框 -->
    <el-dialog
      v-model="dialogVisible"
      :title="editingId === null ? '新建文件夹' : '编辑文件夹'"
      width="460px"
    >
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="80px">
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" placeholder="请输入文件夹名称" />
        </el-form-item>
        <el-form-item label="描述" prop="description">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="描述将参与检索上下文注入（可留空）"
          />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleSubmitFolder">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import {
  ElMessage,
  ElMessageBox,
  type FormInstance,
  type FormRules,
  type UploadRequestOptions,
} from 'element-plus'

import AppHeader from '@/components/AppHeader.vue'
import {
  createFolder,
  deleteDocument,
  deleteFolder,
  listDocuments,
  listFolders,
  updateFolder,
  uploadDocument,
} from '@/api/kb'
import { useAuthStore } from '@/stores/auth'
import type { Folder } from '@/types/folder'
import type { DocumentItem, ParseStatus } from '@/types/document'

const auth = useAuthStore()

const folders = ref<Folder[]>([])
const documents = ref<DocumentItem[]>([])
const loading = ref(false)
const selectedFolder = ref<number | null>(null)
// 重新上传：隐藏文件选择器 + 目标文档
const reuploadInput = ref<HTMLInputElement>()
const reuploadTarget = ref<DocumentItem | null>(null)

// 文件夹对话框状态
const dialogVisible = ref(false)
const saving = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()
const form = reactive({ name: '', description: '' })

// 轮询定时器句柄
let pollTimer: number | undefined

const formRules: FormRules = {
  name: [{ required: true, message: '请输入文件夹名称', trigger: 'blur' }],
}

/** 当前选中文件夹名称 */
const currentFolderName = computed(() => {
  if (selectedFolder.value === null) return '全部文档'
  return folders.value.find((f) => f.id === selectedFolder.value)?.name ?? '文档'
})

/** 是否处于组织工作区 */
const isOrgWorkspace = computed(() => auth.currentOrgId !== null)

/** 当前工作区展示文案 */
const workspaceLabel = computed(() =>
  isOrgWorkspace.value ? `组织：${auth.currentOrganization?.name ?? ''}` : '个人知识库',
)

/** 文件夹管理权限：个人空间全部可管理；组织空间仅 owner 可改删 */
const canManageFolder = computed(() => !isOrgWorkspace.value || auth.isOrgOwner)

/** 文档管理权限：个人自身上传；组织为 owner 或上传者本人 */
function canManageDocument(doc: DocumentItem): boolean {
  if (!isOrgWorkspace.value) return true
  return auth.isOrgOwner || doc.user_id === auth.userId
}

/** 加载文件夹列表 */
async function loadFolders(): Promise<void> {
  const { data } = await listFolders()
  folders.value = data
}

/** 加载文档列表 */
async function loadDocuments(): Promise<void> {
  loading.value = true
  try {
    const { data } = await listDocuments(selectedFolder.value)
    documents.value = data
  } finally {
    loading.value = false
  }
}

/** 选中文件夹并刷新文档 */
async function selectFolder(folderId: number | null): Promise<void> {
  selectedFolder.value = folderId
  await loadDocuments()
}

/** 打开新建文件夹对话框 */
function openCreateFolder(): void {
  editingId.value = null
  form.name = ''
  form.description = ''
  dialogVisible.value = true
}

/** 打开编辑文件夹对话框 */
function openEditFolder(folder: Folder): void {
  editingId.value = folder.id
  form.name = folder.name
  form.description = folder.description ?? ''
  dialogVisible.value = true
}

/** 保存文件夹 */
async function handleSubmitFolder(): Promise<void> {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  saving.value = true
  try {
    const payload = {
      name: form.name,
      description: form.description.trim() || null,
    }
    if (editingId.value === null) {
      await createFolder(payload)
      ElMessage.success('创建成功')
    } else {
      await updateFolder(editingId.value, payload)
      ElMessage.success('保存成功')
    }
    dialogVisible.value = false
    await loadFolders()
  } finally {
    saving.value = false
  }
}

/** 删除文件夹 */
async function handleDeleteFolder(folder: Folder): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除文件夹「${folder.name}」吗？文件夹内的文档及向量会一并删除。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  await deleteFolder(folder.id)
  ElMessage.success('删除成功')
  if (selectedFolder.value === folder.id) {
    selectedFolder.value = null
  }
  await loadFolders()
  await loadDocuments()
}

/** 自定义上传：调用后端接口，成功后刷新文档列表 */
async function handleUpload(options: UploadRequestOptions): Promise<void> {
  const file = options.file as File
  try {
    const { data } = await uploadDocument(file, selectedFolder.value)
    ElMessage.success(`「${data.filename}」上传成功，正在后台入库`)
    // 立即刷新一次以显示 pending 状态（后续靠轮询推进状态）
    await loadDocuments()
    options.onSuccess(data)
  } catch {
    // 错误提示已由 axios 响应拦截器统一弹出，这里无需重复处理
  }
}

/** 删除文档（软删 + 后台清理向量） */
async function handleDeleteDocument(doc: DocumentItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除「${doc.filename}」吗？其向量与切片将一并清理。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  await deleteDocument(doc.id)
  ElMessage.success('删除成功')
  await loadDocuments()
}

/** 触发重新上传（选择同名文件后由后端替换旧文档） */
function triggerReupload(doc: DocumentItem): void {
  reuploadTarget.value = doc
  reuploadInput.value?.click()
}

/** 重新上传：上传同名文件，后端按同名自动软删旧文档并清理旧向量 */
async function handleReuploadFile(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // 允许重复选择同一文件
  if (!file || !reuploadTarget.value) return

  const folderId = reuploadTarget.value.folder_id
  try {
    const { data } = await uploadDocument(file, folderId)
    ElMessage.success(`「${data.filename}」已重新上传，正在后台替换旧文档`)
    await loadDocuments()
  } catch {
    // 错误提示由 axios 响应拦截器统一处理
  } finally {
    reuploadTarget.value = null
  }
}

/** 状态 → 标签文案 */
function statusLabel(status: ParseStatus): string {
  switch (status) {
    case 'pending':
      return '等待处理'
    case 'processing':
      return '处理中'
    case 'indexed':
      return '已入库'
    case 'failed':
      return '失败'
    default:
      return status
  }
}

/** 状态 → 标签颜色 */
function statusTagType(status: ParseStatus): 'info' | 'warning' | 'success' | 'danger' {
  switch (status) {
    case 'pending':
      return 'info'
    case 'processing':
      return 'warning'
    case 'indexed':
      return 'success'
    case 'failed':
      return 'danger'
    default:
      return 'info'
  }
}

/** 字节数 → 可读大小 */
function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** 时间格式化 */
function formatTime(value: string): string {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

// 切换工作区时清空选中文件夹并重新加载当前空间数据
watch(
  () => auth.currentOrgId,
  async () => {
    selectedFolder.value = null
    await loadFolders()
    await loadDocuments()
  },
)

onMounted(async () => {
  await auth.ensureContext()
  await loadFolders()
  await loadDocuments()
  // 轮询文档状态，直到 indexed / failed 或页面卸载
  pollTimer = window.setInterval(() => {
    if (documents.value.some((d) => d.parse_status === 'pending' || d.parse_status === 'processing')) {
      loadDocuments()
    }
  }, 3000)
})

onUnmounted(() => {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
  }
})
</script>

<style scoped>
.page {
  min-height: 100%;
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
}

.folder-panel {
  width: 260px;
  flex-shrink: 0;
  background-color: #fff;
  border-radius: 6px;
  padding: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  align-self: flex-start;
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

.folder-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.folder-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: 4px;
  cursor: pointer;
  color: #303133;
  font-size: 14px;
}

.folder-item:hover {
  background-color: #f5f7fa;
}

.folder-item.active {
  background-color: #ecf5ff;
  color: #409eff;
}

.folder-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.folder-actions {
  display: none;
}

.folder-item:hover .folder-actions {
  display: inline-flex;
}

.doc-panel {
  flex: 1;
  background-color: #fff;
  border-radius: 6px;
  padding: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  min-width: 0;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.page-title {
  margin: 0;
  font-size: 18px;
}

.title-group {
  display: flex;
  align-items: center;
  gap: 10px;
}

.upload-tip {
  margin-left: 12px;
  color: #909399;
  font-size: 12px;
}
</style>