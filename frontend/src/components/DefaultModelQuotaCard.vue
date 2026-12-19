<template>
  <el-card v-loading="loading" class="quota-card" shadow="never">
    <template #header>
      <div class="card-header">
        <span class="card-title">系统默认大模型</span>
        <el-button link type="primary" size="small" @click="refresh">刷新</el-button>
      </div>
    </template>

    <template v-if="status">
      <el-alert
        v-if="!status.configured"
        type="info"
        :closable="false"
        show-icon
        title="管理员尚未配置系统默认模型，请使用上方自己的模型配置"
      />

      <template v-else>
        <div class="status-row">
          <span class="model-name">模型：{{ status.model_name }}</span>
          <el-tag v-if="status.exempt" type="success" size="small">系统管理员豁免</el-tag>
          <el-tag v-else-if="status.using_default" type="warning" size="small">
            个人空间对话将使用系统默认模型
          </el-tag>
          <el-tag v-else type="success" size="small">
            已配置个人默认模型，优先使用自己的模型
          </el-tag>
        </div>

        <el-alert
          v-if="status.blocked && !status.exempt"
          type="error"
          :closable="false"
          show-icon
          class="hint-alert"
        >
          <template #title>
            <span>{{ blockedTitle }}</span>
            <el-button link type="primary" size="small" @click="emit('create')">
              新建自己的模型配置
            </el-button>
          </template>
        </el-alert>
        <el-alert
          v-else-if="status.using_default && !status.exempt"
          type="warning"
          :closable="false"
          show-icon
          class="hint-alert"
          title="你尚未配置自己的默认模型，个人空间对话将使用系统默认模型并消耗额度"
        />
        <el-alert
          v-if="status.exempt"
          type="info"
          :closable="false"
          show-icon
          class="hint-alert"
          title="系统管理员使用系统默认模型不受额度限制、不扣额度"
        />

        <div class="dimensions">
          <div v-for="dim in dimensions" :key="dim.key" class="dimension-item">
            <div class="dim-head">
              <span class="dim-label">{{ dim.label }}</span>
              <span class="dim-numbers">
                已用 {{ formatNumber(dim.data.used) }} / 限额
                {{ formatNumber(dim.data.limit) }} / 剩余
                <span :class="{ danger: isExhausted(dim.data) }">
                  {{ formatNumber(dim.data.remaining) }}
                </span>
              </span>
            </div>
            <el-progress
              :percentage="percent(dim.data)"
              :status="isExhausted(dim.data) ? 'exception' : undefined"
              :stroke-width="8"
              :show-text="false"
            />
            <div v-if="dim.data.reset_at" class="dim-reset">
              下次重置：{{ formatReset(dim.data.reset_at) }}
            </div>
          </div>
        </div>
      </template>
    </template>

    <el-empty v-else-if="!loading" :image-size="60" description="暂无默认模型额度信息" />
  </el-card>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { getDefaultModelStatus } from '@/api/defaultModel'
import type {
  DefaultModelStatus,
  QuotaDimensionStatus,
} from '@/types/defaultModel'

const emit = defineEmits<{
  (e: 'create'): void
}>()

const loading = ref(false)
const status = ref<DefaultModelStatus | null>(null)

const dimensions = computed<
  Array<{ key: string; label: string; data: QuotaDimensionStatus }>
>(() => {
  const current = status.value
  if (!current) return []
  return [
    { key: 'daily', label: '每日额度', data: current.daily },
    { key: 'monthly', label: '每月额度', data: current.monthly },
    { key: 'total', label: '通用余量', data: current.total },
  ]
})

/** 全局策略三项均为 0：管理员尚未给普通用户开通默认模型额度 */
const allLimitsZero = computed(() => {
  const current = status.value
  if (!current) return false
  return (
    current.daily.limit === 0 &&
    current.monthly.limit === 0 &&
    current.total.limit === 0
  )
})

const blockedTitle = computed(() => {
  const current = status.value
  if (!current) return ''
  if (allLimitsZero.value) {
    return '管理员尚未为你开通系统默认模型额度，请联系管理员或使用自己的模型配置'
  }
  return current.blocked_reason ?? '默认模型额度已用完，请配置自己的模型继续对话'
})

/** 拉取当前用户默认模型额度状态 */
async function refresh(): Promise<void> {
  loading.value = true
  try {
    const { data } = await getDefaultModelStatus()
    status.value = data
  } finally {
    loading.value = false
  }
}

function formatNumber(value: number | null): string {
  if (value === null) return '不限制'
  return value.toLocaleString('zh-CN')
}

function isExhausted(dim: QuotaDimensionStatus): boolean {
  return dim.limit !== null && dim.remaining === 0
}

function percent(dim: QuotaDimensionStatus): number {
  if (dim.limit === null) return 0
  if (dim.limit === 0) return 100
  return Math.min(100, Math.round((dim.used / dim.limit) * 100))
}

function formatReset(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

defineExpose({ refresh })

onMounted(() => {
  refresh()
})
</script>

<style scoped>
.quota-card {
  margin-bottom: 16px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}

.status-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.model-name {
  font-size: 14px;
  color: #303133;
  font-weight: 500;
}

.hint-alert {
  margin-bottom: 12px;
}

.dimensions {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.dimension-item {
  padding: 12px;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  background-color: #fafafa;
}

.dim-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 8px;
}

.dim-label {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
}

.dim-numbers {
  font-size: 12px;
  color: #606266;
  line-height: 1.5;
}

.dim-numbers .danger {
  color: #f56c6c;
  font-weight: 600;
}

.dim-reset {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
}
</style>
