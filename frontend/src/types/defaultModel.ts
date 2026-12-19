/** 全局默认模型配置（管理端，api_key 仅返回脱敏值） */
export interface AdminDefaultModel {
  configured: boolean
  base_url: string | null
  model_name: string | null
  api_key_masked: string | null
  updated_by: number | null
  updated_by_email: string | null
  updated_at: string | null
}

/** 更新全局默认模型请求体 */
export interface AdminDefaultModelUpdate {
  base_url: string
  model_name: string
  /** 首次必填；更新时留空 / null 表示保持原值 */
  api_key?: string | null
}

/** 三个维度的额度限制（null 表示不限制） */
export interface QuotaLimits {
  daily_limit_tokens: number | null
  monthly_limit_tokens: number | null
  total_limit_tokens: number | null
}

/** 全局默认额度策略 */
export interface QuotaPolicy extends QuotaLimits {
  updated_by: number | null
  updated_at: string | null
}

/** 全局默认额度策略更新请求体（全量覆盖） */
export type QuotaPolicyPayload = QuotaLimits

/** 用户自定义额度更新请求体（整行覆盖） */
export type AdminUserQuotaUpdate = QuotaLimits

/** 管理端用户额度条目 */
export interface AdminUserQuotaItem {
  user_id: number
  email: string
  nickname: string
  role: string
  quota_mode: 'inherit' | 'custom'
  custom: QuotaLimits | null
  effective: QuotaLimits
  usage: {
    daily_used_tokens: number
    monthly_used_tokens: number
    total_used_tokens: number
  }
  remaining: {
    daily_remaining_tokens: number | null
    monthly_remaining_tokens: number | null
    total_remaining_tokens: number | null
  }
  blocked: boolean
}

/** 赠送 / 充值 / 清零 / 回滚后的响应 */
export interface AdminQuotaAdjustResult {
  quota: AdminUserQuotaItem
  adjustment_id: number
}

/** 用量流水条目 */
export interface AdminUsageLogItem {
  id: number
  model_name: string | null
  conversation_id: number | null
  request_mode: string
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  is_estimated: boolean
  stat_date: string
  stat_month: string
  is_rolled_back: boolean
  rolled_back_at: string | null
  created_at: string
}

/** 额度调整流水条目 */
export interface AdminAdjustmentItem {
  id: number
  user_id: number
  operator_id: number
  operator_email: string | null
  action: string
  tokens: number
  target_usage_log_id: number | null
  scope: string | null
  remark: string | null
  detail: Record<string, unknown> | null
  created_at: string
}

/** 单个维度的额度状态（用户端） */
export interface QuotaDimensionStatus {
  limit: number | null
  used: number
  remaining: number | null
  reset_at: string | null
}

/** 当前用户使用系统默认模型的额度状态 */
export interface DefaultModelStatus {
  configured: boolean
  model_name: string | null
  using_default: boolean
  exempt: boolean
  daily: QuotaDimensionStatus
  monthly: QuotaDimensionStatus
  total: QuotaDimensionStatus
  blocked: boolean
  blocked_reason: string | null
}

/** 对话返回 / SSE done 中的额度摘要 */
export interface QuotaSnapshot {
  daily_remaining: number | null
  monthly_remaining: number | null
  total_remaining: number | null
  blocked: boolean
}

/** 模型来源 */
export type ModelSource = 'personal' | 'org' | 'system_default'
