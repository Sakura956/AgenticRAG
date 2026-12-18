/** 组织成员角色 */
export type OrganizationRole = 'owner' | 'member'

/** 邀请状态 */
export type InviteStatus = 'pending' | 'accepted' | 'rejected' | 'revoked' | 'expired'

/** 组织信息 */
export interface Organization {
  id: number
  name: string
  owner_id: number
  my_role: OrganizationRole | null
  created_at: string
  updated_at: string
}

/** 组织成员 */
export interface OrganizationMember {
  id: number
  user_id: number
  email: string
  nickname: string
  role: OrganizationRole
  status: string
  joined_at: string
}

/** 组织邀请记录 */
export interface OrganizationInvite {
  id: number
  org_id: number
  inviter_id: number
  invitee_user_id: number
  invitee_email: string
  role: OrganizationRole
  status: InviteStatus
  expires_at: string
  responded_at: string | null
  created_at: string
}
