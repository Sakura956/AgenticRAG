# Agentic RAG 知识库平台 · 项目计划书

## 一、技术栈锁定

### 后端

| 层 | 选型 | 说明 |
| --- | --- | --- |
| Web 框架 | FastAPI 0.115+ | 异步原生，自带 Swagger |
| LLM 编排 | LangChain 1.x + LangGraph | 文档加载、切分、检索、LCEL 链、状态机编排 |
| 向量库 | Chroma（本地持久化） | 零运维，首版够用；预留替换接口 |
| 关系库 | MySQL 8 | 用户、文件夹、文档元数据、chunk 文本（doc_chunks）、会话、消息、模型配置、入库哈希 |
| 数据库迁移 | Alembic | SQLAlchemy 官方迁移工具，autogenerate 从模型 diff 生成增量迁移，后续改字段走 ALTER 版本化迁移 |
| 异步队列 | ARQ + Redis | async-native，与 FastAPI 同一事件循环，避免 Celery 的同步/异步冲突 |
| 文件解析 | MinerU | PDF/扫描件版式还原为 Markdown；Word/Excel/TXT 辅以 python-docx / openpyxl / TextLoader |
| Embedding | OpenAI 兼容 embedding 接口 | 复用用户配置的 Base URL / Key |
| 联网搜索 | Tavily API | 知识库低相关时的 fallback |
| 鉴权 | JWT（python-jose） | 多租户隔离的基础 |

### 前端

| 层 | 选型 | 说明 |
| --- | --- | --- |
| 前端框架 | Vue 3 + Vite + TypeScript | Composition API，Vite 热更新 |
| 状态管理 | Pinia | 轻量，管理会话列表/当前消息流/来源 |
| 路由 | Vue Router 4 | 登录、知识库、聊天、模型配置 |
| UI 组件库 | Element Plus | 表单、上传、树、抽屉、消息提示 |
| HTTP 客户端 | Axios | 请求拦截器注入 JWT、统一错误处理 |
| SSE 客户端 | fetch + ReadableStream | EventSource 不支持 POST/自定义头，用 fetch 流式读取 |
| Markdown 渲染 | markdown-it + highlight.js | 答案渲染、代码高亮、引用锚点 |

向量库和关系库的分工：MySQL 存元数据、会话、配置、幂等哈希，以及 chunk 文本副本（doc_chunks，作为 BM25 检索与引用溯源 excerpt 的统一文本源）；Chroma 存 chunk 向量及文本（向量路召回用）。检索时向量路用 Chroma（where: user_id/folder_id），BM25 路用 doc_chunks（按 user_id/folder_id 加载），两路结果对齐融合，均强制租户/文件夹过滤，避免跨用户泄露。

## 二、系统架构（严格分层）

参照生产级 RAG 项目的分层规则，依赖只能向下流动。Provider SDK（`langchain-openai` / `openai` / `chromadb` / `sqlalchemy`）只允许出现在 repo/ 层；`langchain-core` / `langgraph` 的编排原语允许出现在 service/ 层。

```text
agentic-rag/
├── api/                          # FastAPI 后端
│   ├── main.py
│   ├── app/
│   │   ├── types/                # Pydantic 模型，无业务逻辑
│   │   ├── config/               # pydantic-settings 读取环境变量
│   │   ├── repo/                 # 数据访问：MySQL、Chroma、LangChain、Tavily
│   │   ├── service/              # 业务逻辑：调用 repo，返回 types
│   │   ├── runtime/              # FastAPI 路由：调用 service，不碰 repo
│   │   └── worker/               # ARQ 任务函数
│   └── .env
├── frontend/                     # Vue 3 前端
│   ├── index.html
│   ├── vite.config.ts
│   └── src/
│       ├── api/                  # 接口封装：axios + fetch/SSE
│       ├── stores/               # Pinia
│       ├── router/               # Vue Router
│       ├── views/                # 页面
│       ├── components/           # 通用组件
│       └── types/                # TS 类型定义
└── docker-compose.yml            # MySQL / Redis / 后端 / 前端编排
```

