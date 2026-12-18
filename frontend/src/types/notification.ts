/** 通知类型：组织邀请 / 系统公告（预留） */
export type NotificationType = 'org_invite' | 'system_announcement'

/** 站内通知 */
export interface NotificationItem {
  id: number
  type: NotificationType
  title: string
  content: string
  payload: Record<string, unknown> | null
  is_read: boolean
  read_at: string | null
  /** 仅 org_invite 类型返回：邀请当前状态 */
  invite_status?: string | null
  created_at: string
}

/** 未读通知数量 */
export interface UnreadCount {
  count: number
}
