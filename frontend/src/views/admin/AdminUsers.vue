<template>
  <div class="admin-page">
    <!-- 筛选栏 -->
    <el-card class="filter-card" shadow="never">
      <div class="filters">
        <el-input
          v-model="keyword"
          class="keyword-input"
          placeholder="搜索邮箱 / 昵称"
          clearable
          maxlength="100"
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-select
          v-model="roleFilter"
          class="role-select"
          placeholder="全部角色"
          clearable
          @change="handleSearch"
        >
          <el-option label="普通用户" value="user" />
          <el-option label="系统管理员" value="super_admin" />
        </el-select>
        <el-checkbox v-model="includeDeleted" @change="handleSearch">
          包含已删除用户
        </el-checkbox>
        <el-button type="primary" @click="handleSearch">查询</el-button>
      </div>
    </el-card>

    <!-- 用户表格 -->
    <el-card shadow="never">
      <el-table :data="items" v-loading="loading" border empty-text="暂无用户">
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column prop="email" label="邮箱" min-width="200" />
        <el-table-column prop="nickname" label="昵称" min-width="120" />
        <el-table-column label="平台角色" width="120">
          <template #default="{ row }">
            <el-tag :type="row.role === 'super_admin' ? 'danger' : 'info'" size="small">
              {{ roleLabel(row.role) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="org_count" label="加入组织" width="90" />
        <el-table-column prop="owned_org_count" label="创建组织" width="90" />
        <el-table-column prop="document_count" label="上传文档" width="90" />
        <el-table-column label="最近登录" width="180">
          <template #default="{ row }">{{ formatTime(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column label="注册时间" width="180">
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
          @current-change="loadUsers"
          @size-change="handleSizeChange"
        />
      </div>
    </el-card>

    <!-- 用户详情抽屉 -->
    <el-drawer v-model="drawerVisible" title="用户详情" size="600px">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="2" border>
            <el-descriptions-item label="用户 ID">{{ detail.id }}</el-descriptions-item>
            <el-descriptions-item label="邮箱">{{ detail.email }}</el-descriptions-item>
            <el-descriptions-item label="昵称">{{ detail.nickname }}</el-descriptions-item>
            <el-descriptions-item label="平台角色">
              {{ roleLabel(detail.role) }}
            </el-descriptions-item>
            <el-descriptions-item label="注册时间">
              {{ formatTime(detail.created_at) }}
            </el-descriptions-item>
            <el-descriptions-item label="最近登录">
              {{ formatTime(detail.last_login_at) }}
            </el-descriptions-item>
          </el-descriptions>

          <h3 class="section-title">个人资源统计</h3>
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
            <el-descriptions-item label="会话">
              {{ detail.stats.conversation_count }}
            </el-descriptions-item>
            <el-descriptions-item label="模型配置">
              {{ detail.stats.model_config_count }}
            </el-descriptions-item>
          </el-descriptions>

          <h3 class="section-title">创建的组织</h3>
          <el-table :data="detail.owned_orgs" border size="small" empty-text="暂无">
            <el-table-column prop="id" label="ID" width="70" />
            <el-table-column prop="name" label="组织名称" min-width="140" />
            <el-table-column prop="member_count" label="成员数" width="80" />
            <el-table-column prop="document_count" label="文档数" width="80" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="row.is_deleted ? 'info' : 'success'" size="small">
                  {{ row.is_deleted ? '已解散' : '正常' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>

          <h3 class="section-title">加入的组织</h3>
          <el-table :data="detail.joined_orgs" border size="small" empty-text="暂无">
            <el-table-column prop="org_name" label="组织名称" min-width="140" />
            <el-table-column label="组织角色" width="110">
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

import { getUserDetail, listUsers } from '@/api/admin'
import type { AdminUserDetail, AdminUserItem } from '@/types/admin'
import type { UserRole } from '@/types/auth'

const keyword = ref('')
const roleFilter = ref<UserRole | ''>('')
const includeDeleted = ref(false)
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const items = ref<AdminUserItem[]>([])
const loading = ref(false)

const drawerVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<AdminUserDetail | null>(null)

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '-'
}

function roleLabel(role: UserRole): string {
  return role === 'super_admin' ? '系统管理员' : '普通用户'
}

/** 加载用户列表 */
async function loadUsers(): Promise<void> {
  loading.value = true
  try {
    const { data } = await listUsers({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value.trim(),
      role: roleFilter.value || undefined,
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
  loadUsers()
}

/** 每页条数变化后从第一页重新查询 */
function handleSizeChange(): void {
  page.value = 1
  loadUsers()
}

/** 打开用户详情抽屉 */
async function openDetail(userId: number): Promise<void> {
  drawerVisible.value = true
  detail.value = null
  detailLoading.value = true
  try {
    const { data } = await getUserDetail(userId)
    detail.value = data
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出
  } finally {
    detailLoading.value = false
  }
}

onMounted(loadUsers)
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
  width: 240px;
}

.role-select {
  width: 150px;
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