硬性约束（写进 Claude Code 的 system prompt）：

- repo/ 层之外禁止 import provider SDK（`openai` / `langchain-openai` / `chromadb` / `sqlalchemy`）。
- service/ 层可以使用 `langchain-core` / `langgraph` 的编排原语（LCEL、消息类型、StateGraph）。
- runtime/ 层不得直接 import repo/，只能调 service/。
- 跨层数据一律用 Pydantic 模型，不传裸 dict。

上述约束只作用于 api/ 后端。前端按 views → components → api/stores 分层，组件与视图不得直接发请求，统一走 api/ 封装。

## 三、前端设计（Vue 3）

### 页面清单

| 页面 | 路由 | 对应阶段 |
| --- | --- | --- |
| 登录 / 注册 | /login | 阶段 1 |
| 模型配置管理 | /settings/models | 阶段 1 |
| 知识库（文件夹树 + 文档上传/列表） | /kb | 阶段 2 |
| 会话列表 + 聊天主界面 | /chat/:id | 阶段 3–5 |
| 来源引用面板 | 聊天页内嵌 | 阶段 4–5 |

### 关键实现要点

- 鉴权：axios 请求拦截器注入 `Authorization: Bearer <token>`；401 统一跳登录；token 存 localStorage（若后端改 httpOnly cookie 则改用 cookie）。
- SSE：`EventSource` 不支持 POST 和自定义请求头，用 `fetch` + `ReadableStream` + `TextDecoder` 逐行解析 `data:` 事件。
- 事件渲染：按 `type` 分发 —— `status` 更新检索进度、`sources` 先渲染引用锚点、`token` 逐字追加、`done` 收尾并启用引用跳转、`heartbeat` 保持连接。
- Markdown：`markdown-it` 渲染答案，`highlight.js` 高亮代码块；正文中的 `[1]` `[2]` 引用编号转成可点击锚点，联动来源面板。
- 状态：Pinia 管理持久化的 conversation 列表、当前 message 流、sources 集合。
- 安全边界：前端只负责展示层隔离，真正的多租户隔离由后端 Chroma where 过滤保证，前端不靠隐藏实现安全。

## 四、数据库设计（MySQL）

