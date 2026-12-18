#!/usr/bin/env bash
# Docker 部署脚本（在云服务器上由 GitHub Actions 或手动执行）
#
# 用法：bash scripts/docker_deploy.sh <image-tag> [web 端口，默认 80]
#   例：bash scripts/docker_deploy.sh a1b2c3d...
#
# 流程：同步 compose/脚本配置 → 拉取指定 tag 的镜像 → 启动基础设施 →
#       一次性容器执行数据库迁移 → 重建 api/worker → 重建 web →
#       健康检查；任何一步失败自动回滚到上一个成功部署的镜像 tag。
#
# 约定：
#   - 仓库位于 APP_DIR（默认 /opt/agent-rag），服务器上只拉配置，不做任何编译；
#   - 敏感配置放在 APP_DIR/.env（compose 变量插值用），权限 600；
#   - 上次成功部署的镜像 tag 记录在 APP_DIR/.deployed_tag，用于失败回滚。
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/agent-rag}"
COMPOSE_FILE="${APP_DIR}/docker-compose.prod.yml"
ENV_FILE="${APP_DIR}/.env"
TAG_FILE="${APP_DIR}/.deployed_tag"
NEW_TAG="${1:-}"
WEB_PORT="${2:-80}"

if [ -z "${NEW_TAG}" ]; then
  echo "用法: $0 <image-tag> [web-port]" >&2
  exit 1
fi

# 统一封装 compose 命令，显式指定编排文件和环境变量文件
compose() {
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

cd "${APP_DIR}"

# 0. 尝试同步服务器上的 compose 文件与部署脚本（仅配置，不构建镜像）
#    服务器没有安装 git、目录不是 git 仓库或访问 GitHub 失败时跳过同步，
#    继续使用服务器上现有的 compose 与脚本，不影响后续镜像部署
if command -v git >/dev/null 2>&1 && [ -d "${APP_DIR}/.git" ]; then
  echo "[deploy] 同步最新配置..."
  if ! git pull --ff-only origin main; then
    echo "[deploy] 警告: git pull 失败，跳过配置同步，继续使用服务器现有配置"
  fi
else
  echo "[deploy] 服务器未安装 git 或目录不是 git 仓库，跳过配置同步"
fi

# 读取上一个成功部署的 tag，用于失败回滚（首次部署为空）
PREV_TAG="$(cat "${TAG_FILE}" 2>/dev/null || true)"

# 导出 IMAGE_TAG 供 docker compose 变量插值使用（覆盖 .env 中的同名项）
export IMAGE_TAG="${NEW_TAG}"

# 1. 拉取本次发布镜像；失败直接退出，不影响正在运行的旧容器
echo "[deploy] 拉取镜像: ${NEW_TAG}"
compose pull api worker web

# 2. 确保 MySQL / Redis 处于运行且健康状态（已在运行则不会重建）
compose up -d mysql redis --wait

# 回滚函数：用上一个成功 tag 重新创建应用容器；数据库迁移不做自动回退
rollback() {
  echo "[rollback] 部署失败，尝试回滚到: ${PREV_TAG:-<无历史版本>}"
  if [ -n "${PREV_TAG}" ] && [ "${PREV_TAG}" != "${NEW_TAG}" ]; then
    # 切回旧 tag 后重建应用容器
    export IMAGE_TAG="${PREV_TAG}"
    compose up -d --force-recreate api worker web || true
    export IMAGE_TAG="${NEW_TAG}"
    echo "[rollback] 已使用旧镜像重建 api / worker / web"
  else
    echo "[rollback] 没有可回滚的历史版本，请人工排查"
  fi
}

# 迁移之后任一步骤失败都触发回滚（pull 阶段失败不会改变运行中的容器，无需回滚）
trap rollback ERR

# 3. 用新镜像执行一次数据库迁移（一次性容器，执行完自动删除）
#    注意：镜像回滚不会撤销数据库结构变更，迁移脚本需保持向后兼容
echo "[deploy] 执行数据库迁移..."
compose run --rm --no-deps api alembic upgrade head

# 4. 重建 api / worker；--wait 会等待 api 的 healthcheck 通过
echo "[deploy] 重建 api / worker..."
compose up -d api worker --wait

# 5. 强制重建 web：api 容器重建后服务 IP 可能变化，
#    重建 Nginx 容器可保证重新解析 upstream 中的 api 域名，避免 502
echo "[deploy] 重建 web..."
compose up -d --force-recreate web --wait

# 6. 经 web 容器做端到端健康检查（顺带验证 Nginx → api 链路）
echo "[deploy] 健康检查..."
for i in $(seq 1 15); do
  if curl -fsS --max-time 5 "http://127.0.0.1:${WEB_PORT}/api/health" >/dev/null 2>&1; then
    echo "${NEW_TAG}" > "${TAG_FILE}"
    trap - ERR
    echo "[deploy] 部署成功: ${NEW_TAG}"
    exit 0
  fi
  echo "[deploy] 等待服务就绪 (${i}/15)..."
  sleep 3
done

# 7. 健康检查失败：手动触发回滚并返回非零退出码
echo "[deploy] 健康检查未通过" >&2
rollback
trap - ERR
exit 1
