# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概览

Agentic RAG 知识库平台：FastAPI 后端 + Vue 3 前端，支持多租户知识库、向量 + BM25 双路召回、SSE 流式回答、引用溯源和联网搜索兜底。

后端是三个独立进程，必须同时运行：

| 进程 | 职责 |
|---|---|
| FastAPI（`api/main.py`） | HTTP 接口、SSE、检索、MySQL/Chroma 读取 |
| ARQ worker（`api/app/worker/run.py`） | `index_document` / `cleanup_document` / `rebuild_embeddings` 异步任务 |
| 前端 Vite dev server | `/login`、`/kb`、`/chat`、`/settings/models` |

依赖服务：MySQL 8（元数据）、Redis（ARQ 队列）、Chroma（本地持久化向量库）。

## 常用命令

### 后端（在 `api/` 下执行）

```bash
# Windows Git Bash 激活虚拟环境；也可直接用 .venv/Scripts/python.exe -m ...
source .venv/Scripts/activate

# 首次初始化：创建数据库、安装依赖、建表
mysql -uroot -p -e "CREATE DATABASE IF NOT EXISTS rag DEFAULT CHARSET utf8mb4"
pip install -r requirements.txt -r requirements-dev.txt   # Windows 安装坑见 PITFALLS.md 第 6 条
cp .env.example .env                                       # 填入 FERNET_KEY、模型 key 等
alembic upgrade head

# 启动 API（开发期热重载）
uvicorn main:app --reload --host 127.0.0.1 --port 8000

# 启动 worker（另一个终端，必须在 api/ 下）
arq app.worker.run.WorkerSettings

# 测试（不依赖 MySQL / Redis）
pytest
pytest tests/test_security.py                    # 单个文件
pytest tests/test_security.py::test_password_hash_roundtrip  # 单个用例

# 迁移
alembic check                                    # 模型与迁移是否一致
alembic revision --autogenerate -m "描述"        # 新增迁移（当前 head 0004）

# 检索评估（需要已入库数据）
python scripts/eval_retrieval.py --dataset scripts/eval_dataset.example.json \
  --email you@example.com --compare
```

Redis 需要手动启动（本机原生安装时）：`/c/Redis/Redis/redis-server.exe`。
也可在项目根目录 `docker compose up -d mysql redis`（只编排数据库和 Redis）。

### 前端（在 `frontend/` 下执行）

```bash
npm install
npm run dev          # http://localhost:5173
npm run build        # vue-tsc 类型检查 + vite 构建
npm run preview
```

后端地址默认 `http://localhost:8000`，可用环境变量 `VITE_API_BASE_URL` 覆盖。

## 分层架构

```
types/     Pydantic 请求/响应模型、跨层枚举（无业务逻辑）
config/    pydantic-settings，从 api/.env 读取
repo/      数据 / 基础设施访问，按职责分子包：
             db/            数据库连接与 ORM 模型（database.py / models.py）
             repositories/  表级仓储（*_repo.py）
             vector/        Chroma 向量库 + 混合检索（vector_store / retriever）
             clients/       LLM / Embedding / 联网搜索客户端
             ingest/        文件解析 / 文本切分（file_loader / text_splitter）
             crypto.py      字段加密；queue.py  ARQ 入队
service/   业务编排（auth / folder / document / index / retrieval / chat / cleanup /
           rebuild / model_config / web_search）
runtime/   FastAPI 路由 + 依赖注入（JWT、DB Session）
worker/    ARQ 任务函数与 WorkerSettings
```

约束：

- `chromadb` 只允许出现在 `repo/vector/vector_store.py`；其余代码通过 `VectorStore` / `ChromaLangChainVectorStore` 使用。
- Provider SDK（`openai` / `langchain-openai` / `chromadb` / `sqlalchemy`）只允许出现在 `repo/`；`service/` 可以使用 `langchain-core` / `langgraph` 的编排原语（LCEL、消息类型、StateGraph）。
- 数据库访问走 `repo/repositories/*_repo.py`；service 持有 `AsyncSession` 负责事务边界（commit/rollback）。
- 路由层只做参数绑定和调用 service，不写业务分支。

## 关键数据流

### 文档入库

`POST /documents` → 校验扩展名 / 文件夹归属 / SHA-256 去重 → 落盘 `api/storage/user_{id}/` → 写 `documents(status=pending)` → 入队 `index_document` → worker：解析（pypdf/python-docx/openpyxl）→ 切分 → embedding → Chroma `upsert` + `doc_chunks` + `doc_index_records` 双写 → 状态 `indexed`。

- 幂等：Chroma 用 id `{document_id}:{chunk_hash}` 且 `upsert`；`doc_index_records(document_id, chunk_hash)` 唯一。
- 同名重传：软删旧文档 + 入队清理，再建新文档。
- 删除文件夹会级联软删其下文档并投递清理任务。