```sql
-- 通用约定：所有表统一带 created_at / updated_at；软删除用 is_deleted TINYINT(1) DEFAULT 0。
-- 删除一律 UPDATE ... SET is_deleted = 1，查询默认过滤 is_deleted = 0。

-- 用户表
users (
  id,                                               -- 主键，自增
  email,                                            -- 登录邮箱
  password_hash,                                    -- 密码哈希（argon2 / bcrypt）
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0                   -- 软删除：0 正常 / 1 已删除
)

-- 文件夹表
folders (
  id,                                               -- 主键，自增
  user_id,                                          -- 所属用户 id
  name,                                             -- 文件夹名称
  description,                                      -- 描述，参与检索上下文注入
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  INDEX(user_id)                                    -- 按用户查询
)

-- 文档表（元数据 + 入库状态）
documents (
  id,                                               -- 主键，自增
  user_id,                                          -- 所属用户 id
  folder_id,                                        -- 所属文件夹 id（可空，根目录）
  filename,                                         -- 原始文件名
  file_ext,                                         -- 扩展名
  file_size,                                        -- 文件大小（字节）
  file_hash CHAR(64),                               -- SHA-256，用于增量幂等
  storage_path,                                     -- 物理存储路径
  parse_status ENUM('pending','processing','indexed','failed'),  -- 解析/入库状态
  chunk_count,                                      -- 切分后的 chunk 数量
  created_at,                                       -- 上传时间
  updated_at,                                       -- 更新时间
  indexed_at,                                       -- 入库完成时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  UNIQUE(user_id, file_hash),                       -- 同一用户重复文件直接拒绝
  INDEX(user_id, folder_id)                         -- 按用户 + 文件夹查询
)

-- 文档切片表（chunk 文本写 MySQL，供 BM25 与引用溯源；向量写 Chroma）
doc_chunks (
  id,                                               -- 主键，自增
  document_id,                                      -- 所属文档 id
  user_id,                                          -- 所属用户 id（冗余，租户过滤）
  folder_id,                                        -- 所属文件夹 id（冗余，按文件夹检索）
  chunk_index,                                      -- chunk 在文档内的序号
  content TEXT,                                     -- chunk 文本（与 Chroma 同步写一份）
  chunk_hash CHAR(64),                              -- chunk 哈希（与 doc_index_records 对应）
  sheet_name NULL,                                  -- 来源 sheet 名（Excel 专有）
  heading NULL,                                     -- 来源标题层级（Markdown 专有）
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  INDEX(user_id, folder_id),                        -- BM25 按用户 + 文件夹加载
  INDEX(document_id)                                -- 删除/溯源按文档查
)

-- 入库记录表（幂等细粒度：每个 chunk 的哈希）
doc_index_records (
  id,                                               -- 主键，自增
  document_id,                                      -- 所属文档 id
  chunk_hash CHAR(64),                              -- 单个 chunk 的哈希
  chroma_id,                                        -- Chroma 中的向量 id
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  UNIQUE(document_id, chunk_hash)                   -- chunk 级幂等去重
)

-- 会话表
conversations (
  id,                                               -- 主键，自增
  user_id,                                          -- 所属用户 id
  title,                                            -- 会话标题
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  INDEX(user_id)                                    -- 按用户查询
)

-- 消息表（LangChain SQLChatMessageHistory 兼容）
chat_messages (
  id,                                               -- 主键，自增
  conversation_id,                                  -- 所属会话 id
  user_id,                                          -- 所属用户 id（冗余，便于多租户过滤）
  role ENUM('human','ai','system'),                 -- 消息角色
  content TEXT,                                     -- 消息内容
  sources JSON NULL,                                -- 引用溯源快照
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  INDEX(conversation_id, user_id)                   -- 按会话 + 用户查询
)

-- 模型配置表（每个用户可多套，一套为默认）
model_configs (
  id,                                               -- 主键，自增
  user_id,                                          -- 所属用户 id
  label,                                            -- 配置标签 / 名称
  base_url,                                         -- OpenAI 兼容接口地址
  api_key_encrypted,                                -- 加密后的 API Key（Fernet）
  model_name,                                       -- Chat 模型名
  embedding_model_name,                             -- Embedding 模型名
  is_default BOOLEAN,                               -- 是否默认配置
  created_at,                                       -- 创建时间
  updated_at,                                       -- 更新时间
  is_deleted TINYINT(1) DEFAULT 0,                  -- 软删除：0 正常 / 1 已删除
  INDEX(user_id)                                    -- 按用户查询
)
```

软删除与唯一索引的冲突：documents 的 `UNIQUE(user_id, file_hash)` 在软删后仍会拦截同名文件的重新上传。建议用生成列做「部分唯一索引」——`active_file_hash VARCHAR(64) GENERATED ALWAYS AS (IF(is_deleted=0, file_hash, NULL)) STORED` + `UNIQUE(user_id, active_file_hash)`，软删行 file_hash 落到 NULL 即不冲突。

documents.file_hash 和 doc_index_records.chunk_hash 共同构成两级幂等：文件级去重在上传时拦截，chunk 级去重由自建 doc_index_records 表实现——入库前按 (document_id, chunk_hash) 查重跳过，写入 Chroma 后回填 chroma_id；不引入 LangChain SQLRecordManager，避免与自建表两套幂等机制打架。

### 迁移策略（Alembic）

- 用 Alembic 管理 schema 演进：首次 `alembic revision --autogenerate` 建立全部表，之后每次改字段再 autogenerate 生成增量迁移。
- 迁移脚本进 git 且只增不改；生产升级 `alembic upgrade head`，回滚 `alembic downgrade -1`。
- Alembic 用同步引擎跑迁移（async 引擎用 `run_sync` 包裹）；模型定义在 repo/ 层，`env.py` 指向同一个 `Base.metadata`。

