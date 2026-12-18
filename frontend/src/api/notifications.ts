import http from './http'
import type { NotificationItem, UnreadCount } from '@/types/notification'

/** 通知列表 */
export function listNotifications(params?: { unread_only?: boolean; limit?: number; offset?: number }) {
  return http.get<NotificationItem[]>('/notifications', { params })
}

/** 未读通知数量（后台轮询请求，失败静默不弹全局提示） */
export function getUnreadCount() {
  return http.get<UnreadCount>('/notifications/unread-count', { silent: true })
}

/** 单条通知标记已读 */
export function markNotificationRead(id: number) {
  return http.post<void>(`/notifications/${id}/read`)
}

/** 全部通知标记已读 */
export function markAllNotificationsRead() {
  return http.post<void>('/notifications/read-all')
}
