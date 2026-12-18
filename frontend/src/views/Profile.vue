<template>
  <div class="page-container">
    <AppHeader />

    <main class="page-main">
      <div class="profile-wrapper">
        <div class="page-heading">
          <h2 class="page-title">个人信息</h2>
          <span class="subtitle">管理你的个人资料与账号信息</span>
        </div>

        <!-- 头像区域：当前展示昵称首字，预留后续上传头像能力 -->
        <el-card class="section-card" shadow="never">
          <template #header>头像</template>
          <div class="avatar-row">
            <el-avatar :size="64" class="avatar">{{ avatarText }}</el-avatar>
            <div class="avatar-actions">
              <el-button disabled>更换头像</el-button>
              <span class="hint">头像上传功能已预留，后续版本开放</span>
            </div>
          </div>
        </el-card>

        <!-- 基本信息：昵称可编辑，其他字段只读；后续新增资料可继续扩展表单项 -->
        <el-card class="section-card" shadow="never">
          <template #header>基本信息</template>
          <el-form label-width="90px" @submit.prevent>
            <el-form-item label="昵称" required>
              <el-input
                v-model="nickname"
                maxlength="50"
                show-word-limit
                placeholder="请输入昵称"
                @keyup.enter="handleSave"
              />
            </el-form-item>
            <el-form-item label="邮箱">
              <el-input :model-value="auth.email" disabled />
              <div class="field-hint">邮箱为登录账号，暂不支持修改</div>
            </el-form-item>
            <el-form-item label="用户 ID">
              <el-input :model-value="String(auth.userId)" disabled />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="saving" @click="handleSave">保存修改</el-button>
            </el-form-item>
          </el-form>
        </el-card>

        <!-- 更多资料区域：为头像、个人简介等后续扩展预留位置 -->
        <el-card class="section-card" shadow="never">
          <template #header>更多资料</template>
          <div class="reserved-content">
            <span class="hint">头像、个人简介等更多资料项将在后续版本逐步开放。</span>
          </div>
        </el-card>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'

import AppHeader from '@/components/AppHeader.vue'
import { updateProfile } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const nickname = ref('')
const saving = ref(false)

/** 头像占位文本：取昵称 / 邮箱首字符 */
const avatarText = computed(() => {
  const source = (nickname.value || auth.nickname || auth.email || '?').trim()
  return source.slice(0, 1).toUpperCase()
})

/** 从异常中取出后端返回的 detail */
function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string }
    return first?.msg ?? fallback
  }
  return fallback
}

/** 保存个人信息（当前仅昵称） */
async function handleSave(): Promise<void> {
  const value = nickname.value.trim()
  if (!value) {
    ElMessage.warning('昵称不能为空')
    return
  }
  if (value === auth.nickname) {
    ElMessage.info('昵称未发生变化')
    return
  }
  saving.value = true
  try {
    const { data } = await updateProfile({ nickname: value })
    auth.setNickname(data.nickname)
    nickname.value = data.nickname
    ElMessage.success('昵称已更新')
  } catch (error) {
    ElMessage.error(errorDetail(error, '保存失败'))
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await auth.ensureContext()
  nickname.value = auth.nickname || auth.email.split('@')[0]
})
</script>

<style scoped>
.page-container {
  display: flex;
  flex-direction: column;
  height: 100vh;
  overflow: hidden;
}

.page-main {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.profile-wrapper {
  max-width: 720px;
  margin: 0 auto;
}

.page-heading {
  display: flex;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 16px;
}

.page-title {
  margin: 0;
  font-size: 18px;
}

.subtitle {
  color: #909399;
  font-size: 13px;
}

.section-card {
  margin-bottom: 16px;
}

.avatar-row {
  display: flex;
  align-items: center;
  gap: 20px;
}

.avatar {
  background-color: #409eff;
  color: #fff;
  font-size: 26px;
  font-weight: 600;
  flex-shrink: 0;
}

.avatar-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.hint {
  color: #909399;
  font-size: 12px;
}

.field-hint {
  margin-top: 4px;
  color: #909399;
  font-size: 12px;
  width: 100%;
}

.reserved-content {
  padding: 8px 0;
}
</style>
