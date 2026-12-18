import axios, { type AxiosError } from 'axios'
import { ElMessage } from 'element-plus'

import router from '@/router'
import { useAuthStore } from '@/stores/auth'

// 扩展请求配置：silent=true 时失败不弹全局错误提示（如后台轮询未读数）
declare module 'axios' {
  interface AxiosRequestConfig {
    silent?: boolean
  }
}

// 后端基础地址，可通过环境变量 VITE_API_BASE_URL 覆盖
const baseURL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

/** 统一的 axios 实例 */
const http = axios.create({
  baseURL,
  timeout: 15000,
})

// 请求拦截器：自动注入 JWT 与当前工作区组织头
http.interceptors.request.use((config) => {
  const auth = useAuthStore()
  if (auth.token) {
    config.headers.Authorization = `Bearer ${auth.token}`
  }
  // 调用方显式传了 X-Org-Id（含空字符串表示强制个人空间）时不覆盖；
  // 未显式传且在组织工作区时自动附带 X-Org-Id。
  const headerAccessor = config.headers as unknown as {
    has?: (name: string) => boolean
  }
  const hasExplicitOrgHeader =
    typeof headerAccessor?.has === 'function'
      ? headerAccessor.has('X-Org-Id')
      : Boolean((config.headers as Record<string, unknown>)?.['X-Org-Id'] !== undefined)
  if (!hasExplicitOrgHeader && auth.currentOrgId !== null) {
    config.headers['X-Org-Id'] = String(auth.currentOrgId)
  }
  return config
})

/** 从后端错误响应中提取可读的错误信息 */
function extractErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = (error as AxiosError<{ detail?: unknown }>).response?.data?.detail
    if (typeof detail === 'string') return detail
    // FastAPI 参数校验错误是数组，这里取第一条
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string }
      return first?.msg ?? '请求参数错误'
    }
  }
  return '请求失败，请稍后重试'
}

// 响应拦截器：401 统一跳转登录，其余错误弹出提示
http.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    const auth = useAuthStore()
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      // 登录接口的 401 表示邮箱或密码错误，直接提示后端返回的具体原因；
      // 不能走下方「登录失效」逻辑，否则未持有 token 时错误会被静默吞掉
      if (error.config?.url?.includes('/auth/login')) {
        if (!error.config?.silent) {
          ElMessage.error(extractErrorMessage(error))
        }
        return Promise.reject(error)
      }
      // 只有原本还持有 token 时才提示登录失效；主动退出后残留请求的 401 不弹窗
      const hadToken = Boolean(auth.token)
      auth.logout()
      // 避免在登录页重复跳转
      if (router.currentRoute.value.name !== 'login') {
        router.push({ name: 'login' })
      }
      if (hadToken && !error.config?.silent) {
        ElMessage.error('登录状态已失效，请重新登录')
      }
      return Promise.reject(error)
    }
    // silent 请求（后台轮询等）失败时不弹全局提示
    if (!axios.isAxiosError(error) || !error.config?.silent) {
      ElMessage.error(extractErrorMessage(error))
    }
    return Promise.reject(error)
  },
)

export default http