### 检索与回答

`ChatService` 根据 `use_kb` 分流：

- 普通对话：LCEL 链（`ChatPromptTemplate | ChatOpenAI`），多轮历史用 LangChain 消息类型 + `trim_messages`。
- 知识库对话：LangGraph 状态机（`service/agent_graph.py`）：
  1. 查询改写（多轮指代）→ LCEL 链
  2. 向量路：`KnowledgeBaseRetriever` → `ChromaLangChainVectorStore`（强制 `user_id`，可选 `folder_id`）
  3. BM25 路：`BM25Retriever`，从 `doc_chunks` 加载文本（同一过滤条件，中文 `preprocess_func`）
  4. `EnsembleRetriever` RRF 融合（c=60，`id_key="chunk_key"`），取前 6 条拼上下文与 `sources`
  5. 拒答门槛：向量路 top1 相似度 < 0.35 或无结果 → 固定拒答；`use_web=true` 且配置了 `TAVILY_API_KEY` 时走 `web_search` 节点联网兜底

SSE 事件契约（`POST /chat/stream`）：`status` → `sources` → `token*` → `done`（含 conversation_id/usage），异常发 `error`，空闲发 `heartbeat`。前端 `frontend/src/api/chat.ts` 用 fetch + ReadableStream 解析。

### Chroma 跨进程可见性（重要）

worker 写向量、API 读向量，共用 `api/chroma/`。Chroma 的 HNSW 段会按进程缓存，因此 `_get_collection()` 在每次访问前比较 `chroma.sqlite3` 的 mtime，发现变化就 `LocalSegmentManager.reset_state()`。修改 `repo/vector/vector_store.py` 时不要绕过这一机制，否则新文档要重启 API 才能被检索到。

另外 Chroma 的 `where` 顶层只允许一个操作符，多条件必须 `{"$and": [...]}`。

### Embedding 配置

解析顺序（`service/embedder_factory.py`）：用户默认模型配置的 embedding 字段 → 系统默认 `DEFAULT_EMBEDDING_*` → 确定性伪向量（384 维，仅本地联调用）。

修改默认配置的 embedding 模型 / 地址会触发 `rebuild_embeddings`：按 `doc_chunks` 重新向量化、替换旧向量。Chroma collection 是所有租户共用的，维度变化时只有在该用户独占 collection 时才能自动删除重建；否则任务报错并需要人工清空 `api/chroma/`（见 PITFALLS.md 第 12 条）。

### 模型配置与安全

- 用户的 `api_key` / `embedding_api_key` 用 Fernet 加密存库，接口只返回 `****末四位`。
- 删除默认配置时自动把剩余最新一条提升为默认。
- JWT 鉴权在 `runtime/deps.py`；所有知识库查询都带 `user_id` 过滤。

## 前端结构

- `src/api/`：axios 封装（`http.ts`）与各模块接口；SSE 单独用 fetch。
- `src/views/`：Login / Kb / Chat / ModelConfigs。
- `src/types/`：与后端响应模型对应的 TypeScript 类型。
- `src/utils/markdown.ts`：markdown-it + highlight.js，`[n]` 自动转引用锚点。
- Chat 页的历史消息 `sources` 是 `{ "1": {...} }` 快照，流式期间是 `Source[]`，两者都要兼容。

## Git 提交规范

采用“功能分支开发 + 合并回 `main`”的流程，不要在 `main` 上直接提交：

**重要前提：用户未明确说“提交”之前，只修改工作区文件，不要执行 `git commit`、`git merge` 或 `git push`，也不要自行决定提交时机。**

用户明确要求提交后，再按以下步骤执行：

1. 从最新 `main` 切出功能分支，例如：
   ```bash
   git switch main
   git switch -c feature/xxx
   ```
2. 在功能分支上完成开发并提交，提交信息使用 `feat:` / `fix:` / `docs:` / `refactor:` 等前缀。
3. 切回 `main`，使用 `--no-ff` 合并功能分支，保留分支提交记录：
   ```bash
   git switch main
   git merge --no-ff feature/xxx -m "merge: 合并xxx功能"
   ```
4. 合并后保留功能分支，不删除；未明确要求时不要推送到远端。

## 注意事项

- `api/.env`、`api/chroma/`、`api/storage/`、`frontend/node_modules` 等已在 `.gitignore` 中，不要提交。
- 测试全部是纯函数 / 装配冒烟测试，不需要启动 MySQL/Redis。
- 更多 Windows / MySQL / Chroma / embedding 的踩坑记录见 `PITFALLS.md`；产品与阶段验收标准见 `PROJECT_PLAN.md`。
