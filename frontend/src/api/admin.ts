import http from './http'
import type {
  AdminOrgDetail,
  AdminOrgItem,
  AdminOverview,
  AdminUserDetail,
  AdminUserItem,
  PageResponse,
} from '@/types/admin'
import type { UserRole } from '@/types/auth'

/** 用户列表查询参数 */
export interface AdminUserQuery {
  page?: number
  page_size?: number
  keyword?: string
  role?: UserRole | ''
  include_deleted?: boolean
}

/** 组织列表查询参数 */
export interface AdminOrgQuery {
  page?: number
  page_size?: number
  keyword?: string
  include_deleted?: boolean
}

/** 系统概览 */
export function getOverview() {
  return http.get<AdminOverview>('/admin/overview')
}

/** 用户分页列表 */
export function listUsers(params: AdminUserQuery) {
  return http.get<PageResponse<AdminUserItem>>('/admin/users', { params })
}

/** 用户详情 */
export function getUserDetail(userId: number) {
  return http.get<AdminUserDetail>(`/admin/users/${userId}`)
}

/** 组织分页列表 */
export function listOrganizations(params: AdminOrgQuery) {
  return http.get<PageResponse<AdminOrgItem>>('/admin/organizations', { params })
}

/** 组织详情 */
export function getOrganizationDetail(orgId: number) {
  return http.get<AdminOrgDetail>(`/admin/organizations/${orgId}`)
}
