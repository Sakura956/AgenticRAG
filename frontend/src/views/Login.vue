<template>
  <div class="login-page">
    <el-card class="login-card">
      <h1 class="title">Agentic RAG 知识库平台</h1>

      <!-- 登录 / 注册切换 -->
      <el-tabs v-model="activeTab" stretch>
        <!-- 登录 -->
        <el-tab-pane label="登录" name="login">
          <el-form
            ref="loginFormRef"
            :model="loginForm"
            :rules="loginRules"
            label-position="top"
          >
            <el-form-item label="邮箱" prop="email">
              <el-input v-model="loginForm.email" placeholder="请输入邮箱" />
            </el-form-item>
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="loginForm.password"
                type="password"
                show-password
                placeholder="请输入密码"
                @keyup.enter="handleLogin"
              />
            </el-form-item>
            <el-button
              type="primary"
              class="submit-btn"
              :loading="loading"
              @click="handleLogin"
            >
              登录
            </el-button>
          </el-form>
        </el-tab-pane>

        <!-- 注册 -->
        <el-tab-pane label="注册" name="register">
          <el-form
            ref="registerFormRef"
            :model="registerForm"
            :rules="registerRules"
            label-position="top"
          >
            <el-form-item label="邮箱" prop="email">
              <el-input v-model="registerForm.email" placeholder="请输入邮箱" />
            </el-form-item>
            <el-form-item label="昵称" prop="nickname">
              <el-input
                v-model="registerForm.nickname"
                maxlength="50"
                placeholder="选填，不填默认使用邮箱前缀"
              />
            </el-form-item>
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="registerForm.password"
                type="password"
                show-password
                placeholder="至少 6 位"
              />
            </el-form-item>
            <el-form-item label="确认密码" prop="confirmPassword">
              <el-input
                v-model="registerForm.confirmPassword"
                type="password"
                show-password
                placeholder="再次输入密码"
              />
            </el-form-item>
            <el-form-item label="账号类型" prop="account_type">
              <el-radio-group v-model="registerForm.account_type">
                <el-radio value="personal">个人账号</el-radio>
                <el-radio value="organization">创建组织账号</el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item
              v-if="registerForm.account_type === 'organization'"
              label="组织名称"
              prop="org_name"
            >
              <el-input v-model="registerForm.org_name" placeholder="请输入组织名称" maxlength="100" />
            </el-form-item>
            <el-button
              type="primary"
              class="submit-btn"
              :loading="loading"
              @click="handleRegister"
            >
              注册
            </el-button>
          </el-form>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import { login, register } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const activeTab = ref<'login' | 'register'>('login')
const loading = ref(false)

const loginFormRef = ref<FormInstance>()
const registerFormRef = ref<FormInstance>()

/** 登录表单数据 */
const loginForm = reactive({
  email: '',
  password: '',
})

/** 注册表单数据 */
const registerForm = reactive({
  email: '',
  nickname: '',
  password: '',
  confirmPassword: '',
  account_type: 'personal' as 'personal' | 'organization',
  org_name: '',
})

/** 登录校验规则 */
const loginRules: FormRules = {
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '邮箱格式不正确', trigger: 'blur' },
  ],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

/** 注册校验规则 */
const registerRules: FormRules = {
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '邮箱格式不正确', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 6, max: 72, message: '密码长度需在 6~72 位之间', trigger: 'blur' },
  ],
  confirmPassword: [
    { required: true, message: '请再次输入密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (value !== registerForm.password) {
          callback(new Error('两次输入的密码不一致'))
        } else {
          callback()
        }
      },
      trigger: 'blur',
    },
  ],
  org_name: [
    {
      validator: (_rule, value: string, callback) => {
        if (registerForm.account_type === 'organization' && !value.trim()) {
          callback(new Error('请输入组织名称'))
        } else {
          callback()
        }
      },
      trigger: 'blur',
    },
  ],
}

/** 登录 */
async function handleLogin(): Promise<void> {
  if (!loginFormRef.value) return
  const valid = await loginFormRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const { data } = await login({
      email: loginForm.email,
      password: loginForm.password,
    })
    auth.setAuth(data.access_token, loginForm.email)
    ElMessage.success('登录成功')
    // 跳转到来源页，默认模型配置页
    const redirect = (route.query.redirect as string) ?? '/settings/models'
    router.push(redirect)
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出，这里吞掉异常避免未处理的 Promise 拒绝
  } finally {
    loading.value = false
  }
}

/** 注册 */
async function handleRegister(): Promise<void> {
  if (!registerFormRef.value) return
  const valid = await registerFormRef.value.validate().catch(() => false)
  if (!valid) return

  loading.value = true
  try {
    const isOrg = registerForm.account_type === 'organization'
    await register({
      email: registerForm.email,
      password: registerForm.password,
      nickname: registerForm.nickname.trim() || null,
      account_type: registerForm.account_type,
      org_name: isOrg ? registerForm.org_name.trim() : null,
    })
    ElMessage.success(isOrg ? '注册成功，组织已创建，请登录' : '注册成功，请登录')
    // 切回登录页并回填邮箱，方便直接登录
    loginForm.email = registerForm.email
    loginForm.password = ''
    registerForm.password = ''
    registerForm.confirmPassword = ''
    registerForm.nickname = ''
    registerForm.org_name = ''
    registerForm.account_type = 'personal'
    activeTab.value = 'login'
  } catch {
    // 错误提示已由 http 响应拦截器统一弹出，这里吞掉异常避免未处理的 Promise 拒绝
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}

.login-card {
  width: 400px;
}

.title {
  margin: 0 0 16px;
  font-size: 20px;
  text-align: center;
}

.submit-btn {
  width: 100%;
}
</style>