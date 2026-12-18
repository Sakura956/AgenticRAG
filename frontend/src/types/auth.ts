/** 平台级角色：普通用户 / 系统超级管理员 */
export type UserRole = 'user' | 'super_admin'

/** 用户信息（后端返回，不含密码等敏感字段） */
export interface User {
  id: number
  email: string
  /** 用户昵称（缺省为邮箱前缀） */
  nickname: string
  /** 平台级角色 */
  role: UserRole
  /** 最近一次登录成功时间 */
  last_login_at?: string | null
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
  /** 用户昵称：可选，不填默认取邮箱前缀 */
  nickname?: string | null
  /** 注册类型：个人账号 / 创建组织账号 */
  account_type?: 'personal' | 'organization'
  /** 组织名称：仅组织账号必填 */
  org_name?: string | null
}

/** 登录成功返回的令牌 */
export interface TokenResponse {
  access_token: string
  token_type: string
}
