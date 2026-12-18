# Agentic RAG 知识库平台

一个面向多租户的 Agentic RAG 知识库问答平台：上传文档后自动解析、切分、向量化入库，提问时同时走向量检索与 BM25 关键词检索，经 RRF 融合后交给大模型生成带引用的回答，并以 SSE 流式返回。

## 功能特性

- **多租户隔离**：用户、文件夹、文档、会话、模型配置全部按 `user_id` 隔离；API Key 使用 Fernet 加密存库，接口只返回 `****末四位`。
- **异步入库**：上传后立即返回，ARQ worker 在后台完成解析（PDF / Word / Excel / Markdown / TXT）、切分、embedding 与向量写入，前端轮询展示状态。
- **双路召回**：Chroma 向量检索 + BM25 关键词检索，RRF（k=60）融合排序，支持按文件夹限定检索范围。
- **可溯源回答**：回答中的 `[n]` 自动渲染为引用锚点，点击可跳转到对应来源片段；历史会话也能回显当时的引用快照。
- **流式对话**：基于 `fetch` + `ReadableStream` 解析 SSE，逐 token 输出，支持多轮会话与指代改写。
- **拒答与联网兜底**：向量相似度低于阈值时明确拒答；配置 Tavily API Key 后可联网搜索兜底（可选）。
- **向量自动重建**：修改默认模型配置的 embedding 模型 / 地址后，自动投递 `rebuild_embeddings` 任务，用 `doc_chunks` 中的原文重新向量化。
- **文档生命周期**：同名重传自动软删旧文档并清理旧向量；删除文件夹会级联软删其下文档并投递清理任务。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | FastAPI、SQLAlchemy 2（async）、Alembic、aiomysql |
| 异步任务 | Redis + ARQ |
| 向量库 | Chroma（本地持久化，cosine） |
| LLM 编排 | LangChain 1.x（LCEL、TextSplitter、Retriever、Embeddings）+ LangGraph 1.x 状态机 |
| 检索 | `KnowledgeBaseRetriever`（Chroma 向量路）+ `BM25Retriever` + `EnsembleRetriever` RRF 融合 |
| 文档解析 | LangChain `BaseLoader` 子类封装 pypdf、python-docx、openpyxl |
| 模型接入 | `ChatOpenAI` 指向 OpenAI 兼容接口；火山方舟 multimodal embedding 适配；本地伪向量降级 |
| 前端 | Vue 3、TypeScript、Vite 5、Pinia、Element Plus、markdown-it、highlight.js |
| 认证 | JWT + bcrypt |

## 架构

```
浏览器 (Vue 3)
   │  HTTP / SSE
   ▼
FastAPI (api/main.py) ──────────────┐
   │  读写元数据                     │  检索（读向量）
   ▼                                ▼
MySQL 8                         Chroma (api/chroma)
   ▲                                ▲
   │  更新状态 / 切片                 │  upsert 向量
ARQ worker ◄──── Redis 队列 ────────┘
   └─ index_document / cleanup_document / rebuild_embeddings
```

后端是三个独立进程：FastAPI 提供接口、ARQ worker 执行异步任务、Vite dev server 提供前端页面。三者必须同时运行。

### 分层

```
api/app/
├── types/     Pydantic 请求/响应模型、枚举
├── config/    pydantic-settings（读取 api/.env）
├── repo/      MySQL 仓储、Chroma、队列、文件解析、embedding、LLM/联网客户端
├── service/   业务编排（认证 / 文件夹 / 文档 / 入库 / 检索 / 回答 / 清理 / 重建 / 模型配置）
├── runtime/   FastAPI 路由与依赖注入
└── worker/    ARQ 任务定义与 WorkerSettings
```

约束：`chromadb` 只允许出现在 `repo/vector/vector_store.py`；数据库访问统一走 `repo/repositories/*_repo.py`；事务边界由 service 控制；路由层不写业务分支。

## 快速开始

### 环境要求

- Python 3.10+（本机验证环境为 Windows + Python 3.12，Chroma 安装注意事项见下文）
- Node.js 18+
- MySQL 8
- Redis 6+
- 可选：Docker（用于启动 MySQL / Redis）

### 1. 启动依赖服务

使用 Docker Compose（项目根目录）：

```bash
docker compose up -d mysql redis
```

或使用本机已安装的 MySQL / Redis。Windows 原生 Redis 示例：

```bash
/c/Redis/Redis/redis-server.exe
```

### 2. 初始化数据库

```bash
mysql -uroot -p -e "CREATE DATABASE IF NOT EXISTS rag DEFAULT CHARSET utf8mb4"
```

> Alembic 只建表、不建库，必须先创建数据库。

### 3. 安装后端依赖

```bash
cd api
python -m venv .venv
source .venv/Scripts/activate        # Windows Git Bash
# source .venv/bin/activate          # macOS / Linux
pip install -r requirements.txt -r requirements-dev.txt
```

