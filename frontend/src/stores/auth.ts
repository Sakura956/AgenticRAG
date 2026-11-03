import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

// Token 在 localStorage 中的 key
const TOKEN_KEY = 'token'
const EMAIL_KEY = 'email'

/**
 * 认证状态：token 持久化到 localStorage，页面刷新后仍保持登录态。
 * 安全边界：前端仅负责展示层隔离，真正的鉴权由后端 JWT 校验保证。
 */
export const useAuthStore = defineStore('auth', () => {
  const token = ref<string>(localStorage.getItem(TOKEN_KEY) ?? '')
  const email = ref<string>(localStorage.getItem(EMAIL_KEY) ?? '')

  /** 是否已登录 */
  const isAuthenticated = computed(() => token.value !== '')

  /** 登录成功后写入 token 与邮箱 */
  function setAuth(newToken: string, userEmail: string): void {
    token.value = newToken
    email.value = userEmail
    localStorage.setItem(TOKEN_KEY, newToken)
    localStorage.setItem(EMAIL_KEY, userEmail)
  }

  /** 退出登录：清空内存与本地存储 */
  function logout(): void {
    token.value = ''
    email.value = ''
    localStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(EMAIL_KEY)
  }

  return { token, email, isAuthenticated, setAuth, logout }
})