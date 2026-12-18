/** 文档解析 / 入库状态 */
export type ParseStatus = 'pending' | 'processing' | 'indexed' | 'failed'

/** 文档（后端返回） */
export interface DocumentItem {
  id: number
  user_id?: number
  org_id?: number | null
  scope?: 'personal' | 'org'
  /** 上传者昵称 / 邮箱（后端附带） */
  uploader_nickname?: string | null
  uploader_email?: string | null
  folder_id: number | null
  filename: string
  file_ext: string
  file_size: number
  file_hash: string
  parse_status: ParseStatus
  chunk_count: number
  indexed_at: string | null
  created_at: string
  updated_at: string
}
