# 04-云服务器部署与 CI/CD

本文记录如何把项目以 **Docker + GitHub Actions** 的方式部署到阿里云 ECS（经济型 e，2vCPU 2GiB，ESSD Entry 40GiB，3M 固定带宽，Alibaba Cloud Linux 3），适用个人演示、3~5 人使用。向量库继续使用 Chroma 本地持久化目录，不引入 Milvus。

## 1. 部署方案总览

核心思路：**镜像就是发布物**。CI 在 GitHub 上跑测试、构建镜像并推送到镜像仓库；云服务器上不做任何编译，只拉取镜像并重建容器。

```text
push main
   │
   ▼
GitHub Actions
  job test          : pytest（不依赖 MySQL / Redis）
  job build-and-push: 构建 agentic-rag-api / agentic-rag-web 镜像 → 推送 GHCR
  job deploy        : SSH 到服务器执行 scripts/docker_deploy.sh <git-sha>
                         │
                         ▼
云服务器（只装 Docker）
  docker compose pull            # 拉取指定 tag 的镜像
  docker compose run api alembic upgrade head   # 一次性容器执行迁移
  docker compose up -d api worker --wait
  docker compose up -d --force-recreate web
  curl /api/health               # 失败则回滚到 .deployed_tag 记录的旧 tag
```

单机容器拓扑：

```text
 浏览器 ──80/443──► web（Nginx：静态文件 + /api/ 反代）──► api（uvicorn 单进程）
                                                              │
                        ┌─────────────────────────────────────┼───────────────────┐
                        ▼                                     ▼                   ▼
                  mysql（仅内网）                       redis（仅内网）      api_storage / api_chroma 数据卷
                        ▲                                                           ▲
                        └──────────────── worker（ARQ 单进程，读写同一数据卷）─────┘
```

相关文件：

| 文件 | 作用 |
|---|---|
| `api/Dockerfile`、`api/.dockerignore` | 后端镜像，api 与 worker 共用；排除 `.env`、`.venv`、`chroma`、`storage` |
| `frontend/Dockerfile`、`frontend/nginx.conf`、`frontend/.dockerignore` | 多阶段构建前端镜像：Node 编译 → Nginx 托管 + 反代 `/api/`（含 SSE 关闭缓冲） |
| `docker-compose.prod.yml` | 生产编排：web / api / worker / mysql / redis，2GiB 内存调优、数据卷、健康检查、日志滚动 |
| `scripts/docker_deploy.sh` | 服务器端部署脚本：拉镜像、迁移、重建容器、健康检查、失败回滚 |
| `.github/workflows/docker-deploy.yml` | CI/CD 工作流：测试 → 构建推送镜像 → SSH 部署 |

## 2. 服务器准备

### 2.1 规格与安全组

| 项目 | 取值 | 说明 |
|---|---|---|
| 实例 | 经济型 e 2vCPU 2GiB | 个人演示够用，需按第 6 节做内存调优 |
| 系统盘 | ESSD Entry 40GiB | 镜像约 2~3GiB，其余留给 MySQL、上传文件与 Chroma |
| 带宽 | 3M 固定带宽 | 3~5 人文字对话、SSE 流足够 |
| 操作系统 | Alibaba Cloud Linux 3 | 用 `dnf` 安装 Docker |
| Swap | 开启 2GiB | 购买时勾选"内存优化（开启 Swap 空间）"，用 `free -h` 确认 |

安全组入方向只开放：

- `22`：SSH（建议限制为自己的公网 IP）
- `80`：HTTP（后续配 HTTPS 再开 `443`）

**不要开放** `3306`（MySQL）、`6379`（Redis）、`8000`（uvicorn）：生产编排里 MySQL / Redis 没有映射宿主机端口，uvicorn 只在 compose 内部网络监听。

### 2.2 安装 Docker 与 Compose 插件

使用 `deploy` 用户登录服务器后执行（root 下执行也可以）：

```bash
# 添加 Docker CE 软件源（阿里云镜像）
sudo dnf -y install dnf-plugins-core
sudo dnf config-manager --add-repo https://mirrors.aliyun.com/docker-ce/linux/centos/docker-ce.repo

# 安装 Docker Engine 与 compose 插件
sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# 启动并设置开机自启
sudo systemctl enable --now docker

# 验证
docker --version
docker compose version
```

如果服务器无法直接访问 Docker Hub，可在阿里云容器镜像服务控制台领取个人版镜像加速地址，写入 `/etc/docker/daemon.json` 后重启 Docker（基础镜像 `mysql:8.0`、`redis:7-alpine`、`nginx:1.27-alpine` 都需要从 Docker Hub 拉取）：

