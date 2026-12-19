import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { ElMessage } from 'element-plus'

import { useAuthStore } from '@/stores/auth'

// 扩展路由 meta 的类型，让 requiresAuth / requiresAdmin / title 有类型提示
declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    requiresAuth?: boolean
    // 仅系统超级管理员可访问
    requiresAdmin?: boolean
  }
}

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/kb' },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { title: '登录' },
  },
  {
    path: '/kb',
    name: 'kb',
    component: () => import('@/views/Kb.vue'),
    meta: { title: '知识库', requiresAuth: true },
  },
  {
    path: '/chat',
    name: 'chat',
    component: () => import('@/views/Chat.vue'),
    meta: { title: '对话', requiresAuth: true },
  },
  {
    path: '/settings/models',
    name: 'model-configs',
    component: () => import('@/views/ModelConfigs.vue'),
    meta: { title: '模型配置', requiresAuth: true },
  },
  {
    path: '/organizations',
    name: 'organizations',
    component: () => import('@/views/Organization.vue'),
    meta: { title: '组织管理', requiresAuth: true },
  },
  {
    path: '/profile',
    name: 'profile',
    component: () => import('@/views/Profile.vue'),
    meta: { title: '个人信息', requiresAuth: true },
  },
  {
    path: '/notifications',
    name: 'notifications',
    component: () => import('@/views/Notifications.vue'),
    meta: { title: '通知中心', requiresAuth: true },
  },
  // 系统管理后台：独立布局，仅系统管理员可访问
  {
    path: '/admin',
    component: () => import('@/views/admin/AdminLayout.vue'),
    redirect: '/admin/overview',
    meta: { title: '系统管理后台', requiresAuth: true, requiresAdmin: true },
    children: [
      {
        path: 'overview',
        name: 'admin-overview',
        component: () => import('@/views/admin/AdminOverview.vue'),
        meta: { title: '系统概览', requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'users',
        name: 'admin-users',
        component: () => import('@/views/admin/AdminUsers.vue'),
        meta: { title: '用户管理', requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'organizations',
        name: 'admin-organizations',
        component: () => import('@/views/admin/AdminOrganizations.vue'),
        meta: { title: '组织管理', requiresAuth: true, requiresAdmin: true },
      },
      {
        path: 'default-model',
        name: 'admin-default-model',
        component: () => import('@/views/admin/AdminDefaultModel.vue'),
        meta: { title: '默认模型与额度', requiresAuth: true, requiresAdmin: true },
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

// 全局前置守卫：未登录访问受保护页面 → 跳转登录页；非管理员访问后台 → 回知识库页
router.beforeEach(async (to) => {
  const auth = useAuthStore()

  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  // 已登录访问登录页 → 直接进入知识库页
  if (to.name === 'login' && auth.isAuthenticated) {
    return { name: 'kb' }
  }
  if (to.meta.requiresAdmin) {
    // 刷新页面时先补拉用户信息，避免 role 尚未加载导致误判
    await auth.ensureContext().catch(() => undefined)
    if (!auth.isAdmin) {
      ElMessage.warning('需要系统管理员权限')
      return { name: 'kb' }
    }
  }
  return true
})

export default router
