import http from './http'
import type {
  ModelConfig,
  ModelConfigCreate,
  ModelConfigUpdate,
} from '@/types/modelConfig'

/** 模型配置列表 */
export function listModelConfigs() {
  return http.get<ModelConfig[]>('/model-configs')
}

/** 创建模型配置 */
export function createModelConfig(data: ModelConfigCreate) {
  return http.post<ModelConfig>('/model-configs', data)
}

/** 更新模型配置 */
export function updateModelConfig(id: number, data: ModelConfigUpdate) {
  return http.put<ModelConfig>(`/model-configs/${id}`, data)
}

/** 删除模型配置 */
export function deleteModelConfig(id: number) {
  return http.delete<void>(`/model-configs/${id}`)
}