import type { UserRole } from '@/types/auth'

/** 统一分页响应结构 */
export interface PageResponse<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

/** 系统概览统计 */
export interface AdminOverview {
  user_total: number
  user_new_7d: number
  user_new_30d: number
  admin_total: number
  org_total: number
  org_deleted_total: number
  document_total: number
  document_indexed_total: number
  chunk_total: number
  conversation_total: number
  message_total: number
  model_config_total: number
}

/** 用户列表条目 */
export interface AdminUserItem {
  id: number
  email: string
  nickname: string
  role: UserRole
  is_deleted: boolean
  org_count: number
  owned_org_count: number
  document_count: number
  last_login_at: string | null
  created_at: string
}

/** 用户个人空间资源统计 */
export interface AdminUserStats {
  folder_count: number
  document_count: number
  document_indexed_count: number
  chunk_count: number
  conversation_count: number
  model_config_count: number
}

/** 用户创建的组织 */
export interface AdminOwnedOrg {
  id: number
  name: string
  is_deleted: boolean
  member_count: number
  document_count: number
  created_at: string
}

/** 用户加入的组织 */
export interface AdminJoinedOrg {
  org_id: number
  org_name: string
  role: string
  status: string
  joined_at: string
}

/** 用户详情 */
export interface AdminUserDetail {
  id: number
  email: string
  nickname: string
  role: UserRole
  is_deleted: boolean
  last_login_at: string | null
  created_at: string
  owned_orgs: AdminOwnedOrg[]
  joined_orgs: AdminJoinedOrg[]
  stats: AdminUserStats
}

/** 组织列表条目 */
export interface AdminOrgItem {
  id: number
  name: string
  is_deleted: boolean
  owner_id: number
  owner_email: string | null
  owner_nickname: string | null
  member_count: number
  document_count: number
  created_at: string
}

/** 组织成员 */
export interface AdminOrgMember {
  user_id: number
  email: string | null
  nickname: string | null
  role: string
  status: string
  joined_at: string
}

/** 组织资源统计 */
export interface AdminOrgStats {
  folder_count: number
  document_count: number
  document_indexed_count: number
  chunk_count: number
  model_config_count: number
}

/** 组织详情 */
export interface AdminOrgDetail {
  id: number
  name: string
  is_deleted: boolean
  owner_id: number
  owner_email: string | null
  owner_nickname: string | null
  created_at: string
  members: AdminOrgMember[]
  stats: AdminOrgStats
}
