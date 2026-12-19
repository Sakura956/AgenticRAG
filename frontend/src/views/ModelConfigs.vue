<template>
  <div class="page">
    <!-- 顶部栏 -->
    <AppHeader />

    <main class="page-main">
      <DefaultModelQuotaCard ref="quotaCardRef" @create="openCreate" />

      <div class="toolbar">
        <div class="title-group">
          <h2 class="page-title">模型配置</h2>
          <el-tag size="small" :type="auth.currentOrgId !== null ? 'warning' : 'info'">
            {{ workspaceLabel }}
          </el-tag>
          <el-tag v-if="auth.currentOrgId !== null && !canWrite" size="small" type="info">
            只读
          </el-tag>
        </div>
        <el-button v-if="canWrite" type="primary" @click="openCreate">新建配置</el-button>
      </div>

      <!-- 配置列表 -->
      <el-table :data="configs" v-loading="loading" border>
        <el-table-column prop="label" label="名称" min-width="120" />
        <el-table-column prop="base_url" label="接口地址" min-width="200" show-overflow-tooltip />
        <el-table-column prop="model_name" label="Chat 模型" min-width="140" />
        <el-table-column prop="embedding_model_name" label="Embedding 模型" min-width="140">
          <template #default="{ row }">
            {{ row.embedding_model_name ?? '—' }}
          </template>
        </el-table-column>
        <el-table-column label="API Key" min-width="140">
          <template #default="{ row }">
            <code class="masked-key">{{ row.api_key_masked }}</code>
          </template>
        </el-table-column>
        <el-table-column label="默认" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.is_default" type="success" size="small">默认</el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="canWrite" label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!row.is_default"
              link
              type="primary"
              size="small"
              @click="handleSetDefault(row)"
            >
              设为默认
            </el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </main>

    <!-- 新建 / 编辑对话框 -->
    <el-dialog
      v-model="dialogVisible"
      :title="mode === 'create' ? '新建模型配置' : '编辑模型配置'"
      width="520px"
    >
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="140px">
        <el-form-item label="配置名称" prop="label">
          <el-input v-model="form.label" placeholder="例如：默认 OpenAI" />
        </el-form-item>
        <el-form-item label="接口地址" prop="base_url">
          <el-input v-model="form.base_url" placeholder="例如：https://api.openai.com/v1" />
        </el-form-item>
        <el-form-item label="API Key" prop="api_key">
          <el-input
            v-model="form.api_key"
            type="password"
            show-password
            :placeholder="mode === 'create' ? '请输入 API Key' : '留空表示不修改'"
          />
        </el-form-item>
        <el-form-item label="Chat 模型名" prop="model_name">
          <el-input v-model="form.model_name" placeholder="例如：gpt-4o-mini" />
        </el-form-item>
        <el-form-item label="Embedding 模型" prop="embedding_model_name">
          <el-input v-model="form.embedding_model_name" placeholder="例如：text-embedding-3-small（可留空）" />
        </el-form-item>
        <el-form-item label="Embedding 接口" prop="embedding_base_url">
          <el-input v-model="form.embedding_base_url" placeholder="可留空，默认复用上方接口地址" />
        </el-form-item>
        <el-form-item label="Embedding Key" prop="embedding_api_key">
          <el-input
            v-model="form.embedding_api_key"
            type="password"
            show-password
            :placeholder="mode === 'create' ? '可留空，默认复用上方 API Key' : '留空表示不修改'"
          />
        </el-form-item>
        <el-form-item v-if="mode === 'create'" label="设为默认">
          <el-switch v-model="form.is_default" />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleSubmit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'

import AppHeader from '@/components/AppHeader.vue'
import DefaultModelQuotaCard from '@/components/DefaultModelQuotaCard.vue'
import {
  createModelConfig,
  deleteModelConfig,
  listModelConfigs,
  updateModelConfig,
} from '@/api/modelConfigs'
import { useAuthStore } from '@/stores/auth'
import type { ModelConfig, ModelConfigUpdate } from '@/types/modelConfig'

const auth = useAuthStore()

/** 当前工作区展示文案 */
const workspaceLabel = computed(() =>
  auth.currentOrgId !== null
    ? `组织：${auth.currentOrganization?.name ?? ''}`
    : '个人配置',
)

/** 组织配置仅 owner 可写，成员只读 */
const canWrite = computed(() => auth.currentOrgId === null || auth.isOrgOwner)

const quotaCardRef = ref<InstanceType<typeof DefaultModelQuotaCard> | null>(null)
const configs = ref<ModelConfig[]>([])
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const mode = ref<'create' | 'edit'>('create')
const editingId = ref<number | null>(null)
// 记录进入编辑前的 Embedding 模型名，用于判断是否发生了「高危变更」
const originalEmbedding = ref<string | null>(null)
// 只有默认配置的 embedding 变更才会真正触发后端重建
const editingIsDefault = ref(false)

const formRef = ref<FormInstance>()

/** 表单数据 */
const form = reactive({
  label: '',
  base_url: '',
  api_key: '',
  model_name: '',
  embedding_model_name: '',
  embedding_base_url: '',
  embedding_api_key: '',
  is_default: false,
})

