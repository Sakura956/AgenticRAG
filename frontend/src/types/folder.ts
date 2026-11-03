/** 文件夹 */
export interface Folder {
  id: number
  name: string
  description: string | null
  created_at: string
  updated_at: string
}

/** 创建文件夹请求体 */
export interface FolderCreate {
  name: string
  description?: string | null
}

/** 更新文件夹请求体 */
export interface FolderUpdate {
  name?: string
  description?: string | null
}