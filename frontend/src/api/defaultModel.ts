import http from './http'
import type { PageResponse } from '@/types/admin'
import type {
  AdminAdjustmentItem,
  AdminDefaultModel,
  AdminDefaultModelUpdate,
  AdminQuotaAdjustResult,
  AdminUsageLogItem,
  AdminUserQuotaItem,
  AdminUserQuotaUpdate,
  DefaultModelStatus,
  QuotaPolicy,
  QuotaPolicyPayload,
} from '@/types/defaultModel'

/** 管理端：查看全局默认模型配置 */
export function getAdminDefaultModel() {
  return http.get<AdminDefaultModel>('/admin/default-model')
}

/** 管理端：新增 / 更新全局默认模型配置 */
export function updateAdminDefaultModel(data: AdminDefaultModelUpdate) {
  return http.put<AdminDefaultModel>('/admin/default-model', data)
}

/** 管理端：清空全局默认模型配置 */
export function clearAdminDefaultModel() {
  return http.delete<void>('/admin/default-model')
}

/** 管理端：查看全局默认额度策略 */
export function getQuotaPolicy() {
  return http.get<QuotaPolicy>('/admin/default-model/quota-policy')
}

/** 管理端：全量覆盖全局默认额度策略 */
export function updateQuotaPolicy(data: QuotaPolicyPayload) {
  return http.put<QuotaPolicy>('/admin/default-model/quota-policy', data)
}

/** 管理端：用户额度列表 */
export function listUserQuotas(params: {
  page?: number
  page_size?: number
  keyword?: string
}) {
  return http.get<PageResponse<AdminUserQuotaItem>>('/admin/default-model/user-quotas', {
    params,
  })
}

/** 管理端：设置用户自定义额度（整行覆盖） */
export function updateUserQuota(userId: number, data: AdminUserQuotaUpdate) {
  return http.put<AdminUserQuotaItem>(`/admin/default-model/user-quotas/${userId}`, data)
}

/** 管理端：恢复用户跟随全局额度 */
export function resetUserQuota(userId: number) {
  return http.delete<void>(`/admin/default-model/user-quotas/${userId}`)
}

/** 管理端：赠送通用余量 */
export function grantQuota(userId: number, data: { tokens: number; remark?: string | null }) {
  return http.post<AdminQuotaAdjustResult>(
    `/admin/default-model/user-quotas/${userId}/grant`,
    data,
  )
}

/** 管理端：充值通用余量 */
export function rechargeQuota(userId: number, data: { tokens: number; remark?: string | null }) {
  return http.post<AdminQuotaAdjustResult>(
    `/admin/default-model/user-quotas/${userId}/recharge`,
    data,
  )
}

/** 管理端：清零用户已用量 */
export function resetUsage(
  userId: number,
  data: { scope: 'daily' | 'monthly' | 'total' | 'all'; remark?: string | null },
) {
  return http.post<AdminQuotaAdjustResult>(
    `/admin/default-model/user-quotas/${userId}/reset-usage`,
    data,
  )
}

/** 管理端：用户用量流水 */
export function listUsageLogs(
  userId: number,
  params: { page?: number; page_size?: number; include_rolled_back?: boolean },
) {
  return http.get<PageResponse<AdminUsageLogItem>>(
    `/admin/default-model/user-quotas/${userId}/usage-logs`,
    { params },
  )
}

/** 管理端：回滚单条用量流水 */
export function rollbackUsage(
  userId: number,
  logId: number,
  data: { remark?: string | null },
) {
  return http.post<AdminQuotaAdjustResult>(
    `/admin/default-model/user-quotas/${userId}/usage-logs/${logId}/rollback`,
    data,
  )
}

/** 管理端：用户额度调整流水 */
export function listAdjustments(
  userId: number,
  params: { page?: number; page_size?: number },
) {
  return http.get<PageResponse<AdminAdjustmentItem>>(
    `/admin/default-model/user-quotas/${userId}/adjustments`,
    { params },
  )
}

/** 用户端：查看自己使用系统默认模型的额度状态 */
export function getDefaultModelStatus() {
  return http.get<DefaultModelStatus>('/default-model/status')
}