```json
{
  "registry-mirrors": ["https://<你的专属加速地址>.mirror.aliyuncs.com"]
}
```

```bash
sudo systemctl restart docker
```

### 2.3 创建部署用户并加入 docker 组

```bash
sudo useradd -m -s /bin/bash deploy
# 将 deploy 加入 docker 组，部署脚本无需 sudo 即可执行 docker compose
# 注意：docker 组权限接近 root，个人演示环境可接受
sudo usermod -aG docker deploy
```

重新登录 `deploy` 用户使组生效。

## 3. 首次部署（服务器一次性配置）

### 3.1 克隆仓库

> 前提：本分支 `feature/docker-ci-cd` 已合并到 `main` 并推送到 GitHub。服务器只拉取 `main` 上的 compose、脚本和文档，不构建代码。

```bash
sudo mkdir -p /opt/agent-rag
sudo chown -R deploy:deploy /opt/agent-rag

sudo -iu deploy
git clone https://github.com/Sakura956/AgenticRAG.git /opt/agent-rag
cd /opt/agent-rag
git checkout main
```

> 如果服务器未安装 git 或无法访问 GitHub（例如境内服务器直连 github.com 超时），可以跳过 `git clone`，只需在本地把部署所需文件通过 `scp` 上传到服务器：
>
> ```bash
> ssh deploy@<服务器IP> "mkdir -p /opt/agent-rag/scripts"
> scp docker-compose.prod.yml deploy@<服务器IP>:/opt/agent-rag/
> scp scripts/docker_deploy.sh deploy@<服务器IP>:/opt/agent-rag/scripts/
> ```
>
> `scripts/docker_deploy.sh` 会在检测不到 git 或 `git pull` 失败时自动跳过配置同步，继续使用服务器上现有的 compose 与脚本部署镜像。

### 3.2 编写服务器环境变量 `/opt/agent-rag/.env`

这个文件是 **docker compose 的变量来源**（不是原来的 `api/.env`），权限设为 600，绝不提交到 Git。

```bash
cd /opt/agent-rag

# 生成 JWT 密钥（64 位十六进制随机串）
openssl rand -hex 32

# 生成 Fernet 密钥（32 字节 urlsafe base64，无需额外依赖）
python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
```

用编辑器创建 `/opt/agent-rag/.env`：

```dotenv
# ---------- 镜像仓库 ----------
# 使用 GHCR；切换阿里云 ACR 时改为 registry.cn-hangzhou.aliyuncs.com
REGISTRY=ghcr.io/sakura956
# 默认 tag，部署脚本会通过环境变量 IMAGE_TAG 覆盖，无需手改
IMAGE_TAG=latest

# ---------- 数据库 ----------
# 建议使用纯字母数字的强密码，避免 URL 转义问题；首次初始化数据卷后不要随意修改
MYSQL_ROOT_PASSWORD=请替换为强密码

# ---------- 安全密钥（必须替换） ----------
JWT_SECRET=请替换为openssl rand -hex 32的输出
FERNET_KEY=请替换为上面的Fernet密钥

# ---------- 跨域与上传 ----------
# 通过 web 容器同源访问（/api/）时留空即可；需要直连后端域名时再填写实际来源
CORS_ORIGINS=
# 2GiB 机器默认 20MB；若调大，需同步修改 frontend/nginx.conf 的 client_max_body_size
MAX_UPLOAD_SIZE=20971520

# ---------- 系统默认模型（可留空，登录后在页面里配置） ----------
DEFAULT_LLM_BASE_URL=https://api.deepseek.com
DEFAULT_LLM_API_KEY=
DEFAULT_LLM_MODEL=deepseek-chat
DEFAULT_EMBEDDING_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
DEFAULT_EMBEDDING_API_KEY=
DEFAULT_EMBEDDING_MODEL=doubao-embedding-vision-251215

# ---------- 联网搜索兜底（留空关闭） ----------
TAVILY_API_KEY=
```

```bash
chmod 600 /opt/agent-rag/.env
```

> `FERNET_KEY` 上线后不要更换，否则数据库中已加密的用户 API Key 无法解密；`JWT_SECRET` 更换会让所有登录 token 失效。

### 3.3 服务器登录镜像仓库

GHCR 的镜像包默认私有，服务器拉取前需要登录一次：

1. GitHub → Settings → Developer settings → Personal access tokens → 生成一个带 `read:packages` 权限的 token（PAT）；
2. 在服务器上执行：

```bash
echo "<你的GHCR_PAT>" | docker login ghcr.io -u Sakura956 --password-stdin
```

