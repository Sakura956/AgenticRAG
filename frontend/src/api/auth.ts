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