## 五、模块拆分与开发顺序

按“每个阶段结束时系统可运行、可验证”的原则切分。建议按以下 7 个阶段递进，不要一次性生成全部代码。前端在每个阶段与后端同步交付对应页面，阶段结束即可联调。

### 阶段 1：项目骨架 + 鉴权 + 模型配置

**交付物**：可启动的 FastAPI 应用，Swagger 可访问；用户注册/登录；模型配置 CRUD。

**关键点**：

- .env 中只放 DATABASE_URL、REDIS_URL、JWT_SECRET。
- model_configs.api_key 加密存储（Fernet），接口返回时脱敏为 sk-****last4。
- 模型配置支持 OpenAI 兼容的 base_url / api_key / model_name，同时可配 embedding model name。Embedding 和 Chat 共用同一套 provider 配置，但允许不同模型名。
- 修改 embedding_model_name 属于高危操作：不同模型向量维度/语义空间不一致，旧向量会失效。前端必须二次确认并提示「需重建该知识库的向量」，后端触发全量重建（清空该用户 Chroma 向量后重新入库）。

**验收**：用 curl 注册用户 → 登录拿 JWT → 创建模型配置 → 列表返回脱敏 key。

**前端交付**：登录/注册页 + 模型配置管理页（脱敏展示 key）。

### 阶段 2：文件夹 + 文档上传 + 异步入库管线

**交付物**：文件夹 CRUD；多格式上传接口；ARQ 任务完成“解析 → 切分 → embedding → Chroma 写入 → MySQL 状态更新”。

**关键点**：

- 上传接口只做三件事：校验扩展名、计算 SHA-256、写入 documents（状态 pending），然后 arq.enqueue_job("index_document", doc_id) 立即返回。
- ARQ 任务中按扩展名分派 `BaseLoader` 子类（输出 LangChain `Document`）：
  - PDF：pypdf 逐页抽文本；扫描件 / 复杂版式后续可替换为 MinerU。
  - Word：python-docx。
  - Excel：openpyxl，按 sheet 逐 sheet 读取为文本，sheet 名写入 metadata，便于后续按 sheet 检索。
  - Markdown：按标题切结构块，标题写入 metadata。
  - TXT：整体读入，utf-8 解码。
- 切分策略：`RecursiveCharacterTextSplitter`，chunk_size=800，overlap=120；中文 separators 覆盖句末标点，尽量不把表格行 / 段落从中间硬断。
- 每个 chunk 的 metadata 必须包含：user_id、folder_id、document_id、filename、chunk_index。user_id 和 folder_id 是 Chroma where 过滤的依据。
- 切分后双写：chunk 文本同步写 doc_chunks（含 user_id / folder_id / sheet_name / heading），向量写 Chroma。doc_chunks 是 BM25 与引用溯源的文本源，Chroma 只负责向量检索。
- 幂等自实现（不引入 LangChain SQLRecordManager）：入库前按 (document_id, chunk_hash) 查 doc_index_records，已存在则跳过 embedding 与 doc_chunks 写入；写入 Chroma 后把 chroma_id 回填 doc_index_records。

**验收**：上传 5 种格式各一份 → 轮询状态变为 indexed → Chroma 中 collection.count() 增加 → 重复上传同一文件返回“文件已存在”或触发幂等跳过（chunk 数不变）。

**前端交付**：知识库页（文件夹树 + 上传 + 文档列表，轮询 parse_status 状态）。

### 阶段 3：问答基础路径（不使用知识库）

**交付物**：POST /chat 支持纯 LLM 对话，带多轮记忆，非流式。

**关键点**：