> 若使用阿里云 ACR，改为 `docker login registry.cn-hangzhou.aliyuncs.com`，账号密码在 ACR 控制台设置。

### 3.4 首次启动

**方式 A（推荐）**：配置好 GitHub Secrets 后，把分支合并推送到 `main`。Actions 会自动跑测试 → 构建推送镜像 → SSH 执行部署脚本，无须手动操作。若首次 deploy job 因为服务器尚未就绪失败，完成本节配置后在 GitHub Actions 页面点击 **Re-run failed jobs** 即可。

**方式 B（手动）**：等 Actions 的 `build-and-push` 成功产出镜像后，在服务器执行：

```bash
cd /opt/agent-rag
bash scripts/docker_deploy.sh latest
```

脚本会自动完成：拉镜像 → 启动 MySQL / Redis → 执行 `alembic upgrade head` → 启动 api / worker / web → 健康检查。

> 脚本中 `git pull --ff-only origin main` 会同步 compose 与脚本，因此前提是服务器仓库位于 `main` 分支且没有本地修改。

### 3.5 验收

```bash
# 查看容器状态（api / mysql / redis 应为 healthy）
docker compose -f docker-compose.prod.yml ps

# 健康检查
curl http://127.0.0.1/api/health
# 期望输出：{"status":"ok"}
```

浏览器访问 `http://<服务器公网IP>`：

1. 注册并登录；
2. 在「模型配置」中填写 Chat / Embedding 模型（或使用 `.env` 中的系统默认配置）；
3. 新建文件夹，上传一份 PDF / Word / Markdown，观察状态 `pending → processing → indexed`；
4. 在「对话」中开启知识库检索提问，确认回答逐字流式输出且来源可点击。

## 4. 容器与数据卷说明

| 服务 | 镜像 | 启动命令 | 内存上限 | 数据卷 |
|---|---|---|---|---|
| `web` | `agentic-rag-web:<tag>` | Nginx（静态 + `/api/` 反代） | 64m | 无 |
| `api` | `agentic-rag-api:<tag>` | `uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1` | 640m | `api_storage:/app/storage`、`api_chroma:/app/chroma` |
| `worker` | `agentic-rag-api:<tag>` | `arq app.worker.run.WorkerSettings` | 768m | `api_storage:/app/storage`、`api_chroma:/app/chroma` |
| `mysql` | `mysql:8.0` | 见 compose 调优参数 | 512m | `mysql_data:/var/lib/mysql` |
| `redis` | `redis:7-alpine` | `redis-server --maxmemory 64mb --memory-policy noeviction` | 96m | `redis_data:/data` |

命名卷（compose 项目名固定为 `agentic-rag`）：

- `agentic-rag_mysql_data`：MySQL 数据
- `agentic-rag_redis_data`：Redis 数据（ARQ 队列）
- `agentic-rag_api_storage`：上传的原始文件
- `agentic-rag_api_chroma`：Chroma 向量库

注意：`api` 与 `worker` 必须各保持 **1 个实例**，两者共享同一份 Chroma 本地目录（与 `repo/vector/vector_store.py` 的 mtime 刷新机制配套），不支持多副本水平扩容。

## 5. CI/CD 流程

### 5.1 配置 GitHub Secrets

本地生成部署专用 SSH 密钥（不要复用个人密钥）：

```bash
ssh-keygen -t ed25519 -C "github-actions-agentic-rag" -f ~/.ssh/agentic_rag_deploy
```

把公钥加入服务器的 `deploy` 用户：

```bash
# 在服务器执行（或直接编辑 /home/deploy/.ssh/authorized_keys）
mkdir -p /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
echo "<agentic_rag_deploy.pub 的内容>" >> /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
chown -R deploy:deploy /home/deploy/.ssh
```

在 GitHub 仓库 Settings → Secrets and variables → Actions 添加：

| Secret | 内容 |
|---|---|
| `DEPLOY_HOST` | 服务器公网 IP |
| `DEPLOY_USER` | `deploy` |
| `DEPLOY_SSH_KEY` | 私钥 `~/.ssh/agentic_rag_deploy` 的完整内容（包含 BEGIN/END 行） |

### 5.2 工作流阶段

`.github/workflows/docker-deploy.yml` 在 push 到 `main`（或手动触发）时执行：

1. **test**：Python 3.12 安装 `requirements.txt` + `requirements-dev.txt`，执行 `pytest`；
2. **build-and-push**：Buildx 构建并推送两个镜像，tag 为 `${{ github.sha }}` 与 `latest`，并使用 GHA 缓存加速；
3. **deploy**：通过 SSH 执行 `bash /opt/agent-rag/scripts/docker_deploy.sh "$IMAGE_TAG"`。

