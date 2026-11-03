import { createPinia } from 'pinia'
import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import zhCn from 'element-plus/es/locale/lang/zh-cn'

import App from './App.vue'
import router from './router'

const app = createApp(App)

// 状态管理
app.use(createPinia())
// 路由
app.use(router)
// Element Plus 全量引入，并指定中文语言包
app.use(ElementPlus, { locale: zhCn })

app.mount('#app')