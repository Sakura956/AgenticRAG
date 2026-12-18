<template>
  <div class="admin-page">
    <!-- 筛选栏 -->
    <el-card class="filter-card" shadow="never">
      <div class="filters">
        <el-input
          v-model="keyword"
          class="keyword-input"
          placeholder="搜索组织名称 / owner 邮箱 / 昵称"
          clearable
          maxlength="100"
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-checkbox v-model="includeDeleted" @change="handleSearch">
          包含已解散组织
        </el-checkbox>
        <el-button type="primary" @click="handleSearch">查询</el-button>
      </div>
    </el-card>

    <!-- 组织表格 -->
    <el-card shadow="never">
      <el-table :data="items" v-loading="loading" border empty-text="暂无组织">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column prop="name" label="组织名称" min-width="160" />
        <el-table-column label="Owner" min-width="200">
          <template #default="{ row }">
            {{ row.owner_nickname || '-' }}（{{ row.owner_email || '-' }}）
          </template>
        </el-table-column>
        <el-table-column prop="member_count" label="成员数" width="90" />
        <el-table-column prop="document_count" label="文档数" width="90" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.is_deleted ? 'info' : 'success'" size="small">
              {{ row.is_deleted ? '已解散' : '正常' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row.id)">
              详情
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @current-change="loadOrgs"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>

    <!-- 组织详情抽屉 -->
    <el-drawer v-model="drawerVisible" title="组织详情" size="640px">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border>
            <el-descriptions-item label="组织 ID">{{ detail.id }}</el-descriptions-item>
            <el-descriptions-item label="组织名称">{{ detail.name }}</el-descriptions-item>
            <el-descriptions-item label="Owner">
              {{ detail.owner_nickname || '-' }}（{{ detail.owner_email || '-' }}）
            </el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="detail.is_deleted ? 'info' : 'success'" size="small">
                {{ detail.is_deleted ? '已解散' : '正常' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">
              {{ formatTime(detail.created_at) }}
            </el-descriptions-item>
          </el-descriptions>

          <h3 class="section-title">资源统计</h3>
          <el-descriptions :column="3" border>
            <el-descriptions-item label="文件夹">
              {{ detail.stats.folder_count }}
            </el-descriptions-item>
            <el-descriptions-item label="文档">
              {{ detail.stats.document_count }}
            </el-descriptions-item>
            <el-descriptions-item label="已入库">
              {{ detail.stats.document_indexed_count }}
            </el-descriptions-item>
            <el-descriptions-item label="切片">
              {{ detail.stats.chunk_count }}
            </el-descriptions-item>
            <el-descriptions-item label="模型配置">
              {{ detail.stats.model_config_count }}
            </el-descriptions-item>
          </el-descriptions>

          <h3 class="section-title">成员列表</h3>
          <el-table :data="detail.members" border size="small" empty-text="暂无成员">
            <el-table-column prop="user_id" label="用户 ID" width="80" />
            <el-table-column prop="nickname" label="昵称" min-width="100" />
            <el-table-column prop="email" label="邮箱" min-width="180" />
            <el-table-column label="角色" width="110">
              <template #default="{ row }">
                {{ row.role === 'owner' ? '组织管理员' : '成员' }}
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                {{ row.status === 'active' ? '正常' : '已移除' }}
              </template>
            </el-table-column>
            <el-table-column label="加入时间" width="170">
              <template #default="{ row }">{{ formatTime(row.joined_at) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { getOrganizationDetail, listOrganizations } from '@/api/admin'
import type { AdminOrgDetail, AdminOrgItem } from '@/types/admin'

const keyword = ref('')
const includeDeleted = ref(false)
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const items = ref<AdminOrgItem[]>([])
const loading = ref(false)

const drawerVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<AdminOrgDetail | null>(null)

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '-'
}

/** 加载组织列表 */
async function loadOrgs(): Promise<void> {
  loading.value = true
  try {
    const { data } = await listOrganizations({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value.trim(),
      include_deleted: includeDeleted.value,
    })
    items.value = data.items
    total.value = data.total
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出
  } finally {
    loading.value = false
  }
}

/** 条件变化后从第一页重新查询 */
function handleSearch(): void {
  page.value = 1
  loadOrgs()
}

/** 每页条数变化后从第一页重新查询 */
function handleSizeChange(): void {
  page.value = 1
  loadOrgs()
}

/** 打开组织详情抽屉 */
async function openDetail(orgId: number): Promise<void> {
  drawerVisible.value = true
  detail.value = null
  detailLoading.value = true
  try {
    const { data } = await getOrganizationDetail(orgId)
    detail.value = data
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出
  } finally {
    detailLoading.value = false
  }
}

onMounted(loadOrgs)
</script>

<style scoped>
.filter-card {
  margin-bottom: 16px;
}

.filters {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.keyword-input {
  width: 300px;
}

.pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.section-title {
  margin: 20px 0 10px;
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}
</style>
