<template>
  <div class="page-container">
    <AppHeader />

    <main class="page-main">
      <div class="toolbar">
        <h2 class="page-title">组织管理</h2>
        <el-button type="primary" @click="createDialogVisible = true">创建组织</el-button>
      </div>

      <el-empty v-if="auth.organizations.length === 0" description="还没有加入或创建组织">
        <el-button type="primary" @click="createDialogVisible = true">创建组织</el-button>
      </el-empty>

      <template v-else>
        <div class="org-switch">
          <span class="label">查看组织：</span>
          <el-select v-model="selectedOrgId" class="org-select" placeholder="选择组织">
            <el-option
              v-for="org in auth.organizations"
              :key="org.id"
              :label="org.name"
              :value="org.id"
            />
          </el-select>
          <el-tag v-if="currentOrg" :type="isOwner ? 'danger' : 'info'" size="small">
            {{ roleLabel(currentOrg.my_role) }}
          </el-tag>
        </div>

        <el-card v-if="currentOrg" class="section-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span>组织信息</span>
              <div class="card-actions">
                <template v-if="isOwner">
                  <el-button link type="primary" size="small" @click="openEditName">
                    修改名称
                  </el-button>
                  <el-button link type="danger" size="small" @click="handleDissolve">
                    解散组织
                  </el-button>
                </template>
                <el-button v-else link type="warning" size="small" @click="handleLeave">
                  退出组织
                </el-button>
              </div>
            </div>
          </template>
          <el-descriptions :column="2" border>
            <el-descriptions-item label="组织名称">{{ currentOrg.name }}</el-descriptions-item>
            <el-descriptions-item label="组织 ID">{{ currentOrg.id }}</el-descriptions-item>
            <el-descriptions-item label="我的角色">
              {{ roleLabel(currentOrg.my_role) }}
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">
              {{ formatTime(currentOrg.created_at) }}
            </el-descriptions-item>
          </el-descriptions>
        </el-card>

        <el-card v-if="currentOrg" class="section-card" shadow="never">
          <template #header>组织成员</template>
          <el-table :data="members" v-loading="membersLoading" border>
            <el-table-column prop="nickname" label="昵称" min-width="140" />
            <el-table-column prop="email" label="邮箱" min-width="200" />
            <el-table-column label="角色" width="120">
              <template #default="{ row }">
                <el-tag :type="row.role === 'owner' ? 'danger' : 'info'" size="small">
                  {{ roleLabel(row.role) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="加入时间" width="190">
              <template #default="{ row }">{{ formatTime(row.joined_at) }}</template>
            </el-table-column>
            <el-table-column v-if="isOwner" label="操作" width="110">
              <template #default="{ row }">
                <el-button
                  v-if="row.role !== 'owner' && row.user_id !== auth.userId"
                  link
                  type="danger"
                  size="small"
                  @click="handleRemoveMember(row)"
                >
                  移除
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-card v-if="currentOrg && isOwner" class="section-card" shadow="never">
          <template #header>邀请成员</template>
          <div class="invite-form">
            <el-input
              v-model="inviteEmail"
              class="invite-input"
              placeholder="输入已注册用户的邮箱"
              clearable
              @keyup.enter="handleInvite"
            />
            <el-button type="primary" :loading="inviting" @click="handleInvite">
              发送邀请
            </el-button>
            <span class="hint">仅支持邀请已注册用户，对方将在个人通知中心收到邀请并确认</span>
          </div>

          <el-table :data="invites" v-loading="invitesLoading" border>
            <el-table-column prop="invitee_email" label="被邀请人邮箱" min-width="200" />
            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <el-tag :type="inviteTagType(row.status)" size="small">
                  {{ inviteStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="180">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="过期时间" width="180">
              <template #default="{ row }">{{ formatTime(row.expires_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="100">
              <template #default="{ row }">
                <el-button
                  v-if="row.status === 'pending'"
                  link
                  type="danger"
                  size="small"
                  @click="handleRevoke(row)"
                >
                  撤销
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </template>
    </main>

    <!-- 创建组织弹窗 -->
    <el-dialog v-model="createDialogVisible" title="创建组织" width="440px">
      <el-form label-width="90px" @submit.prevent>
        <el-form-item label="组织名称" required>
          <el-input v-model="newOrgName" maxlength="100" placeholder="请输入组织名称" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleCreateOrg">创建</el-button>
      </template>
    </el-dialog>

    <!-- 修改组织名称弹窗 -->
    <el-dialog v-model="renameDialogVisible" title="修改组织名称" width="440px">
      <el-form label-width="90px" @submit.prevent>
        <el-form-item label="组织名称" required>
          <el-input v-model="renameValue" maxlength="100" placeholder="请输入组织名称" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="renameDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="renaming" @click="handleRename">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import AppHeader from '@/components/AppHeader.vue'
import {
  createInvite,
  createOrganization,
  dissolveOrganization,
  leaveOrganization,
  listInvites,
  listMembers,
  removeMember,
  revokeInvite,
  updateOrganization,
} from '@/api/orgs'
import { useAuthStore } from '@/stores/auth'
import type {
  InviteStatus,
  OrganizationInvite,
  OrganizationMember,
  OrganizationRole,
} from '@/types/organization'

const auth = useAuthStore()

const selectedOrgId = ref<number | null>(null)
const members = ref<OrganizationMember[]>([])
const invites = ref<OrganizationInvite[]>([])
const membersLoading = ref(false)
const invitesLoading = ref(false)

const createDialogVisible = ref(false)
const newOrgName = ref('')
const creating = ref(false)

const renameDialogVisible = ref(false)
const renameValue = ref('')
const renaming = ref(false)

const inviteEmail = ref('')
const inviting = ref(false)

/** 当前页面查看的组织 */
const currentOrg = computed(() =>
  auth.organizations.find((org) => org.id === selectedOrgId.value) ?? null,
)

/** 当前查看组织的管理员身份 */
const isOwner = computed(() => currentOrg.value?.my_role === 'owner')

/** 从异常中取出后端返回的 detail */
function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString()
}

function roleLabel(role: OrganizationRole | null): string {
  if (role === 'owner') return '组织管理员'
  if (role === 'member') return '成员'
  return '-'
}

function inviteStatusLabel(status: InviteStatus | string): string {
  const map: Record<string, string> = {
    pending: '待处理',
    accepted: '已同意',
    rejected: '已拒绝',
    revoked: '已撤销',
    expired: '已过期',
  }
  return map[status] ?? status
}

function inviteTagType(status: InviteStatus | string): 'warning' | 'success' | 'info' | 'danger' {
  if (status === 'pending') return 'warning'
  if (status === 'accepted') return 'success'
  if (status === 'rejected') return 'danger'
  return 'info'
}

/** 加载当前组织的成员与邀请列表 */
async function loadOrgDetail(): Promise<void> {
  if (!currentOrg.value) {
    members.value = []
    invites.value = []
    return
  }
  const orgId = currentOrg.value.id
  membersLoading.value = true
  try {
    members.value = (await listMembers(orgId)).data
  } catch (error) {
    ElMessage.error(errorDetail(error, '成员列表加载失败'))
  } finally {
    membersLoading.value = false
  }
  if (isOwner.value) {
    invitesLoading.value = true
    try {
      invites.value = (await listInvites(orgId)).data
    } catch (error) {
      ElMessage.error(errorDetail(error, '邀请列表加载失败'))
    } finally {
      invitesLoading.value = false
    }
  } else {
    invites.value = []
  }
}

/** 创建组织 */
async function handleCreateOrg(): Promise<void> {
  const name = newOrgName.value.trim()
  if (!name) {
    ElMessage.warning('请输入组织名称')
    return
  }
  creating.value = true
  try {
    const { data } = await createOrganization(name)
    await auth.reloadOrganizations()
    selectedOrgId.value = data.id
    newOrgName.value = ''
    createDialogVisible.value = false
    ElMessage.success('组织创建成功，你是组织管理员')
  } catch (error) {
    ElMessage.error(errorDetail(error, '创建组织失败'))
  } finally {
    creating.value = false
  }
}

function openEditName(): void {
  renameValue.value = currentOrg.value?.name ?? ''
  renameDialogVisible.value = true
}

/** 修改组织名称 */
async function handleRename(): Promise<void> {
  if (!currentOrg.value) return
  const name = renameValue.value.trim()
  if (!name) {
    ElMessage.warning('请输入组织名称')
    return
  }
  renaming.value = true
  try {
    await updateOrganization(currentOrg.value.id, name)
    await auth.reloadOrganizations()
    renameDialogVisible.value = false
    ElMessage.success('组织名称已更新')
  } catch (error) {
    ElMessage.error(errorDetail(error, '修改组织名称失败'))
  } finally {
    renaming.value = false
  }
}

/** 解散组织 */
async function handleDissolve(): Promise<void> {
  if (!currentOrg.value) return
  try {
    await ElMessageBox.confirm(
      '解散后组织知识库将被删除，所有成员将失去访问权限（个人知识库不受影响）。确定解散吗？',
      '解散组织',
      { type: 'warning', confirmButtonText: '确定解散', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await dissolveOrganization(currentOrg.value.id)
    await auth.reloadOrganizations()
    ElMessage.success('组织已解散')
  } catch (error) {
    ElMessage.error(errorDetail(error, '解散组织失败'))
  }
}

/** 退出组织 */
async function handleLeave(): Promise<void> {
  if (!currentOrg.value) return
  try {
    await ElMessageBox.confirm('退出后将无法访问该组织的知识库，确定退出吗？', '退出组织', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await leaveOrganization(currentOrg.value.id)
    await auth.reloadOrganizations()
    ElMessage.success('已退出组织')
  } catch (error) {
    ElMessage.error(errorDetail(error, '退出组织失败'))
  }
}

/** 移除成员 */
async function handleRemoveMember(member: OrganizationMember): Promise<void> {
  if (!currentOrg.value) return
  try {
    await ElMessageBox.confirm(`确定将 ${member.email} 移出组织吗？`, '移除成员', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await removeMember(currentOrg.value.id, member.user_id)
    ElMessage.success('成员已移除')
    await loadOrgDetail()
  } catch (error) {
    ElMessage.error(errorDetail(error, '移除成员失败'))
  }
}

/** 邀请已注册用户 */
async function handleInvite(): Promise<void> {
  if (!currentOrg.value) return
  const email = inviteEmail.value.trim()
  if (!email) {
    ElMessage.warning('请输入被邀请人邮箱')
    return
  }
  inviting.value = true
  try {
    await createInvite(currentOrg.value.id, email)
    inviteEmail.value = ''
    ElMessage.success('邀请已发送，对方将在通知中心收到提醒')
    await loadOrgDetail()
  } catch (error) {
    ElMessage.error(errorDetail(error, '邀请失败'))
  } finally {
    inviting.value = false
  }
}

/** 撤销邀请 */
async function handleRevoke(invite: OrganizationInvite): Promise<void> {
  if (!currentOrg.value) return
  try {
    await ElMessageBox.confirm(`确定撤销对 ${invite.invitee_email} 的邀请吗？`, '撤销邀请', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await revokeInvite(currentOrg.value.id, invite.id)
    ElMessage.success('邀请已撤销')
    await loadOrgDetail()
  } catch (error) {
    ElMessage.error(errorDetail(error, '撤销邀请失败'))
  }
}

watch(selectedOrgId, () => {
  loadOrgDetail()
})

watch(
  () => auth.organizations.map((o) => o.id),
  (ids) => {
    if (selectedOrgId.value === null || !ids.includes(selectedOrgId.value)) {
      selectedOrgId.value = auth.currentOrgId ?? ids[0] ?? null
    }
  },
)

onMounted(async () => {
  await auth.ensureContext()
  selectedOrgId.value = auth.currentOrgId ?? auth.organizations[0]?.id ?? null
  await loadOrgDetail()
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

.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.page-title {
  margin: 0;
  font-size: 18px;
}

.org-switch {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.org-switch .label {
  color: #606266;
  font-size: 14px;
}

.org-select {
  width: 240px;
}

.section-card {
  margin-bottom: 16px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-actions {
  display: flex;
  gap: 8px;
}

.invite-form {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}

.invite-input {
  width: 260px;
}

.hint {
  color: #909399;
  font-size: 12px;
}
</style>
