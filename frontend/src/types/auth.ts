/** 用户信息（后端返回，不含密码等敏感字段） */
export interface User {
  id: number
  email: string
  created_at: string
}

/** 登录 / 注册请求体 */
export interface LoginRequest {
  email: string
  password: string
}

export interface RegisterRequest {
  email: string
  password: string
}

/** 登录成功返回的令牌 */
export interface TokenResponse {
  access_token: string
  token_type: string
}