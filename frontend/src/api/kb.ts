import http from './http'
import type { Folder, FolderCreate, FolderUpdate } from '@/types/folder'
import type { DocumentItem } from '@/types/document'

/**
 * 文件夹列表。
 * orgId 不传时跟随全局工作区（拦截器附带 X-Org-Id）；
 * 传 null 强制个人空间（空请求头），传数字强制指定组织（聊天页按范围选择文件夹时使用）。
 */
export function listFolders(orgId?: number | null) {
  if (orgId === undefined) {
    return http.get<Folder[]>('/folders')
  }
  return http.get<Folder[]>('/folders', {
    headers: { 'X-Org-Id': orgId === null ? '' : String(orgId) },
  })
}

/** 创建文件夹 */
export function createFolder(data: FolderCreate) {
  return http.post<Folder>('/folders', data)
}

/** 更新文件夹 */
export function updateFolder(id: number, data: FolderUpdate) {
  return http.put<Folder>(`/folders/${id}`, data)
}

/** 删除文件夹 */
export function deleteFolder(id: number) {
  return http.delete<void>(`/folders/${id}`)
}

/** 文档列表（folder_id 为空时返回全部） */
export function listDocuments(folderId?: number | null) {
  return http.get<DocumentItem[]>('/documents', { params: { folder_id: folderId ?? undefined } })
}

/** 上传文档（FormData），folderId 为空表示根目录 */
export function uploadDocument(file: File, folderId?: number | null) {
  const form = new FormData()
  form.append('file', file)
  if (folderId != null) {
    form.append('folder_id', String(folderId))
  }
  return http.post<DocumentItem>('/documents', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

/** 查询单条文档 */
export function getDocument(id: number) {
  return http.get<DocumentItem>(`/documents/${id}`)
}

/** 删除文档（软删记录 + 后台清理向量与切片） */
export function deleteDocument(id: number) {
  return http.delete<void>(`/documents/${id}`)
}
