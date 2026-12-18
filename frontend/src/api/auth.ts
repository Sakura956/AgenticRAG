import http from './http'
import type { LoginRequest, RegisterRequest, TokenResponse, User } from '@/types/auth'

/** 用户注册 */
export function register(data: RegisterRequest) {
  return http.post<User>('/auth/register', data)
}

/** 用户登录，返回 JWT */
export function login(data: LoginRequest) {
  return http.post<TokenResponse>('/auth/login', data)
}

/** 当前登录用户 */
export function getMe() {
  return http.get<User>('/auth/me')
}

/** 修改个人信息（昵称；后续可扩展头像等字段） */
export function updateProfile(data: { nickname?: string }) {
  return http.put<User>('/auth/me', data)
}
