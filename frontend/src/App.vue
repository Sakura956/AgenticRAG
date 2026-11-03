<template>
  <!-- 根组件：仅承载路由出口 -->
  <router-view />
</template>

<script setup lang="ts">
// 根组件暂无额外逻辑，路由出口由 router 驱动
</script>

<style>
/* 全局基础样式 */
html,
body,
#app {
  height: 100%;
  margin: 0;
  padding: 0;
}

body {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue',
    'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
  background-color: #f5f7fa;
}
</style>