/** 表单校验规则（api_key 仅创建时必填） */
const formRules = computed<FormRules>(() => ({
  label: [{ required: true, message: '请输入配置名称', trigger: 'blur' }],
  base_url: [{ required: true, message: '请输入接口地址', trigger: 'blur' }],
  api_key:
    mode.value === 'create'
      ? [{ required: true, message: '请输入 API Key', trigger: 'blur' }]
      : [],
  model_name: [{ required: true, message: '请输入 Chat 模型名', trigger: 'blur' }],
}))

/** 加载配置列表 */
async function loadConfigs(): Promise<void> {
  loading.value = true
  try {
    const { data } = await listModelConfigs()
    configs.value = data
  } finally {
    loading.value = false
  }
}

/** 打开新建对话框 */
function openCreate(): void {
  mode.value = 'create'
  editingId.value = null
  originalEmbedding.value = null
  editingIsDefault.value = false
  Object.assign(form, {
    label: '',
    base_url: '',
    api_key: '',
    model_name: '',
    embedding_model_name: '',
    embedding_base_url: '',
    embedding_api_key: '',
    is_default: false,
  })
  dialogVisible.value = true
}

/** 打开编辑对话框 */
function openEdit(row: ModelConfig): void {
  mode.value = 'edit'
  editingId.value = row.id
  originalEmbedding.value = row.embedding_model_name
  editingIsDefault.value = row.is_default
  // api_key 脱敏，编辑时留空表示保持原值
  Object.assign(form, {
    label: row.label,
    base_url: row.base_url,
    api_key: '',
    model_name: row.model_name,
    embedding_model_name: row.embedding_model_name ?? '',
    embedding_base_url: row.embedding_base_url ?? '',
    embedding_api_key: '',
    is_default: row.is_default,
  })
  dialogVisible.value = true
}

/** 保存（新建 / 编辑） */
async function handleSubmit(): Promise<void> {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  // 编辑且 Embedding 模型发生变更：高危操作，需要二次确认
  let embeddingChanged = false
  if (mode.value === 'edit' && editingId.value !== null) {
    const newEmbedding = form.embedding_model_name.trim() || null
    embeddingChanged = newEmbedding !== originalEmbedding.value
    if (embeddingChanged) {
      try {
        await ElMessageBox.confirm(
          '修改 Embedding 模型会导致旧向量失效，保存后系统将自动清空并用新模型重建当前工作区的知识库向量。确定继续吗？',
          '高危操作提醒',
          { type: 'warning', confirmButtonText: '继续', cancelButtonText: '取消' },
        )
      } catch {
        return
      }
    }
  }

  saving.value = true
  try {
    if (mode.value === 'create') {
      await createModelConfig({
        label: form.label,
        base_url: form.base_url,
        api_key: form.api_key,
        model_name: form.model_name,
        embedding_model_name: form.embedding_model_name.trim() || null,
        embedding_base_url: form.embedding_base_url.trim() || null,
        embedding_api_key: form.embedding_api_key.trim() || null,
        is_default: form.is_default,
      })
      ElMessage.success('创建成功')
    } else if (editingId.value !== null) {
      const payload: ModelConfigUpdate = {
        label: form.label,
        base_url: form.base_url,
        model_name: form.model_name,
        embedding_model_name: form.embedding_model_name.trim() || null,
        embedding_base_url: form.embedding_base_url.trim() || null,
      }
      // api_key 仅在用户非空输入时才提交覆盖
      const apiKey = form.api_key.trim()
      if (apiKey) payload.api_key = apiKey
      // embedding_api_key 非空则覆盖，留空保持原值
      const embApiKey = form.embedding_api_key.trim()
      if (embApiKey) payload.embedding_api_key = embApiKey

      await updateModelConfig(editingId.value, payload)
      ElMessage.success(
        embeddingChanged && editingIsDefault.value
          ? '保存成功，已开始重建知识库向量（稍后可重新提问验证）'
          : '保存成功',
      )
    }
    dialogVisible.value = false
    await loadConfigs()
    await quotaCardRef.value?.refresh()
  } finally {
    saving.value = false
  }
}

/** 设为默认 */
async function handleSetDefault(row: ModelConfig): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定将「${row.label}」设为默认配置吗？`, '提示', {
      type: 'info',
    })
  } catch {
    return
  }
  await updateModelConfig(row.id, { is_default: true })
  ElMessage.success('已设为默认')
  await loadConfigs()
  await quotaCardRef.value?.refresh()
}

/** 删除 */
async function handleDelete(row: ModelConfig): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除「${row.label}」吗？`, '删除确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  await deleteModelConfig(row.id)
  ElMessage.success('删除成功')
  await loadConfigs()
  await quotaCardRef.value?.refresh()
}

// 切换工作区时重新加载对应范围的模型配置与默认模型额度状态
watch(
  () => auth.currentOrgId,
  () => {
    loadConfigs()
    quotaCardRef.value?.refresh()
  },
)

onMounted(async () => {
  await auth.ensureContext()
  await loadConfigs()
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

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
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

.email {
  color: #606266;
  font-size: 14px;
}

.page-main {
  flex: 1;
  padding: 24px;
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

.masked-key {
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  color: #606266;
}
</style>