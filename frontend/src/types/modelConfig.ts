/** 模型配置（后端返回，api_key 已脱敏） */
export interface ModelConfig {
  id: number
  /** 归属组织 id：null 表示个人配置 */
  org_id?: number | null
  label: string
  base_url: string
  api_key_masked: string
  model_name: string
  embedding_model_name: string | null
  embedding_base_url: string | null
  embedding_api_key_masked: string | null
  is_default: boolean
  created_at: string
  updated_at: string
}

/** 创建模型配置请求体（api_key 明文，仅创建时提交） */
export interface ModelConfigCreate {
  label: string
  base_url: string
  api_key: string
  model_name: string
  embedding_model_name?: string | null
  embedding_base_url?: string | null
  embedding_api_key?: string | null
  is_default?: boolean
}

/** 更新模型配置请求体：仅提交需要变更的字段 */
export interface ModelConfigUpdate {
  label?: string
  base_url?: string
  api_key?: string
  model_name?: string
  embedding_model_name?: string | null
  embedding_base_url?: string | null
  embedding_api_key?: string | null
  is_default?: boolean
}