import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { getMe } from '@/api/auth'
import { listOrganizations } from '@/api/orgs'
import type { UserRole } from '@/types/auth'
import type { Organization } from '@/types/organization'

// localStorage 持久化 key
const TOKEN_KEY = 'token'
const EMAIL_KEY = 'email'
const NICKNAME_KEY = 'nickname'
const USER_ID_KEY = 'userId'
const ORG_KEY = 'currentOrgId'
const ROLE_KEY = 'role'

/**
 * 认证与工作区状态：token / 用户信息 / 组织列表 / 当前工作区（个人或某个组织）。
 */
export const useAuthStore = defineStore('auth', () => {
  const token = ref<string>(localStorage.getItem(TOKEN_KEY) ?? '')
  const email = ref<string>(localStorage.getItem(EMAIL_KEY) ?? '')
  const nickname = ref<string>(localStorage.getItem(NICKNAME_KEY) ?? '')
  const userId = ref<number>(Number(localStorage.getItem(USER_ID_KEY) ?? 0))
  // 平台级角色（仅用于前端展示与路由守卫，真正权限由后端实时查库校验）
  const role = ref<UserRole>((localStorage.getItem(ROLE_KEY) as UserRole | null) ?? 'user')
  const organizations = ref<Organization[]>([])
  // 当前工作区：null 表示个人空间，数字表示组织 id
  const storedOrgRaw = localStorage.getItem(ORG_KEY)
  const currentOrgId = ref<number | null>(storedOrgRaw ? Number(storedOrgRaw) : null)

  // 上下文是否已加载（避免多个页面重复请求）
  let contextLoaded = false
  let loadingPromise: Promise<void> | null = null

  /** 是否已登录 */
  const isAuthenticated = computed(() => token.value !== '')

  /** 是否系统超级管理员 */
  const isAdmin = computed(() => role.value === 'super_admin')

  /** 当前组织对象 */
  const currentOrganization = computed<Organization | null>(() => {
    if (currentOrgId.value === null) return null
    return organizations.value.find((o) => o.id === currentOrgId.value) ?? null
  })

  /** 当前工作区是否为组织管理员 */
  const isOrgOwner = computed(() => currentOrganization.value?.my_role === 'owner')

  /** 登录成功后写入 token 与邮箱 */
  function setAuth(newToken: string, userEmail: string): void {
    token.value = newToken
    email.value = userEmail
    localStorage.setItem(TOKEN_KEY, newToken)
    localStorage.setItem(EMAIL_KEY, userEmail)
    contextLoaded = false
  }

  /** 退出登录：清空内存与本地存储 */
  function logout(): void {
    token.value = ''
    email.value = ''
    nickname.value = ''
    userId.value = 0
    role.value = 'user'
    organizations.value = []
    currentOrgId.value = null
    contextLoaded = false
    loadingPromise = null
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(EMAIL_KEY)
    localStorage.removeItem(NICKNAME_KEY)
    localStorage.removeItem(USER_ID_KEY)
    localStorage.removeItem(ORG_KEY)
    localStorage.removeItem(ROLE_KEY)
  }

  /** 更新本地昵称缓存（个人信息修改成功后调用） */
  function setNickname(value: string): void {
    nickname.value = value
    localStorage.setItem(NICKNAME_KEY, value)
  }

  /** 设置当前工作区（个人空间传 null） */
  function setWorkspace(orgId: number | null): void {
    currentOrgId.value = orgId
    if (orgId === null) {
      localStorage.removeItem(ORG_KEY)
    } else {
      localStorage.setItem(ORG_KEY, String(orgId))
    }
  }

  /** 刷新组织列表，并校验当前选中的组织是否仍然有效 */
  async function reloadOrganizations(): Promise<void> {
    const { data } = await listOrganizations()
    organizations.value = data
    if (
      currentOrgId.value !== null &&
      !data.some((o) => o.id === currentOrgId.value)
    ) {
      setWorkspace(null)
    }
  }

  /** 确保用户信息与组织上下文已加载（幂等） */
  async function ensureContext(): Promise<void> {
    if (!token.value || contextLoaded) return
    if (loadingPromise) return loadingPromise
    loadingPromise = (async () => {
      try {
        const [meResp] = await Promise.all([getMe(), reloadOrganizations()])
        const me = meResp.data
        userId.value = me.id
        email.value = me.email
        nickname.value = me.nickname || me.email.split('@')[0]
        role.value = me.role ?? 'user'
        localStorage.setItem(USER_ID_KEY, String(me.id))
        localStorage.setItem(EMAIL_KEY, me.email)
        localStorage.setItem(NICKNAME_KEY, nickname.value)
        localStorage.setItem(ROLE_KEY, role.value)
        contextLoaded = true
      } finally {
        loadingPromise = null
      }
    })()
    return loadingPromise
  }

  return {
    token,
    email,
    nickname,
    userId,
    role,
    organizations,
    currentOrgId,
    isAuthenticated,
    isAdmin,
    currentOrganization,
    isOrgOwner,
    setAuth,
    logout,
    setNickname,
    setWorkspace,
    reloadOrganizations,
    ensureContext,
  }
})