前端类型检查（`vue-tsc`）与打包在 `frontend/Dockerfile` 的多阶段构建中完成，失败会直接让 `build-and-push` 失败，不会部署。

### 5.3 部署脚本行为

`scripts/docker_deploy.sh <image-tag> [web-port]` 的步骤：

1. 若服务器有 git 仓库则执行 `git pull --ff-only origin main` 同步 compose 与脚本；未安装 git、不是 git 仓库或拉取失败时跳过此步，沿用服务器现有配置；
2. `docker compose pull api worker web`：拉取新镜像，失败直接退出，不影响旧容器；
3. `docker compose up -d mysql redis --wait`：确保基线服务健康；
4. `docker compose run --rm --no-deps api alembic upgrade head`：用新镜像执行数据库迁移；
5. `docker compose up -d api worker --wait`：重建后端容器并等待 api 健康检查；
6. `docker compose up -d --force-recreate web --wait`：强制重建 Nginx（api 重建后 IP 可能变化，必须让 Nginx 重新解析 `api`）；
7. `curl http://127.0.0.1:<端口>/api/health` 最多重试 15 次，成功后把本次 tag 写入 `.deployed_tag`；
8. 任一步失败自动用 `.deployed_tag` 中的旧 tag 重建 api / worker / web 完成回滚。

手动回滚到某个历史版本（镜像仓库中仍保留该 sha 镜像）：

```bash
cd /opt/agent-rag
bash scripts/docker_deploy.sh <旧的git-sha>
```

> 镜像回滚不会撤销数据库结构变更；迁移脚本应保持向后兼容，重要发布前先备份 MySQL。

### 5.4 切换到阿里云 ACR（可选，国内拉取更稳）

如果服务器拉取 `ghcr.io` 很慢或超时，改用阿里云容器镜像服务 ACR 个人版：

1. 在 ACR 控制台创建个人实例、命名空间（如 `agentic-rag`）和两个仓库 `agentic-rag-api`、`agentic-rag-web`，并设置访问凭证密码；
2. 修改 `.github/workflows/docker-deploy.yml`：
   - `REGISTRY: registry.cn-hangzhou.aliyuncs.com`
   - `IMAGE_NAMESPACE: <你的ACR命名空间>`
   - 登录步骤改为 ACR 的固定用户名/密码（存到 Secrets，如 `ACR_USERNAME` / `ACR_PASSWORD`）；
3. 服务器 `.env` 中 `REGISTRY=registry.cn-hangzhou.aliyuncs.com/<你的ACR命名空间>`；
4. 服务器执行 `docker login registry.cn-hangzhou.aliyuncs.com` 并输入 ACR 凭证。

## 6. 2C2G 内存调优要点

以下措施已写入 `docker-compose.prod.yml` 和 `Dockerfile`，部署时无需额外操作：

| 措施 | 位置 | 作用 |
|---|---|---|
| 2GiB Swap | 购买时开启 | 入库峰值时兜底，避免直接 OOM |
| MySQL 限内存参数 | compose `mysql.command` | `innodb_buffer_pool_size=128M`、关闭 `performance_schema` 和 `mysqlx`、连接数上限 30 |
| Redis 限内存 | compose `redis.command` | `maxmemory=64mb`、`noeviction` 不淘汰 ARQ 队列任务 |
| 容器内存上限 | compose `mem_limit` | api 640m / worker 768m / mysql 512m / redis 96m / web 64m |
| 单进程运行 | compose `command` | uvicorn 单 worker、ARQ 单实例（也是 Chroma 本地目录要求） |
| 单文件上传上限 20MB | compose `MAX_UPLOAD_SIZE` + `frontend/nginx.conf` | 降低大 PDF 解析时的内存峰值；如需更大需两处同步调整 |
| 日志滚动 | compose `logging` | 每个容器最多 3 × 10MB，防止打满 40GiB 系统盘 |
| 服务器不编译 | CI 构建镜像 + 脚本只 pull | 避免 Vite / pip 安装把 2GiB 内存打满 |

演示前建议实测一次：上传一份较大的 PDF，同时观察内存：

```bash
free -h
docker stats --no-stream
# 若出现容器被 OOM 杀掉，会看到退出码 137 或系统日志里有 oom 记录
dmesg -T | grep -i oom | tail
```

## 7. 日常运维命令

在服务器 `/opt/agent-rag` 目录下执行（compose 会自动读取同目录 `.env`）：

