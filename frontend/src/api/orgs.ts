import http from './http'
import type {
  Organization,
  OrganizationInvite,
  OrganizationMember,
} from '@/types/organization'

/** 我的组织列表 */
export function listOrganizations() {
  return http.get<Organization[]>('/orgs')
}

/** 创建组织并成为 owner */
export function createOrganization(name: string) {
  return http.post<Organization>('/orgs', { name })
}

/** 组织详情 */
export function getOrganization(orgId: number) {
  return http.get<Organization>(`/orgs/${orgId}`)
}

/** 修改组织名称（owner） */
export function updateOrganization(orgId: number, name: string) {
  return http.put<Organization>(`/orgs/${orgId}`, { name })
}

/** 解散组织（owner） */
export function dissolveOrganization(orgId: number) {
  return http.delete<void>(`/orgs/${orgId}`)
}

/** 成员列表 */
export function listMembers(orgId: number) {
  return http.get<OrganizationMember[]>(`/orgs/${orgId}/members`)
}

/** 移除成员（owner） */
export function removeMember(orgId: number, userId: number) {
  return http.delete<void>(`/orgs/${orgId}/members/${userId}`)
}

/** 退出组织（member） */
export function leaveOrganization(orgId: number) {
  return http.post<void>(`/orgs/${orgId}/leave`)
}

/** 邀请已注册用户 */
export function createInvite(orgId: number, inviteeEmail: string) {
  return http.post<OrganizationInvite>(`/orgs/${orgId}/invites`, {
    invitee_email: inviteeEmail,
  })
}

/** 组织邀请列表（owner） */
export function listInvites(orgId: number) {
  return http.get<OrganizationInvite[]>(`/orgs/${orgId}/invites`)
}

/** 撤销邀请（owner） */
export function revokeInvite(orgId: number, inviteId: number) {
  return http.delete<void>(`/orgs/${orgId}/invites/${inviteId}`)
}

/** 同意邀请（被邀请人本人） */
export function acceptInvite(inviteId: number) {
  return http.post<Organization>(`/invites/${inviteId}/accept`)
}

/** 拒绝邀请（被邀请人本人） */
export function rejectInvite(inviteId: number) {
  return http.post<OrganizationInvite>(`/invites/${inviteId}/reject`)
}
