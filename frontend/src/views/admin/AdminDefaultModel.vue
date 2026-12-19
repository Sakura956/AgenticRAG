<template>
  <div class="admin-default-model">
    <!-- 1. 全局默认大模型配置 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header">
          <span class="card-title">全局默认大模型</span>
          <el-tag :type="modelInfo?.configured ? 'success' : 'info'" size="small">
            {{ modelInfo?.configured ? '已配置' : '未配置' }}
          </el-tag>
        </div>
      </template>

      <el-form
        ref="modelFormRef"
        :model="modelForm"
        :rules="modelRules"
        label-width="120px"
        class="model-form"
      >
        <el-form-item label="接口地址" prop="base_url">
          <el-input
            v-model="modelForm.base_url"
            placeholder="例如：https://api.deepseek.com"
            maxlength="512"
          />
        </el-form-item>
        <el-form-item label="Chat 模型名" prop="model_name">
          <el-input
            v-model="modelForm.model_name"
            placeholder="例如：deepseek-chat"
            maxlength="255"
          />
        </el-form-item>
        <el-form-item label="API Key" prop="api_key">
          <el-input
            v-model="modelForm.api_key"
            type="password"
            show-password
            maxlength="1024"
            :placeholder="apiKeyPlaceholder"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="modelSaving" @click="handleSaveModel">
            保存配置
          </el-button>
          <el-button
            v-if="modelInfo?.configured"
            type="danger"
            plain
            :loading="modelClearing"
            @click="handleClearModel"
          >
            清空配置
          </el-button>
          <span v-if="modelInfo?.configured" class="meta-text">
            最近修改：{{ modelInfo.updated_by_email || modelInfo.updated_by || '-' }} ·
            {{ formatTime(modelInfo.updated_at) }}
          </span>
        </el-form-item>
      </el-form>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="API Key 使用 Fernet 加密落库，接口仅返回末四位；清空配置后，没有自己配置模型的用户将无法对话。"
      />
    </el-card>

    <!-- 2. 全局默认额度策略 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header">
          <span class="card-title">全局默认额度策略</span>
          <el-tag type="info" size="small">未自定义额度的用户继承此策略</el-tag>
        </div>
      </template>

      <el-form label-width="140px" class="policy-form">
        <el-form-item label="每日限额（tokens）">
          <el-input
            v-model="policyForm.daily"
            type="number"
            min="0"
            step="1"
            placeholder="0 表示禁止；留空表示不限制"
          />
        </el-form-item>
        <el-form-item label="每月限额（tokens）">
          <el-input
            v-model="policyForm.monthly"
            type="number"
            min="0"
            step="1"
            placeholder="0 表示禁止；留空表示不限制"
          />
        </el-form-item>
        <el-form-item label="通用总额度（tokens）">
          <el-input
            v-model="policyForm.total"
            type="number"
            min="0"
            step="1"
            placeholder="0 表示禁止；留空表示不限制"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="policySaving" @click="handleSavePolicy">
            保存策略
          </el-button>
          <span v-if="policyInfo?.updated_at" class="meta-text">
            最近修改：{{ formatTime(policyInfo.updated_at) }}
          </span>
        </el-form-item>
      </el-form>

      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="三个维度同时生效：0 表示禁止使用（初始三项均为 0，默认关闭），留空表示不限制；每日按自然日、每月按自然月（Asia/Shanghai）重置；通用余量为累计总额度，不随时间重置，用完即止。修改后对跟随全局的用户下一次请求立即生效。"
      />
    </el-card>

    <!-- 3. 用户额度管理 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <div class="card-header">
          <span class="card-title">用户额度管理</span>
          <div class="header-actions">
            <el-input
              v-model="keyword"
              class="keyword-input"
              placeholder="搜索邮箱 / 昵称"
              clearable
              maxlength="100"
              @keyup.enter="handleSearch"
              @clear="handleSearch"
            />
            <el-button type="primary" @click="handleSearch">查询</el-button>
          </div>
        </div>
      </template>

      <el-table :data="users" v-loading="usersLoading" border empty-text="暂无用户">
        <el-table-column label="用户" min-width="210">
          <template #default="{ row }">
            <div class="user-cell">
              <span class="user-name">{{ row.nickname || row.email.split('@')[0] }}</span>
              <el-tag v-if="row.role === 'super_admin'" type="danger" size="small">
                系统管理员
              </el-tag>
            </div>
            <div class="user-email">{{ row.email }}（ID: {{ row.user_id }}）</div>
          </template>
        </el-table-column>

        <el-table-column label="额度模式" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.quota_mode === 'custom' ? 'success' : 'info'" size="small">
              {{ row.quota_mode === 'custom' ? '自定义' : '跟随全局' }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="每日（已用 / 限额 / 剩余）" min-width="205">
          <template #default="{ row }">
            <div class="quota-cell">
              <span>已用 {{ formatNumber(row.usage.daily_used_tokens) }}</span>
              <span>限额 {{ formatNumber(row.effective.daily_limit_tokens) }}</span>
              <span
                :class="{
                  danger: isDimExhausted(
                    row.effective.daily_limit_tokens,
                    row.remaining.daily_remaining_tokens,
                  ),
                }"
              >
                剩余 {{ formatNumber(row.remaining.daily_remaining_tokens) }}
              </span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="每月（已用 / 限额 / 剩余）" min-width="205">
          <template #default="{ row }">
            <div class="quota-cell">
              <span>已用 {{ formatNumber(row.usage.monthly_used_tokens) }}</span>
              <span>限额 {{ formatNumber(row.effective.monthly_limit_tokens) }}</span>
              <span
                :class="{
                  danger: isDimExhausted(
                    row.effective.monthly_limit_tokens,
                    row.remaining.monthly_remaining_tokens,
                  ),
                }"
              >
                剩余 {{ formatNumber(row.remaining.monthly_remaining_tokens) }}
              </span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="通用（已用 / 总额度 / 剩余）" min-width="215">
          <template #default="{ row }">
            <div class="quota-cell">
              <span>已用 {{ formatNumber(row.usage.total_used_tokens) }}</span>
              <span>总额度 {{ formatNumber(row.effective.total_limit_tokens) }}</span>
              <span
                :class="{
                  danger: isDimExhausted(
                    row.effective.total_limit_tokens,
                    row.remaining.total_remaining_tokens,
                  ),
                }"
              >
                剩余 {{ formatNumber(row.remaining.total_remaining_tokens) }}
              </span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.blocked ? 'danger' : 'success'" size="small">
              {{ row.blocked ? '已用尽' : '正常' }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="430" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button link type="primary" size="small" @click="openCustomDialog(row)">
                设置自定义额度
              </el-button>
              <el-button
                v-if="row.quota_mode === 'custom'"
                link
                type="warning"
                size="small"
                @click="handleResetToGlobal(row)"
              >
                恢复跟随全局
              </el-button>
              <el-button link type="success" size="small" @click="openAdjustDialog(row, 'grant')">
                赠送
              </el-button>
              <el-button
                link
                type="success"
                size="small"
                @click="openAdjustDialog(row, 'recharge')"
              >
                充值
              </el-button>
              <el-button link type="info" size="small" @click="openResetUsageDialog(row)">
                清零用量
              </el-button>
              <el-button link type="primary" size="small" @click="openLogsDrawer(row)">
                流水
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="userPage"
          v-model:page-size="userPageSize"
          :total="userTotal"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadUsers"
          @size-change="handleUserSizeChange"
        />
      </div>
    </el-card>

    <!-- 设置自定义额度弹窗 -->
    <el-dialog
      v-model="customDialogVisible"
      :title="`设置自定义额度 - ${customUser?.nickname || customUser?.email || ''}`"
      width="540px"
    >
      <el-form label-width="150px">
        <el-form-item label="每日限额（tokens）">
          <el-input
            v-model="customForm.daily"
            type="number"
            min="0"
            step="1"
            placeholder="留空 = 不限制，0 = 禁止"
          />
        </el-form-item>
        <el-form-item label="每月限额（tokens）">
          <el-input
            v-model="customForm.monthly"
            type="number"
            min="0"
            step="1"
            placeholder="留空 = 不限制，0 = 禁止"
          />
        </el-form-item>
        <el-form-item label="通用总额度（tokens）">
          <el-input
            v-model="customForm.total"
            type="number"
            min="0"
            step="1"
            placeholder="留空 = 不限制，0 = 禁止"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="自定义额度整行覆盖全局策略（不是按字段继承）：留空表示该维度不限制，填 0 表示禁止使用系统默认模型；三个维度同时生效。"
      />
      <template #footer>
        <el-button @click="customDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="customSaving" @click="handleSaveCustom">
          保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 赠送 / 充值弹窗 -->
    <el-dialog
      v-model="adjustDialogVisible"
      :title="adjustMode === 'grant' ? '赠送通用余量' : '充值通用余量'"
      width="520px"
    >
      <el-form label-width="100px">
        <el-form-item label="用户">
          <span>{{ adjustUser?.nickname }}（{{ adjustUser?.email }}）</span>
        </el-form-item>
        <el-form-item label="Token 数" required>
          <el-input-number
            v-model="adjustForm.tokens"
            :min="1"
            :max="1000000000000"
            :step="1000"
            controls-position="right"
          />
        </el-form-item>
        <el-form-item label="备注">
          <el-input
            v-model="adjustForm.remark"
            maxlength="255"
            show-word-limit
            :placeholder="adjustMode === 'grant' ? '例如：新用户试用赠送（可选）' : '例如：12 月额度充值（可选）'"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="将增加用户通用余量（累计总额度，不随时间重置，用完即止）；若用户当前跟随全局，会自动转为自定义额度模式并继承当前全局策略后再累加。若生效的通用额度为「不限制」，需先设置为具体数值。"
      />
      <template #footer>
        <el-button @click="adjustDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="adjustSaving" @click="handleSaveAdjust">
          {{ adjustMode === 'grant' ? '确认赠送' : '确认充值' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 清零用量弹窗 -->
    <el-dialog
      v-model="resetUsageDialogVisible"
      :title="`清零已用量 - ${resetUsageUser?.nickname || resetUsageUser?.email || ''}`"
      width="500px"
    >
      <el-form label-width="100px">
        <el-form-item label="清零范围" required>
          <el-select v-model="resetUsageForm.scope" class="full-width">
            <el-option label="今日已用（daily）" value="daily" />
            <el-option label="本月已用（monthly）" value="monthly" />
            <el-option label="累计已用（total）" value="total" />
            <el-option label="全部已用（all）" value="all" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input
            v-model="resetUsageForm.remark"
            maxlength="255"
            show-word-limit
            placeholder="例如：月度活动期间重置已用量（可选）"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="清零的是「已用量」而不是额度上限：对应维度剩余恢复，额度限制不变；不会删除历史用量流水。若要收回额度，请设置自定义额度或恢复跟随全局。"
      />
      <template #footer>
        <el-button @click="resetUsageDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="resetUsageSaving" @click="handleSaveResetUsage">
          确认清零
        </el-button>
      </template>
    </el-dialog>

    <!-- 用量流水 / 调整流水抽屉 -->
    <el-drawer
      v-model="logsDrawerVisible"
      :title="`流水 - ${logsUser?.nickname || logsUser?.email || ''}`"
      size="820px"
    >
      <el-tabs v-model="logsTab">
        <el-tab-pane label="用量流水" name="usage">
          <el-table
            :data="usageLogs"
            v-loading="usageLogsLoading"
            border
            size="small"
            empty-text="暂无用量流水"
          >
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="模型" min-width="120">
              <template #default="{ row }">{{ row.model_name || '—' }}</template>
            </el-table-column>
            <el-table-column label="会话" width="80">
              <template #default="{ row }">{{ row.conversation_id ?? '—' }}</template>
            </el-table-column>
            <el-table-column label="模式" width="80">
              <template #default="{ row }">
                {{ row.request_mode === 'stream' ? '流式' : '非流式' }}
              </template>
            </el-table-column>
            <el-table-column label="Tokens（输入/输出/合计）" min-width="180">
              <template #default="{ row }">
                {{ formatNumber(row.prompt_tokens) }} /
                {{ formatNumber(row.completion_tokens) }} /
                {{ formatNumber(row.total_tokens) }}
                <el-tag v-if="row.is_estimated" type="warning" size="small">估算</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.is_rolled_back ? 'info' : 'success'" size="small">
                  {{ row.is_rolled_back ? '已回滚' : '正常' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="90" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="!row.is_rolled_back"
                  link
                  type="danger"
                  size="small"
                  @click="handleRollback(row)"
                >
                  回滚
                </el-button>
                <span v-else class="muted">不可重复</span>
              </template>
            </el-table-column>
          </el-table>
          <div class="pagination">
            <el-pagination
              v-model:current-page="usagePage"
              v-model:page-size="usagePageSize"
              :total="usageTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadUsageLogs"
              @size-change="handleUsageSizeChange"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane label="调整流水" name="adjustments">
          <el-table
            :data="adjustments"
            v-loading="adjustmentsLoading"
            border
            size="small"
            empty-text="暂无调整流水"
          >
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作人" min-width="150">
              <template #default="{ row }">
                {{ row.operator_email || `ID: ${row.operator_id}` }}
              </template>
            </el-table-column>
            <el-table-column label="类型" width="90">
              <template #default="{ row }">
                <el-tag :type="actionTagType(row.action)" size="small">
                  {{ actionLabel(row.action) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="Tokens" width="110">
              <template #default="{ row }">{{ formatNumber(row.tokens) }}</template>
            </el-table-column>
            <el-table-column label="备注" min-width="150">
              <template #default="{ row }">{{ row.remark || '—' }}</template>
            </el-table-column>
            <el-table-column label="前后值摘要" min-width="260">
              <template #default="{ row }">
                <span class="detail-summary">{{ detailSummary(row) }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div class="pagination">
            <el-pagination
              v-model:current-page="adjustmentPage"
              v-model:page-size="adjustmentPageSize"
              :total="adjustmentTotal"
              :page-sizes="[10, 20, 50, 100]"
              layout="total, sizes, prev, pager, next"
              @current-change="loadAdjustments"
              @size-change="handleAdjustmentSizeChange"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import {
  ElMessage,
  ElMessageBox,
  type FormInstance,
  type FormRules,
} from 'element-plus'

import {
  clearAdminDefaultModel,
  getAdminDefaultModel,
  getQuotaPolicy,
  grantQuota,
  listAdjustments,
  listUsageLogs,
  listUserQuotas,
  rechargeQuota,
  resetUsage,
  resetUserQuota,
  rollbackUsage,
  updateAdminDefaultModel,
  updateQuotaPolicy,
  updateUserQuota,
} from '@/api/defaultModel'
import type {
  AdminAdjustmentItem,
  AdminDefaultModel,
  AdminQuotaAdjustResult,
  AdminUsageLogItem,
  AdminUserQuotaItem,
  QuotaPolicy,
} from '@/types/defaultModel'

// ---- 全局默认大模型 ------------------------------------------------------

const modelInfo = ref<AdminDefaultModel | null>(null)
const modelFormRef = ref<FormInstance>()
const modelSaving = ref(false)
const modelClearing = ref(false)

const modelForm = reactive({
  base_url: '',
  model_name: '',
  api_key: '',
})

const modelRules = computed<FormRules>(() => ({
  base_url: [
    { required: true, message: '请输入接口地址', trigger: 'blur' },
    {
      pattern: /^https?:\/\/\S+$/,
      message: '接口地址必须以 http:// 或 https:// 开头',
      trigger: 'blur',
    },
  ],
  model_name: [
    { required: true, message: '请输入 Chat 模型名', trigger: 'blur' },
  ],
  api_key: modelInfo.value?.configured
    ? []
    : [{ required: true, message: '请输入 API Key', trigger: 'blur' }],
}))

const apiKeyPlaceholder = computed(() => {
  if (modelInfo.value?.configured) {
    return `留空表示不修改，当前 ${modelInfo.value.api_key_masked ?? '****'}`
  }
  return '请输入 API Key'
})

async function loadModelInfo(): Promise<void> {
  const { data } = await getAdminDefaultModel()
  modelInfo.value = data
  if (data.configured) {
    modelForm.base_url = data.base_url ?? ''
    modelForm.model_name = data.model_name ?? ''
  }
  modelForm.api_key = ''
}

async function handleSaveModel(): Promise<void> {
  if (!modelFormRef.value) return
  const valid = await modelFormRef.value.validate().catch(() => false)
  if (!valid) return
  modelSaving.value = true
  try {
    const apiKey = modelForm.api_key.trim()
    const { data } = await updateAdminDefaultModel({
      base_url: modelForm.base_url.trim(),
      model_name: modelForm.model_name.trim(),
      api_key: apiKey || null,
    })
    modelInfo.value = data
    modelForm.api_key = ''
    ElMessage.success('全局默认模型配置已保存')
  } finally {
    modelSaving.value = false
  }
}

async function handleClearModel(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '清空后，没有自己配置模型的用户将无法对话（已有自己默认配置的用户不受影响）。历史用量与调整流水会保留。确定清空吗？',
      '清空全局默认模型',
      { type: 'warning', confirmButtonText: '确定清空', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  modelClearing.value = true
  try {
    await clearAdminDefaultModel()
    modelInfo.value = null
    modelForm.base_url = ''
    modelForm.model_name = ''
    modelForm.api_key = ''
    await loadModelInfo()
    ElMessage.success('已清空全局默认模型配置')
  } finally {
    modelClearing.value = false
  }
}

// ---- 全局默认额度策略 ----------------------------------------------------

const policyInfo = ref<QuotaPolicy | null>(null)
const policySaving = ref(false)

const policyForm = reactive({
  daily: '',
  monthly: '',
  total: '',
})

function limitToInput(value: number | null): string {
  return value === null ? '' : String(value)
}

/** 把输入框内容解析为 >= 0 的整数或 null（留空 = 不限制） */
function parseLimitInput(raw: string, label: string): number | null {
  const text = raw.trim()
  if (!text) return null
  if (!/^\d+$/.test(text)) {
    throw new Error(`${label}必须为非负整数，或留空表示不限制`)
  }
  const value = Number(text)
  if (!Number.isSafeInteger(value)) {
    throw new Error(`${label}数值过大`)
  }
  return value
}

async function loadPolicy(): Promise<void> {
  const { data } = await getQuotaPolicy()
  policyInfo.value = data
  policyForm.daily = limitToInput(data.daily_limit_tokens)
  policyForm.monthly = limitToInput(data.monthly_limit_tokens)
  policyForm.total = limitToInput(data.total_limit_tokens)
}

async function handleSavePolicy(): Promise<void> {
  let daily: number | null
  let monthly: number | null
  let total: number | null
  try {
    daily = parseLimitInput(policyForm.daily, '每日限额')
    monthly = parseLimitInput(policyForm.monthly, '每月限额')
    total = parseLimitInput(policyForm.total, '通用总额度')
  } catch (error) {
    if (error instanceof Error) ElMessage.error(error.message)
    return
  }
  policySaving.value = true
  try {
    const { data } = await updateQuotaPolicy({
      daily_limit_tokens: daily,
      monthly_limit_tokens: monthly,
      total_limit_tokens: total,
    })
    policyInfo.value = data
    policyForm.daily = limitToInput(data.daily_limit_tokens)
    policyForm.monthly = limitToInput(data.monthly_limit_tokens)
    policyForm.total = limitToInput(data.total_limit_tokens)
    ElMessage.success('全局额度策略已保存，对跟随全局的用户下一次请求立即生效')
    await loadUsers()
  } finally {
    policySaving.value = false
  }
}

// ---- 用户额度列表 --------------------------------------------------------

const users = ref<AdminUserQuotaItem[]>([])
const usersLoading = ref(false)
const keyword = ref('')
const userPage = ref(1)
const userPageSize = ref(20)
const userTotal = ref(0)

async function loadUsers(): Promise<void> {
  usersLoading.value = true
  try {
    const { data } = await listUserQuotas({
      page: userPage.value,
      page_size: userPageSize.value,
      keyword: keyword.value.trim() || undefined,
    })
    users.value = data.items
    userTotal.value = data.total
  } finally {
    usersLoading.value = false
  }
}

function handleSearch(): void {
  userPage.value = 1
  loadUsers()
}

function handleUserSizeChange(): void {
  userPage.value = 1
  loadUsers()
}

// ---- 设置自定义额度 ------------------------------------------------------

const customDialogVisible = ref(false)
const customSaving = ref(false)
const customUser = ref<AdminUserQuotaItem | null>(null)
const customForm = reactive({
  daily: '',
  monthly: '',
  total: '',
})

function openCustomDialog(row: AdminUserQuotaItem): void {
  customUser.value = row
  const source = row.custom ?? row.effective
  customForm.daily = limitToInput(source.daily_limit_tokens)
  customForm.monthly = limitToInput(source.monthly_limit_tokens)
  customForm.total = limitToInput(source.total_limit_tokens)
  customDialogVisible.value = true
}

async function handleSaveCustom(): Promise<void> {
  if (!customUser.value) return
  let daily: number | null
  let monthly: number | null
  let total: number | null
  try {
    daily = parseLimitInput(customForm.daily, '每日限额')
    monthly = parseLimitInput(customForm.monthly, '每月限额')
    total = parseLimitInput(customForm.total, '通用总额度')
  } catch (error) {
    if (error instanceof Error) ElMessage.error(error.message)
    return
  }
  customSaving.value = true
  try {
    await updateUserQuota(customUser.value.user_id, {
      daily_limit_tokens: daily,
      monthly_limit_tokens: monthly,
      total_limit_tokens: total,
    })
    customDialogVisible.value = false
    ElMessage.success('自定义额度已保存')
    await loadUsers()
  } finally {
    customSaving.value = false
  }
}

async function handleResetToGlobal(row: AdminUserQuotaItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定让「${row.nickname || row.email}」恢复跟随全局策略吗？自定义额度将被删除，已产生的用量计数器与历史流水保留。`,
      '恢复跟随全局',
      { type: 'warning', confirmButtonText: '确定', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await resetUserQuota(row.user_id)
  ElMessage.success('已恢复跟随全局默认策略')
  await loadUsers()
}

// ---- 赠送 / 充值通用余量 -------------------------------------------------

const adjustDialogVisible = ref(false)
const adjustSaving = ref(false)
const adjustMode = ref<'grant' | 'recharge'>('grant')
const adjustUser = ref<AdminUserQuotaItem | null>(null)
const adjustForm = reactive<{ tokens: number; remark: string }>({
  tokens: 1000,
  remark: '',
})

function openAdjustDialog(row: AdminUserQuotaItem, mode: 'grant' | 'recharge'): void {
  adjustUser.value = row
  adjustMode.value = mode
  adjustForm.tokens = 1000
  adjustForm.remark = ''
  adjustDialogVisible.value = true
}

/** 操作成功后统一提示：若通用额度已增加但每日 / 每月仍为 0，额外提醒管理员 */
function notifyAdjustResult(result: AdminQuotaAdjustResult, successText: string): void {
  ElMessage.success(successText)
  const eff = result.quota.effective
  if (
    result.quota.blocked &&
    (eff.daily_limit_tokens === 0 || eff.monthly_limit_tokens === 0)
  ) {
    ElMessage.warning(
      '当前每日 / 每月限额仍为 0（三个维度同时生效），用户暂不可用，请一并设置额度',
    )
  }
}

async function handleSaveAdjust(): Promise<void> {
  if (!adjustUser.value) return
  const tokens = adjustForm.tokens
  if (typeof tokens !== 'number' || !Number.isInteger(tokens) || tokens <= 0) {
    ElMessage.error('请输入大于 0 的整数 Token 数')
    return
  }
  adjustSaving.value = true
  try {
    const payload = {
      tokens,
      remark: adjustForm.remark.trim() || null,
    }
    const isGrant = adjustMode.value === 'grant'
    const { data } = isGrant
      ? await grantQuota(adjustUser.value.user_id, payload)
      : await rechargeQuota(adjustUser.value.user_id, payload)
    adjustDialogVisible.value = false
    notifyAdjustResult(data, isGrant ? '赠送成功' : '充值成功')
    await loadUsers()
  } finally {
    adjustSaving.value = false
  }
}

// ---- 清零已用量 ----------------------------------------------------------

const resetUsageDialogVisible = ref(false)
const resetUsageSaving = ref(false)
const resetUsageUser = ref<AdminUserQuotaItem | null>(null)
const resetUsageForm = reactive<{
  scope: 'daily' | 'monthly' | 'total' | 'all'
  remark: string
}>({
  scope: 'all',
  remark: '',
})

function openResetUsageDialog(row: AdminUserQuotaItem): void {
  resetUsageUser.value = row
  resetUsageForm.scope = 'all'
  resetUsageForm.remark = ''
  resetUsageDialogVisible.value = true
}

async function handleSaveResetUsage(): Promise<void> {
  if (!resetUsageUser.value) return
  resetUsageSaving.value = true
  try {
    const { data } = await resetUsage(resetUsageUser.value.user_id, {
      scope: resetUsageForm.scope,
      remark: resetUsageForm.remark.trim() || null,
    })
    resetUsageDialogVisible.value = false
    notifyAdjustResult(data, '已清零对应维度的已用量')
    await loadUsers()
  } finally {
    resetUsageSaving.value = false
  }
}

// ---- 流水抽屉：用量流水 + 调整流水 ---------------------------------------

const logsDrawerVisible = ref(false)
const logsUser = ref<AdminUserQuotaItem | null>(null)
const logsTab = ref<'usage' | 'adjustments'>('usage')

const usageLogs = ref<AdminUsageLogItem[]>([])
const usageLogsLoading = ref(false)
const usagePage = ref(1)
const usagePageSize = ref(20)
const usageTotal = ref(0)

const adjustments = ref<AdminAdjustmentItem[]>([])
const adjustmentsLoading = ref(false)
const adjustmentPage = ref(1)
const adjustmentPageSize = ref(20)
const adjustmentTotal = ref(0)

async function loadUsageLogs(): Promise<void> {
  if (!logsUser.value) return
  usageLogsLoading.value = true
  try {
    const { data } = await listUsageLogs(logsUser.value.user_id, {
      page: usagePage.value,
      page_size: usagePageSize.value,
      include_rolled_back: true,
    })
    usageLogs.value = data.items
    usageTotal.value = data.total
  } finally {
    usageLogsLoading.value = false
  }
}

async function loadAdjustments(): Promise<void> {
  if (!logsUser.value) return
  adjustmentsLoading.value = true
  try {
    const { data } = await listAdjustments(logsUser.value.user_id, {
      page: adjustmentPage.value,
      page_size: adjustmentPageSize.value,
    })
    adjustments.value = data.items
    adjustmentTotal.value = data.total
  } finally {
    adjustmentsLoading.value = false
  }
}

function openLogsDrawer(row: AdminUserQuotaItem): void {
  logsUser.value = row
  logsTab.value = 'usage'
  logsDrawerVisible.value = true
  usagePage.value = 1
  usageLogs.value = []
  usageTotal.value = 0
  adjustmentPage.value = 1
  adjustments.value = []
  adjustmentTotal.value = 0
  loadUsageLogs()
}

watch(logsTab, (tab) => {
  if (!logsDrawerVisible.value) return
  if (tab === 'usage') {
    loadUsageLogs()
  } else {
    loadAdjustments()
  }
})

function handleUsageSizeChange(): void {
  usagePage.value = 1
  loadUsageLogs()
}

function handleAdjustmentSizeChange(): void {
  adjustmentPage.value = 1
  loadAdjustments()
}

async function handleRollback(row: AdminUsageLogItem): Promise<void> {
  if (!logsUser.value) return
  try {
    const { value } = await ElMessageBox.prompt(
      `确认回滚流水 #${row.id}（${formatNumber(row.total_tokens)} tokens）吗？回滚后将扣回对应已用量，且该记录不可再次回滚。可填写备注：`,
      '回滚用量',
      {
        confirmButtonText: '确认回滚',
        cancelButtonText: '取消',
        inputPlaceholder: '备注（可选）',
        inputValidator: (_value: string) => true,
        type: 'warning',
      },
    )
    const remark = (value || '').trim()
    const { data } = await rollbackUsage(logsUser.value.user_id, row.id, {
      remark: remark || null,
    })
    notifyAdjustResult(data, '用量已回滚，计数器已扣回')
    await Promise.all([loadUsageLogs(), loadUsers()])
    if (logsTab.value === 'adjustments') await loadAdjustments()
  } catch {
    // 取消操作或请求失败（请求失败提示由 axios 拦截器处理）
  }
}

// ---- 展示格式化 ----------------------------------------------------------

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return '不限制'
  return value.toLocaleString('zh-CN')
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

function isDimExhausted(limit: number | null, remaining: number | null): boolean {
  return limit !== null && remaining === 0
}

function actionLabel(action: string): string {
  const map: Record<string, string> = {
    grant: '赠送',
    recharge: '充值',
    reset: '清零',
    rollback: '回滚',
  }
  return map[action] ?? action
}

function actionTagType(action: string): 'success' | 'warning' | 'info' | 'danger' {
  if (action === 'grant') return 'success'
  if (action === 'recharge') return 'warning'
  if (action === 'rollback') return 'danger'
  return 'info'
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null
    ? (value as Record<string, unknown>)
    : null
}

function fmtUnknown(value: unknown): string {
  if (typeof value === 'number') return value.toLocaleString('zh-CN')
  if (value === null || value === undefined) return '—'
  return String(value)
}

/** 把调整流水的 detail 拼成可读的前后值摘要 */
function detailSummary(row: AdminAdjustmentItem): string {
  const detail = row.detail
  if (!detail) return '—'
  if (row.action === 'grant' || row.action === 'recharge') {
    const created = detail.created_custom_policy ? '（转为自定义模式）' : ''
    return `通用总额度 ${fmtUnknown(detail.before_total_limit_tokens)} → ${fmtUnknown(detail.after_total_limit_tokens)}${created}`
  }
  const before = asRecord(detail.before)
  const after = asRecord(detail.after)
  if (before && after) {
    const prefix =
      row.action === 'rollback' && row.target_usage_log_id
        ? `流水 #${row.target_usage_log_id}；`
        : ''
    return `${prefix}已用：日 ${fmtUnknown(before.daily_used_tokens)}→${fmtUnknown(after.daily_used_tokens)}，月 ${fmtUnknown(before.monthly_used_tokens)}→${fmtUnknown(after.monthly_used_tokens)}，累计 ${fmtUnknown(before.total_used_tokens)}→${fmtUnknown(after.total_used_tokens)}`
  }
  return JSON.stringify(detail)
}

onMounted(async () => {
  await Promise.all([loadModelInfo(), loadPolicy(), loadUsers()])
})
</script>

<style scoped>
.admin-default-model {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.section-card {
  width: 100%;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}

.model-form,
.policy-form {
  max-width: 720px;
}

.meta-text {
  margin-left: 12px;
  color: #909399;
  font-size: 12px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.keyword-input {
  width: 220px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.user-name {
  font-weight: 500;
  color: #303133;
}

.user-email {
  margin-top: 2px;
  color: #909399;
  font-size: 12px;
}

.quota-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
  color: #606266;
  line-height: 1.6;
}

.quota-cell .danger {
  color: #f56c6c;
  font-weight: 600;
}

.row-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
}

.row-actions .el-button + .el-button {
  margin-left: 0;
}

.pagination {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
}

.full-width {
  width: 100%;
}

.muted {
  color: #c0c4cc;
  font-size: 12px;
}

.detail-summary {
  color: #606266;
  font-size: 12px;
  line-height: 1.5;
}
</style>