> **Windows + Python 3.12 注意**：`chromadb` 依赖的 `chroma-hnswlib==0.7.6` 没有对应的 Windows wheel，直接安装会要求 MSVC 编译。请按 [PITFALLS.md 第 6 条](PITFALLS.md#6-chromadb-在-windows--python-312-装不上底层缺-wheel) 的步骤安装（先装 `chroma-hnswlib==0.7.5`，再 `--no-deps` 安装 chromadb 并补齐传递依赖），或改用 Python 3.11。

### 4. 配置环境变量

```bash
cp .env.example .env
```

编辑 `api/.env`，至少填写：

- `DATABASE_URL`：MySQL 连接串
- `JWT_SECRET`：JWT 签名密钥
- `FERNET_KEY`：用于加密租户 API Key，生成方式：
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- `DEFAULT_LLM_*` / `DEFAULT_EMBEDDING_*`：系统默认模型（也可留空，改在页面上为每个用户配置）

`TAVILY_API_KEY` 留空即关闭联网兜底，不影响其他功能。

### 5. 建表

```bash
alembic upgrade head
```

### 6. 启动三个进程

```bash
# 终端 1：API
cd api
source .venv/Scripts/activate
uvicorn main:app --reload --host 127.0.0.1 --port 8000
# Swagger: http://localhost:8000/docs
(.\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000)
# 终端 2：ARQ worker（必须在 api/ 目录下）
cd api
source .venv/Scripts/activate
arq app.worker.run.WorkerSettings
(.\.venv\Scripts\arq.exe app.worker.run.WorkerSettings)
# 终端 3：前端
cd frontend
npm install
npm run dev
# http://localhost:5173
```

前端默认访问 `http://localhost:8000`，可通过 `VITE_API_BASE_URL` 覆盖。

## 使用流程

1. 打开 `http://localhost:5173` 注册并登录。
2. 在「模型配置」中新增 Chat 模型（OpenAI 兼容的 `base_url` / `api_key` / `model_name`），按需填写 embedding 模型；首条配置自动成为默认。
3. 在「知识库」中新建文件夹并上传文档，等待状态从 `pending` → `processing` → `indexed`。
4. 在「对话」中选择知识库文件夹，开启或关闭知识库检索，提问即可看到流式回答与引用来源。

## API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/register` | 注册 |
| POST | `/auth/login` | 登录，返回 JWT |
| GET/POST | `/model-configs` | 模型配置列表 / 新建 |
| GET/PUT/DELETE | `/model-configs/{id}` | 查询 / 更新 / 删除配置 |
| GET/POST | `/folders` | 文件夹列表 / 新建 |
| PUT/DELETE | `/folders/{id}` | 更新 / 删除文件夹（级联软删文档） |
| POST/GET | `/documents` | 上传文档 / 文档列表 |
| GET/DELETE | `/documents/{id}` | 查询 / 删除文档 |
| GET/POST | `/conversations` | 会话列表 / 新建会话 |
| GET/DELETE | `/conversations/{id}` | 会话详情 / 删除 |
| POST | `/chat` | 非流式问答 |
| POST | `/chat/stream` | SSE 流式问答 |
| GET | `/health` | 探活 |

SSE 事件顺序：`status` → `sources` → `token*` → `done`；异常发送 `error`，空闲时发送 `heartbeat`。

## 测试与评估

测试全部是纯函数 / 装配冒烟测试，不依赖 MySQL、Redis：

```bash
cd api
pytest
pytest tests/test_security.py                    # 单个文件
pytest tests/test_security.py::test_password_hash_roundtrip
```

前端构建（含 TypeScript 类型检查）：

```bash
cd frontend
npm run build
```

检索质量评估（需要已有入库数据）：

```bash
cd api
python scripts/eval_retrieval.py \
  --dataset scripts/eval_dataset.example.json \
  --email you@example.com --compare
```

## 已知限制

- Chroma collection 为所有租户共用。切换 embedding 模型导致维度变化时，只有当前用户独占 collection 才能自动重建；存在其他租户向量时任务会报错，需要人工清空 `api/chroma/` 后全量重新入库。单租户部署不受影响。
- 火山方舟 multimodal embedding 端点不支持批量请求，文档切片较多时入库较慢，且可能触发 QPS 限制。
- 未配置 `TAVILY_API_KEY` 时，低相关度问题只会拒答，不会联网搜索。
- 本地无有效 embedding Key 时会降级为 384 维确定性伪向量，仅用于联调，不具备语义检索能力。

## 文档

- [docs/](docs/)：项目学习文档（推荐从这里开始）
  - [docs/01-项目架构详解.md](docs/01-项目架构详解.md)：系统全景、技术选型、逐文件说明、数据库设计与关键取舍。
  - [docs/02-核心功能运行流程.md](docs/02-核心功能运行流程.md)：从注册登录到上传入库、双路检索、SSE 问答、清理与向量重建的完整运行时序。
  - [docs/04-云服务器部署与CI-CD.md](docs/04-云服务器部署与CI-CD.md)：Docker 镜像与生产编排、云服务器部署、GitHub Actions CI/CD、内存调优与运维排障。
- [CLAUDE.md](CLAUDE.md)：面向 AI 助手的项目结构与关键约束。
- [PROJECT_PLAN.md](PROJECT_PLAN.md)：产品设计与分阶段验收标准。
- [PITFALLS.md](PITFALLS.md)：Windows / MySQL / Chroma / embedding 踩坑记录。

## 目录结构

```
.
├── api/                 FastAPI 后端
│   ├── app/             业务代码（types / config / repo / service / runtime / worker）
│   ├── alembic/         数据库迁移
│   ├── scripts/         检索评估脚本
│   ├── tests/           单元与冒烟测试
│   ├── chroma/          Chroma 本地数据（不入库）
│   └── storage/         上传文件（不入库）
├── frontend/            Vue 3 前端
├── docker-compose.yml   MySQL + Redis 开发编排
├── PROJECT_PLAN.md
├── PITFALLS.md
└── CLAUDE.md
```