- 从 model_configs 取当前用户的默认配置，用 `ChatOpenAI` 指向自定义 base_url。
- 会话记忆：把 `chat_messages` 行转成 LangChain `HumanMessage` / `AIMessage`，用 `trim_messages` 裁剪最近 N 条（建议 10 条）。落库仍由 `ChatMessageRepo` 负责，因为要保存 `sources` 快照并控制事务。
- 追问改写：当检测到当前问题是 FOLLOW_UP（如“那这个呢”“再详细说说”）时，先让 LLM 把问题改写成独立问题，再进入后续流程。这一步在纯对话和 RAG 路径中共用。
- 多租户：所有查询强制 WHERE user_id = ?。

**验收**：同一 conversation_id 下连续追问，模型能正确理解指代；切换另一个用户，看不到前一个用户的会话。

**前端交付**：基础聊天页（非流式，多轮会话列表）。

### 阶段 4：RAG 管线 + 双路召回 + 引用溯源（非流式）

**交付物**：POST /chat 在 use_kb=true 时走完整 RAG，返回答案 + 结构化 sources。

**关键点**：

- 检索范围控制：如果用户传了 folder_id，先从 MySQL 校验该文件夹属于当前用户，再把该文件夹的 description 拼入查询改写 Prompt，同时把 folder_id 作为 Chroma where 条件。
- 双路召回：
  - 向量路：Chroma similarity search，where={"user_id": ..., "folder_id": ...}，top_k=20。
  - BM25 路：从 doc_chunks 按 user_id（可选 folder_id）加载 chunk 文本，用 rank_bm25 建内存索引；或直接用 MySQL 8 的 FULLTEXT + WITH PARSER ngram（中文必须用 ngram 分词器，不能默认分词）。中文仍需处理虚词噪声：对单字 CJK 降权、对短语整体命中加权。
- RRF 融合：score = Σ 1/(k + rank)，k=60。注意两个通道的分数必须先归一化到可比量级再融合，否则余弦相似度会压过 BM25 名次分。
- 低相关兜底：融合后最高分低于阈值 → 不调用 LLM 编造，返回固定拒答话术，并触发联网搜索路径（阶段 7）。
- 引用溯源：检索到的每个 chunk 带 [1] [2] 编号拼入 Prompt，system prompt 强制“答案中的每个关键陈述必须标注来源编号；上下文中没有依据时明确说不知道”。返回体中 sources 字段给出编号到 {filename, chunk_index, document_id, excerpt} 的映射，excerpt 直接从 doc_chunks 取，不回 Chroma 捞。
- 不使用知识库路径：与阶段 3 完全一致，代码上通过一个 retrieval_service 的条件分支隔离，不要在路由层散落 if use_kb。

**验收**：构造 10 条问题，其中 3 条知识库中无答案 → 这 3 条必须拒答而非硬编；有答案的问题返回的 sources 中至少一条与人工标注的正确来源一致。

**前端交付**：聊天页的来源引用面板（渲染结构化 sources）。

### 阶段 5：流式输出（SSE）+ 引用同步推送

**交付物**：POST /chat/stream，SSE 流式返回 token + 状态事件 + 引用事件。

**关键点**：

- 采用“一次检索、一次 LLM 调用、双路输出”：流开始前先发 status 事件（retrieving → reading N sources），检索完成后立即发 sources 事件（结构化 JSON），然后再开始 token 流。
- SSE 事件类型固定为：status | sources | token | done | error | heartbeat。每 15 秒发一次 heartbeat，防止代理断开。
- 使用 StreamingResponse + media_type="text/event-stream"。RAG 路径用 LangGraph 的 `graph.astream(stream_mode=["updates","messages"])`：`updates` 发 sources / usage，`messages` 发 token；普通路径用 LCEL 的 `astream`。不要用同步 `stream()` 阻塞事件循环。
- 前端按 type 渲染：sources 到达时先渲染引用锚点，token 到达时逐字追加，done 时启用引用跳转。

**验收**：curl -N 调用流式接口，能在第一个 token 到达前看到 status 和 sources 事件；答案结束后 done 事件包含 usage 信息（如有）。

**前端交付**：流式聊天页（fetch 流式读取，逐字渲染 + 引用锚点 + 心跳）。

