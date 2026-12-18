<template>
  <div class="page-container">
    <AppHeader />

    <main class="page-main">
      <div class="toolbar">
        <h2 class="page-title">通知中心</h2>
        <div class="toolbar-actions">
          <el-radio-group v-model="filter" size="small">
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="unread">未读</el-radio-button>
          </el-radio-group>
          <el-button size="small" :disabled="notification.unreadCount === 0" @click="handleReadAll">
            全部已读
          </el-button>
        </div>
      </div>

      <el-empty v-if="items.length === 0 && !loading" description="暂无通知" />

      <div v-loading="loading" class="notification-list">
        <el-card
          v-for="item in items"
          :key="item.id"
          class="notification-card"
          :class="{ unread: !item.is_read }"
          shadow="never"
        >
          <div class="card-top">
            <div class="card-title-row">
              <el-tag :type="item.type === 'org_invite' ? 'warning' : 'primary'" size="small">
                {{ item.type === 'org_invite' ? '组织邀请' : '系统公告' }}
              </el-tag>
              <span class="title">{{ item.title }}</span>
              <el-tag v-if="!item.is_read" type="danger" size="small" effect="plain">未读</el-tag>
            </div>
            <span class="time">{{ formatTime(item.created_at) }}</span>
          </div>

          <p class="content">{{ item.content }}</p>

          <!-- 组织邀请：待处理时可操作，否则显示结果 -->
          <div v-if="item.type === 'org_invite'" class="invite-actions">
            <template v-if="item.invite_status === 'pending'">
              <el-button
                type="primary"
                size="small"
                :loading="actingId === item.id"
                @click="handleAccept(item)"
              >
                同意
              </el-button>
              <el-button
                size="small"
                :loading="actingId === item.id"
                @click="handleReject(item)"
              >
                拒绝
              </el-button>
            </template>
            <el-tag v-else :type="inviteTagType(item.invite_status)" size="small">
              {{ inviteStatusLabel(item.invite_status) }}
            </el-tag>
          </div>

          <div v-if="!item.is_read" class="read-action">
            <el-button link type="primary" size="small" @click="handleRead(item)">标为已读</el-button>
          </div>
        </el-card>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import AppHeader from '@/components/AppHeader.vue'
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from '@/api/notifications'
import { acceptInvite, rejectInvite } from '@/api/orgs'
import { useAuthStore } from '@/stores/auth'
import { useNotificationStore } from '@/stores/notification'
import type { NotificationItem } from '@/types/notification'

const auth = useAuthStore()
const notification = useNotificationStore()

const items = ref<NotificationItem[]>([])
const loading = ref(false)
const filter = ref<'all' | 'unread'>('all')
const actingId = ref<number | null>(null)

/** 从异常中取出后端返回的 detail */
function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString()
}

function inviteStatusLabel(status?: string | null): string {
  const map: Record<string, string> = {
    pending: '待处理',
    accepted: '已同意',
    rejected: '已拒绝',
    revoked: '已撤销',
    expired: '已过期',
  }
  return status ? (map[status] ?? status) : '已失效'
}

function inviteTagType(status?: string | null): 'success' | 'danger' | 'info' | 'warning' {
  if (status === 'accepted') return 'success'
  if (status === 'rejected') return 'danger'
  if (status === 'pending') return 'warning'
  return 'info'
}

/** 加载通知列表 */
async function loadNotifications(): Promise<void> {
  loading.value = true
  try {
    const { data } = await listNotifications({ unread_only: filter.value === 'unread' })
    items.value = data
  } catch (error) {
    ElMessage.error(errorDetail(error, '通知加载失败'))
  } finally {
    loading.value = false
  }
}

/** 取出邀请通知对应的 invite_id */
function getInviteId(item: NotificationItem): number | null {
  const payload = item.payload ?? {}
  const raw = payload.invite_id
  return typeof raw === 'number' ? raw : null
}

/** 同意邀请 */
async function handleAccept(item: NotificationItem): Promise<void> {
  const inviteId = getInviteId(item)
  if (inviteId === null) return
  actingId.value = item.id
  try {
    await acceptInvite(inviteId)
    ElMessage.success('已同意邀请，成功加入组织')
    await Promise.all([
      loadNotifications(),
      notification.refreshUnread(),
      auth.reloadOrganizations(),
    ])
  } catch (error) {
    ElMessage.error(errorDetail(error, '处理邀请失败'))
  } finally {
    actingId.value = null
  }
}

/** 拒绝邀请 */
async function handleReject(item: NotificationItem): Promise<void> {
  const inviteId = getInviteId(item)
  if (inviteId === null) return
  actingId.value = item.id
  try {
    await rejectInvite(inviteId)
    ElMessage.success('已拒绝邀请')
    await Promise.all([loadNotifications(), notification.refreshUnread()])
  } catch (error) {
    ElMessage.error(errorDetail(error, '处理邀请失败'))
  } finally {
    actingId.value = null
  }
}

/** 单条标为已读 */
async function handleRead(item: NotificationItem): Promise<void> {
  try {
    await markNotificationRead(item.id)
    await Promise.all([loadNotifications(), notification.refreshUnread()])
  } catch (error) {
    ElMessage.error(errorDetail(error, '操作失败'))
  }
}

/** 全部标为已读 */
async function handleReadAll(): Promise<void> {
  try {
    await markAllNotificationsRead()
    ElMessage.success('已全部标为已读')
    await Promise.all([loadNotifications(), notification.refreshUnread()])
  } catch (error) {
    ElMessage.error(errorDetail(error, '操作失败'))
  }
}

watch(filter, () => {
  loadNotifications()
})

onMounted(async () => {
  await auth.ensureContext()
  await Promise.all([loadNotifications(), notification.refreshUnread()])
})
</script>

<style scoped>
.page-container {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}

.page-main {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.page-title {
  margin: 0;
  font-size: 18px;
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.notification-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 120px;
}

.notification-card.unread {
  border-left: 3px solid #409eff;
}

.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.card-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.title {
  font-weight: 600;
}

.time {
  color: #909399;
  font-size: 12px;
  white-space: nowrap;
}

.content {
  margin: 12px 0 8px;
  color: #303133;
  white-space: pre-wrap;
  word-break: break-word;
}

.invite-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}

.read-action {
  margin-top: 8px;
  text-align: right;
}
</style>