```bash
# 查看状态 / 日志
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f api
docker compose -f docker-compose.prod.yml logs --tail=200 worker

# 重启单个服务
docker compose -f docker-compose.prod.yml restart api worker

# 修改 .env 后让配置生效（重建应用容器，数据卷保留）
docker compose -f docker-compose.prod.yml up -d --force-recreate api worker web

# 进入容器排查（例如确认数据库连接）
docker compose -f docker-compose.prod.yml exec api python -c "from app.config.settings import get_settings; print(get_settings().DATABASE_URL)"

# 查看数据卷
docker volume ls | grep agentic-rag
```

### 备份

```bash
mkdir -p /home/deploy/backups

# 1. MySQL 逻辑备份
docker compose -f docker-compose.prod.yml exec -T mysql \
  sh -c 'exec mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction rag' \
  | gzip > /home/deploy/backups/rag_$(date +%F).sql.gz

# 2. 上传文件与向量库数据卷备份（建议低峰期或短暂停 worker 时执行）
docker run --rm \
  -v agentic-rag_api_storage:/data:ro \
  -v /home/deploy/backups:/backup \
  alpine tar czf /backup/storage_$(date +%F).tar.gz -C /data .

docker run --rm \
  -v agentic-rag_api_chroma:/data:ro \
  -v /home/deploy/backups:/backup \
  alpine tar czf /backup/chroma_$(date +%F).tar.gz -C /data .
```

可把上述命令写成脚本放进 crontab 每天执行，并保留最近 7 份备份。

## 8. HTTPS 与域名（可选）

- 使用域名访问境内服务器的 80 / 443 需要完成 ICP 备案；纯 IP 演示可先跳过本节。
- 推荐做法：在阿里云申请免费 SSL 证书（Nginx 版），把证书文件放到服务器 `/opt/agent-rag/certs/`；
- 在 `docker-compose.prod.yml` 的 `web` 服务增加 `443` 端口映射与证书只读挂载：

```yaml
  web:
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./certs:/etc/nginx/certs:ro
```

- 在 `frontend/nginx.conf` 中增加 443 server 块（复用原有静态与 `/api/` 反代配置，注意同样保留 `proxy_buffering off`），并把 80 端口改为跳转 HTTPS，重新构建前端镜像发布即可。

## 9. 常见问题排查

| 现象 | 原因与处理 |
|---|---|
| 部署脚本报 `permission denied ... docker.sock` | `deploy` 未加入 `docker` 组或未重新登录，执行 `sudo usermod -aG docker deploy` 后重新 SSH |
| `docker compose pull` 超时 / TLS 错误 | 服务器访问 GHCR 不稳定，切换 ACR（第 5.4 节）或配置镜像加速 |
| GitHub Actions 部署步骤报 `Run Command Timeout` | `appleboy/ssh-action` 默认 10 分钟命令超时，后端镜像约 700MB 从 GHCR 拉取较慢会触发；workflow 已将 `command_timeout` 调大至 45m。部署脚本会先尝试官方源 120s，失败后自动改用 NJU 加速地址 `ghcr.nju.edu.cn`（单次超时 20 分钟，可用 `IMAGE_MIRRORS` 覆盖）；若仍不稳定，切换 ACR（第 5.4 节） |
| 发版后访问出现 502 | api 重建后 Nginx 仍缓存旧 IP；部署脚本已通过 `--force-recreate web` 处理，手动操作时也要重建 web 或用 `docker compose restart web` |
| SSE 回答一次性吐出 / 长时间无响应 | 检查 `frontend/nginx.conf` 的 `proxy_buffering off` 与 `proxy_read_timeout`，确认走的是容器内 Nginx |
| 上传大文件失败 | 默认上限 20MB（后端 `MAX_UPLOAD_SIZE`）与 25m（Nginx `client_max_body_size`），确认两处同时调整并重建 web |
| worker 处理文档时重启（退出码 137） | 内存触及 `mem_limit` 或系统 OOM；降低单文件大小、错峰入库，或升级到 2C4G |
| 首次启动后修改了 `MYSQL_ROOT_PASSWORD` 但不生效 | MySQL 只在首次初始化 `mysql_data` 数据卷时读取该变量；需进入容器 `ALTER USER` 修改密码，或确认无数据后重建数据卷（`docker compose down` + 删除 `agentic-rag_mysql_data`） |
| 部署脚本 `git pull --ff-only` 失败 | 服务器仓库有本地修改或不在 `main` 分支：`git -C /opt/agent-rag status` 检查，必要时 `git checkout main && git reset --hard origin/main`（不会影响数据卷） |
| 注册后上传文档一直是 `pending` | 检查 worker 容器是否运行：`docker compose logs worker`；再检查 Redis 健康状态与 ARQ 任务报错 |