### 阶段 6：增量入库完善 + 多租户收口

**交付物**：文档删除/更新触发向量清理；全链路租户隔离验证通过。

**关键点**：

- 删除文档：documents 置 is_deleted=1（软删）→ ARQ 任务按 document_id 从 doc_index_records 查 chroma_id 列表批量删 Chroma 向量 → 软删 doc_index_records 与 doc_chunks。
- 更新文档（重新上传同名但内容变化）：file_hash 变化 → 新 document 记录 → 任务先删旧 document 的向量，再按幂等逻辑写入新 chunk。
- 多租户收口检查清单：
  - 每一个 service 方法的首个参数是 user_id。
  - Chroma 查询必须带 user_id 过滤，不允许全库检索。
  - conversations / chat_messages 的查询强制 user_id 条件。
  - 会话隔离：仍以 `conversation_id` + `user_id` 查询；LangGraph 节点的 `user_id` / `folder_id` 通过闭包注入，绝不放进提示词或 tool schema。

**验收**：用户 A 上传文档后，用户 B 提问相同问题，B 的 RAG 路径检索不到 A 的任何 chunk；A 删除文档后，A 再次提问不再命中该文档内容。

**前端交付**：文档删除 / 重新上传入口。

### 阶段 7：联网搜索兜底 + 评估脚本

**交付物**：知识库低相关时自动调用 Tavily；一个可运行的评估脚本，输出 Hit@1 / MRR。

**关键点**：

- 联网搜索作为 Agent 工具 接入：在 RAG 管线融合后判断 top_score < threshold 或答案生成时 LLM 声明“上下文不足”，则调用 tavily_search，将结果作为补充上下文二次生成，并在 sources 中标记 source_type: "web"。
- 评估脚本不依赖 RAGAS 重依赖，先用轻量指标：准备 15–20 条 {question, relevant_document_id}，跑检索路径，计算 Hit@1 和 MRR。这足以在简历上给出“混合检索后 Hit@1 从 X 提升到 Y”的量化结论。
- 可选：同一套评估集跑“纯向量 vs 混合+RRF”两组，输出对比表格，作为简历素材。

**验收**：评估脚本一条命令输出指标表格；联网兜底在知识库空文件夹场景下能返回带 web 来源的答案。

**前端交付**：web 来源展示（source_type="web" 标记）。

### 阶段 8：全链路 LangChain 1.x + LangGraph

**交付物**：在不改变 API / SSE / 数据库契约的前提下，把内部实现替换为 LangChain 1.x + LangGraph，并保留旧接口行为。

**关键点**：

- 加载 / 切分：`BaseLoader` 子类输出 `Document`；`RecursiveCharacterTextSplitter` 使用中文 separators。
- Embedding / 向量库：用适配器包住现有 `Embedder` / `VectorStore`，不直接用 `langchain_chroma.Chroma`（会绕过跨进程段缓存刷新）。
- 检索：`KnowledgeBaseRetriever` + `BM25Retriever(preprocess_func=_tokenize)` + `EnsembleRetriever(id_key="chunk_key")`。
- 编排：普通对话走 LCEL；RAG 走 LangGraph 状态机（rewrite → retrieve → web_search / reject → generate）。
- 流式：`graph.astream(stream_mode=["updates","messages"])`，`updates` 发 sources / usage，`messages` 只转发 `generate` 节点的 token。
- 记忆：使用 LangChain 消息类型与 `trim_messages`；落库仍由 `ChatMessageRepo` 负责，保存 `sources` 快照。
- 依赖：`langchain-openai>=1.0` 要求 `openai>=2.45`，原 `openai<2.0` pin 必须同步放宽；`EnsembleRetriever` 在 `langchain-classic`，`BM25Retriever` 在 `langchain-community`。

**验收**：`pytest` 全绿；SSE 事件顺序仍为 `status → sources → token* → done`；同一问题在纯向量 / 混合检索下的评估指标可对比。

## 六、关键实现要点

