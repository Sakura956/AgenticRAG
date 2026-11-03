import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 前端开发服务器配置：端口 5173；接口地址通过 VITE_API_BASE_URL 直连后端
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      // '@' 指向 src 目录，便于组件内引入
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
  },
})