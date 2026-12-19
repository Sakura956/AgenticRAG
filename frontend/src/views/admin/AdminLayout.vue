<template>
  <div class="admin-layout">
    <!-- 左侧菜单 -->
    <aside class="admin-sidebar">
      <div class="admin-brand">系统管理后台</div>
      <el-menu :default-active="route.path" router class="admin-menu">
        <el-menu-item index="/admin/overview">系统概览</el-menu-item>
        <el-menu-item index="/admin/users">用户管理</el-menu-item>
        <el-menu-item index="/admin/organizations">组织管理</el-menu-item>
        <el-menu-item index="/admin/default-model">默认模型与额度</el-menu-item>
      </el-menu>
    </aside>

    <!-- 右侧内容 -->
    <div class="admin-body">
      <header class="admin-header">
        <span class="admin-title">{{ route.meta.title ?? '系统管理后台' }}</span>
        <div class="admin-header-right">
          <span class="admin-user">{{ auth.nickname || auth.email }}</span>
          <el-button link type="primary" @click="goHome">返回主站</el-button>
        </div>
      </header>
      <main class="admin-main">
        <router-view />
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

/** 返回普通用户主站（知识库页） */
function goHome(): void {
  router.push({ name: 'kb' })
}
</script>

<style scoped>
.admin-layout {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

.admin-sidebar {
  width: 200px;
  flex-shrink: 0;
  background-color: #fff;
  border-right: 1px solid #ebeef5;
  display: flex;
  flex-direction: column;
}

.admin-brand {
  height: 56px;
  line-height: 56px;
  text-align: center;
  font-size: 16px;
  font-weight: 600;
  border-bottom: 1px solid #ebeef5;
}

.admin-menu {
  border-right: none;
  flex: 1;
}

.admin-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.admin-header {
  height: 56px;
  padding: 0 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background-color: #fff;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  flex-shrink: 0;
}

.admin-title {
  font-size: 16px;
  font-weight: 600;
}

.admin-header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.admin-user {
  color: #606266;
  font-size: 14px;
}

.admin-main {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}
</style>
