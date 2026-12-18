import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

// 扩展路由 meta 的类型，让 requiresAuth / title 有类型提示
declare module 'vue-router' {
  interface RouteMeta {
    title?: string
    requiresAuth?: boolean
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
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

// 全局前置守卫：未登录访问受保护页面 → 跳转登录页
router.beforeEach((to) => {
  const auth = useAuthStore()

  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  // 已登录访问登录页 → 直接进入知识库页
  if (to.name === 'login' && auth.isAuthenticated) {
    return { name: 'kb' }
  }
  return true
})

export default router