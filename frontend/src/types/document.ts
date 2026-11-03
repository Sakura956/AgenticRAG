/** 文档解析 / 入库状态 */
export type ParseStatus = 'pending' | 'processing' | 'indexed' | 'failed'

/** 文档（后端返回） */
export interface DocumentItem {
  id: number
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