- **SSE 不要穿插 yield metadata。** 答案流和 sources 必须是独立事件，检索完成后一次性推送 sources，不要在 for token in stream 中间穿插 yield，否则前端无法区分。
- **RRF 融合前先归一化。** 向量路和 BM25 路的分数尺度不同，直接相加会让余弦相似度主导。两路各自按本轮最高分归一化后再除以 k + rank。
- **ARQ 任务必须幂等。** 任务可能因 worker 重启被重试，入库逻辑要用 doc_index_records 的 UNIQUE(document_id, chunk_hash) 兜底，重复执行不产生重复向量。
- **文件夹描述的两处注入。** 第一处：用户选中文件夹时，把 folder.description 拼入查询改写 Prompt，让改写后的 query 带上领域背景。第二处：作为 Chroma where 的 folder_id 过滤条件。两处都要做，否则“文件夹”只是一个 UI 概念。
- **Excel 按 sheet 切。** 每个 sheet 作为一个独立文档单元处理，metadata 记录 sheet_name，避免多 sheet 内容混在一个 chunk 里。表格行尽量作为原子块，不与前后散文重叠。
- **中文 BM25 的虚词问题。** 如果自己实现 BM25，对单个中文字符降权（如 0.3），对查询中的连续词组做整体命中加权，避免“是什么意思”这类虚词把真正的关键词挤出排名。
- **api_key 加密存储。** 用 cryptography.fernet，密钥从环境变量读。接口永远不返回明文，只返回末四位。
- **修改 embedding 模型必须重建向量。** 不同 embedding 模型的维度/语义空间不一致，直接换模型会让旧向量报废。改 embedding_model_name 要二次确认并提示「需重建该知识库的向量」，随后清空该用户 Chroma 并全量重新入库。
- **前端 SSE 用 fetch 而非 EventSource。** 流式接口是 POST 且要带 Authorization 头，EventSource 不支持，必须用 fetch + ReadableStream 手动解析 SSE。

## 七、API 接口清单（前端 ↔ 后端）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | /auth/register | 注册 |
| POST | /auth/login | 登录，返回 JWT |
| GET / POST / PUT / DELETE | /folders | 文件夹 CRUD |
| POST | /documents/upload | 上传文档（返回 doc_id） |
| GET | /documents | 文档列表（前端轮询 parse_status） |
| DELETE | /documents/{id} | 删除文档（触发向量清理） |
| GET / POST / PUT / DELETE | /model-configs | 模型配置 CRUD（脱敏返回） |
| GET | /conversations | 会话列表 |
| POST | /chat | 非流式问答（use_kb 参数） |
| POST | /chat/stream | SSE 流式问答 |

## 八、环境变量清单

后端 api/.env：

- DATABASE_URL=mysql+aiomysql://user:pass@localhost:3306/rag
- REDIS_URL=redis://localhost:6379
- JWT_SECRET=<随机串>
- FERNET_KEY=<cryptography.fernet 生成>
- CHROMA_DIR=./chroma_data
- STORAGE_DIR=./storage
- TAVILY_API_KEY=<阶段 7 填>

说明：用户的 base_url / api_key 属于租户数据，存 model_configs 表并加密，不放进服务端环境变量；环境变量只放服务自身配置与密钥。

前端 frontend/.env：

- VITE_API_BASE_URL=http://localhost:8000

## 九、部署与运维

- docker-compose 编排 MySQL 8、Redis、FastAPI、ARQ worker，以及构建后的前端静态资源（或由 Nginx 托管）。
- Nginx 反向代理：`/api` → FastAPI，`/` → 前端；SSE 需 `proxy_buffering off`、`proxy_read_timeout` 调大、响应加 `X-Accel-Buffering: no`。
- CORS：开发期用 Vite dev server proxy 转发 `/api`，或后端 CORSMiddleware 白名单；生产同源部署则无需 CORS。
- 密钥管理：JWT_SECRET / FERNET_KEY 从环境变量或密钥管理系统读取，不落库、不进 git。