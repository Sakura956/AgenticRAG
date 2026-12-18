<template>
  <div class="admin-page" v-loading="loading">
    <!-- 指标卡片 -->
    <div class="stat-grid">
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">注册用户总数</div>
        <div class="stat-value">{{ overview?.user_total ?? 0 }}</div>
        <div class="stat-sub">
          近 7 天 +{{ overview?.user_new_7d ?? 0 }} / 近 30 天 +{{ overview?.user_new_30d ?? 0 }}
        </div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">系统管理员</div>
        <div class="stat-value">{{ overview?.admin_total ?? 0 }}</div>
        <div class="stat-sub">平台级管理角色</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">组织总数</div>
        <div class="stat-value">{{ overview?.org_total ?? 0 }}</div>
        <div class="stat-sub">已解散 {{ overview?.org_deleted_total ?? 0 }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">文档总数</div>
        <div class="stat-value">{{ overview?.document_total ?? 0 }}</div>
        <div class="stat-sub">已入库 {{ overview?.document_indexed_total ?? 0 }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">切片总数</div>
        <div class="stat-value">{{ overview?.chunk_total ?? 0 }}</div>
        <div class="stat-sub">知识库文本分片</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">会话总数</div>
        <div class="stat-value">{{ overview?.conversation_total ?? 0 }}</div>
        <div class="stat-sub">消息 {{ overview?.message_total ?? 0 }}</div>
      </el-card>
      <el-card class="stat-card" shadow="never">
        <div class="stat-label">模型配置数</div>
        <div class="stat-value">{{ overview?.model_config_total ?? 0 }}</div>
        <div class="stat-sub">仅统计条数，不展示密钥</div>
      </el-card>
    </div>

    <!-- 最近注册用户 / 最近创建组织 -->
    <div class="recent-grid">
      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>最近注册用户</span>
            <el-button link type="primary" size="small" @click="router.push({ name: 'admin-users' })">
              查看全部
            </el-button>
          </div>
        </template>
        <el-table :data="recentUsers" size="small" empty-text="暂无用户">
          <el-table-column prop="email" label="邮箱" min-width="180" />
          <el-table-column prop="nickname" label="昵称" min-width="100" />
          <el-table-column label="角色" width="110">
            <template #default="{ row }">
              <el-tag :type="row.role === 'super_admin' ? 'danger' : 'info'" size="small">
                {{ row.role === 'super_admin' ? '系统管理员' : '普通用户' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="注册时间" width="170">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>最近创建组织</span>
            <el-button
              link
              type="primary"
              size="small"
              @click="router.push({ name: 'admin-organizations' })"
            >
              查看全部
            </el-button>
          </div>
        </template>
        <el-table :data="recentOrgs" size="small" empty-text="暂无组织">
          <el-table-column prop="name" label="组织名称" min-width="140" />
          <el-table-column prop="owner_email" label="Owner 邮箱" min-width="180" />
          <el-table-column prop="member_count" label="成员" width="70" />
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { getOverview, listOrganizations, listUsers } from '@/api/admin'
import type { AdminOrgItem, AdminOverview, AdminUserItem } from '@/types/admin'

const router = useRouter()

const loading = ref(false)
const overview = ref<AdminOverview | null>(null)
const recentUsers = ref<AdminUserItem[]>([])
const recentOrgs = ref<AdminOrgItem[]>([])

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '-'
}

/** 加载概览与最近列表 */
async function loadOverview(): Promise<void> {
  loading.value = true
  try {
    const [overviewResp, usersResp, orgsResp] = await Promise.all([
      getOverview(),
      listUsers({ page: 1, page_size: 5 }),
      listOrganizations({ page: 1, page_size: 5 }),
    ])
    overview.value = overviewResp.data
    recentUsers.value = usersResp.data.items
    recentOrgs.value = orgsResp.data.items
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出
  } finally {
    loading.value = false
  }
}

onMounted(loadOverview)
</script>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 16px;
  margin-bottom: 16px;
}

.stat-card {
  text-align: left;
}

.stat-label {
  color: #909399;
  font-size: 13px;
}

.stat-value {
  font-size: 28px;
  font-weight: 600;
  margin: 8px 0 4px;
  color: #303133;
}

.stat-sub {
  color: #909399;
  font-size: 12px;
}

.recent-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}

@media (max-width: 1100px) {
  .recent-grid {
    grid-template-columns: 1fr;
  }
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
</style>
