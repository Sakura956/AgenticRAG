import { ref } from 'vue'
import { defineStore } from 'pinia'

import { getUnreadCount } from '@/api/notifications'

/** 通知未读数状态：供顶部铃铛与通知页共享 */
export const useNotificationStore = defineStore('notification', () => {
  const unreadCount = ref(0)

  /** 刷新未读数量（未登录时静默清零） */
  async function refreshUnread(): Promise<void> {
    try {
      const { data } = await getUnreadCount()
      unreadCount.value = data.count
    } catch {
      // 未登录或接口异常时不打断页面，保持当前展示
    }
  }

  /** 退出登录时清零 */
  function clear(): void {
    unreadCount.value = 0
  }

  return { unreadCount, refreshUnread, clear }
})
