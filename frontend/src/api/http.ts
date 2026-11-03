import axios, { type AxiosError } from 'axios'
import { ElMessage } from 'element-plus'

import router from '@/router'
import { useAuthStore } from '@/stores/auth'

// 后端基础地址，可通过环境变量 VITE_API_BASE_URL 覆盖
const baseURL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

/** 统一的 axios 实例 */
const http = axios.create({
  baseURL,
  timeout: 15000,
})

// 请求拦截器：自动注入 JWT
http.interceptors.request.use((config) => {
  const auth = useAuthStore()
  if (auth.token) {
    config.headers.Authorization = `Bearer ${auth.token}`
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
      auth.logout()
      // 避免在登录页重复跳转
      if (router.currentRoute.value.name !== 'login') {
        router.push({ name: 'login' })
      }
    }
    ElMessage.error(extractErrorMessage(error))
    return Promise.reject(error)
  },
)

export default http