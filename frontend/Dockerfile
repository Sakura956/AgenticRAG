# 前端镜像：多阶段构建，Node 负责编译，运行阶段只用 Nginx 托管静态文件并反代后端

# ---------- 阶段 1：构建静态文件 ----------
FROM node:20-alpine AS build

WORKDIR /app

# 先复制依赖清单，利用层缓存；package-lock.json 存在，使用 npm ci 保证依赖一致
COPY package.json package-lock.json ./
RUN npm ci

# 复制前端源码（node_modules、dist、.env 等由 .dockerignore 排除）
COPY . .

# 构建期注入后端地址：走同源 /api，由 Nginx 反代到 api 容器
ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

# 包含 vue-tsc 类型检查 + vite 构建
RUN npm run build

# ---------- 阶段 2：Nginx 托管 + 反向代理 ----------
FROM nginx:1.27-alpine

# 复制构建产物与自定义 Nginx 配置
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80
