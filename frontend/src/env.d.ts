/// <reference types="vite/client" />

// 声明 .vue 单文件组件模块，便于 TypeScript 识别
declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<object, object, unknown>
  export default component
}

// 补充 Vite 环境变量的类型提示
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}