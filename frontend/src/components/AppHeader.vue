<template>
  <header class="page-header">
    <div class="brand">Agentic RAG 知识库平台</div>
    <nav class="nav">
      <router-link class="nav-link" :to="{ name: 'kb' }">知识库</router-link>
      <router-link class="nav-link" :to="{ name: 'chat' }">对话</router-link>
      <router-link class="nav-link" :to="{ name: 'model-configs' }">模型配置</router-link>
      <router-link class="nav-link" :to="{ name: 'organizations' }">组织</router-link>
      <!-- 系统管理后台入口：仅系统管理员可见（真正权限由后端校验） -->
      <router-link v-if="auth.isAdmin" class="nav-link" :to="{ name: 'admin-overview' }">
        管理后台
      </router-link>
    </nav>
    <div class="header-right">
      <!-- 工作区切换：个人空间 / 已加入的组织 -->
      <el-select
        :model-value="workspaceValue"
        class="workspace-select"
        size="small"
        @change="handleWorkspaceChange"
      >
        <el-option label="个人空间" value="__personal__" />
        <el-option
          v-for="org in auth.organizations"
          :key="org.id"
          :label="`组织：${org.name}`"
          :value="org.id"
        />
      </el-select>
      <el-badge :value="notification.unreadCount" :hidden="notification.unreadCount === 0" :max="99">
        <el-button link type="primary" @click="goNotifications">通知</el-button>
      </el-badge>
      <router-link class="profile-entry" :to="{ name: 'profile' }" :title="`${auth.email}（点击管理个人信息）`">
        {{ auth.nickname || auth.email }}
      </router-link>
      <el-button link type="danger" @click="handleLogout">退出登录</el-button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import { useNotificationStore } from '@/stores/notification'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const notification = useNotificationStore()

// 个人空间用哨兵值，避免 el-select 对 null 的处理差异
const workspaceValue = computed<string | number>(() =>
  auth.currentOrgId === null ? '__personal__' : auth.currentOrgId,
)

let pollTimer: number | undefined

/** 切换工作区并持久化 */
function handleWorkspaceChange(value: string | number): void {
  auth.setWorkspace(value === '__personal__' ? null : Number(value))
}

/** 进入通知中心 */
function goNotifications(): void {
  router.push({ name: 'notifications' })
}

/** 退出登录 */
function handleLogout(): void {
  auth.logout()
  notification.clear()
  router.push({ name: 'login' })
}

/** 窗口聚焦时刷新未读数 */
function handleFocus(): void {
  if (auth.isAuthenticated) {
    notification.refreshUnread()
  }
}

watch(
  () => route.fullPath,
  () => {
    if (auth.isAuthenticated) {
      notification.refreshUnread()
    }
  },
)

onMounted(async () => {
  await auth.ensureContext()
  await notification.refreshUnread()
  pollTimer = window.setInterval(() => {
    if (auth.isAuthenticated) {
      notification.refreshUnread()
    }
  }, 30000)
  window.addEventListener('focus', handleFocus)
})

onUnmounted(() => {
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
  }
  window.removeEventListener('focus', handleFocus)
})
</script>

<style scoped>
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
  white-space: nowrap;
}

.nav {
  display: flex;
  gap: 20px;
  margin-left: 32px;
  flex: 1;
}

.nav-link {
  color: #606266;
  text-decoration: none;
  font-size: 14px;
  padding: 4px 0;
  white-space: nowrap;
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

.workspace-select {
  width: 170px;
}

.profile-entry {
  color: #606266;
  font-size: 14px;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-decoration: none;
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 4px;
  transition: color 0.2s, background-color 0.2s;
}

.profile-entry:hover {
  color: #409eff;
  background-color: #ecf5ff;
}
</style>
