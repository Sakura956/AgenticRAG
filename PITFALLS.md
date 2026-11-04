# 踩坑记录

记录本项目开发/部署过程中实际踩过的坑，以及当前环境下的注意事项。
每个坑按「现象 → 原因 → 解决」整理，后续阶段遇到新坑继续往这里追加。

---

## 一、Windows 终端 / 文件编码（重灾区，都是 GBK 惹的祸）

### 1. alembic.ini 中文注释导致迁移崩溃 ⚠️ 已踩

- **现象**：在中文 Windows 上跑 `alembic upgrade head` 直接报
  `UnicodeDecodeError: 'gbk' codec can't decode byte 0xae in position 43`
- **原因**：中文 Windows 默认 locale 是 GBK，Alembic 用 `encoding="locale"` 读 `alembic.ini`，
  而文件是 UTF-8，中文注释解码失败。
- **解决**（二选一）：
  - `alembic.ini` 里的注释全部用英文 / 纯 ASCII（本项目已改好）；
  - 或运行前执行 `export PYTHONUTF8=1`（Git Bash）/ `set PYTHONUTF8=1`（cmd）。

### 2. curl 内联中文 JSON 报 `error parsing the body` ⚠️ 已踩

- **现象**：`curl -d '{"label":"默认",...}'` 返回 `{"detail":"There was an error parsing the body"}`。
- **原因**：Git Bash 把命令里的中文按 GBK 传给 curl，字节不是合法 UTF-8，FastAPI 解析 body 失败。
- **解决**：把 JSON 写成 UTF-8 文件再用 `--data-binary` 发：
  ```bash
  cat > /tmp/create.json <<'EOF'
  {"label":"默认","base_url":"...","api_key":"...","model_name":"..."}
  EOF
  curl -X POST http://localhost:8000/model-configs \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    --data-binary @/tmp/create.json
  ```
  - 纯英文 body 不受影响；中文 body 也可以直接在 Swagger（`/docs`）或浏览器里点。

---

## 二、数据库连接

### 3. .env 的 root:root 与本机 MySQL 密码不符 ⚠️ 已踩

- **现象**：连接报 `Access denied for user 'root'@'localhost' (using password: YES)`。
- **原因**：`docker-compose.yml` 里配的是 `MYSQL_ROOT_PASSWORD: root`，但本机**没装 docker**，
  用的是原生 MySQL 8，root 密码不是 `root`。
- **解决**：把 `api/.env` 的 `DATABASE_URL` 密码改成真实密码。
  - 建议不用 root，建专用账号：
    ```sql
    CREATE USER 'rag'@'localhost' IDENTIFIED BY 'rag123';
    GRANT ALL PRIVILEGES ON rag.* TO 'rag'@'localhost';
    FLUSH PRIVILEGES;
    ```
    然后 `DATABASE_URL=mysql+aiomysql://rag:rag123@localhost:3306/rag`。

### 4. Alembic 只建表、不建库 ⚠️ 潜在

- **现象**：`alembic upgrade head` 报 `Unknown database 'rag'`。
- **原因**：迁移脚本只负责建表，不会帮你 `CREATE DATABASE`。
- **解决**：先手动建库（或 docker 里用 `MYSQL_DATABASE: rag` 自动建），再跑迁移。

### 5. MySQL 8 认证插件 caching_sha2_password ⚠️ 潜在

- **现象**：新用户连不上，报认证相关错误。
- **原因**：`aiomysql 0.2.x` 尚不支持 MySQL 8 默认的 `caching_sha2_password`。
- **解决**：创建用户时显式指定旧插件：
  ```sql
  CREATE USER 'rag'@'localhost' IDENTIFIED WITH mysql_native_password BY 'rag123';
  ```
  - docker-compose 里已用 `command: --default-authentication-plugin=mysql_native_password` 处理。
  - 本机 root 若已能连上（本项目的 `root:123456` 已实测可用），说明无需额外处理。

---

## 三、安全 / 密钥（设计层注意，别踩）

- **api_key 永不返回明文**：接口统一返回 `api_key_masked`（`****末4位`），只有写入时接收明文。
- **FERNET_KEY 必须用命令生成**，不能随便填：
  ```bash
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- **密码哈希 bcrypt 72 字节截断**：`RegisterRequest` 已显式限制 `max_length=72`，前端表单同步校验 6~72。
- **JWT_SECRET / FERNET_KEY**：开发期可用占位值，上生产前必须换成高强度随机串；两者都只放 `.env`，不进 git。

---

## 四、后续阶段预警（来自计划书，先挂号）

进入阶段 2 起再踩到就补到对应小节：

- MySQL FULLTEXT 中文检索必须用 `WITH PARSER ngram`，不能用默认分词。
- RRF 融合前两路分数要先归一化，否则余弦相似度会压过 BM25。
- 修改 `embedding_model_name` 必须二次确认并重建向量（前端已做确认弹窗）。
- 前端 SSE 用 `fetch` + `ReadableStream`，不能用 `EventSource`（它不支持 POST + 自定义头）。
- ARQ 入库任务必须幂等，靠 `doc_index_records` 的 `UNIQUE(document_id, chunk_hash)` 兜底。

---

## 五、阶段 2：依赖安装与运行 ⚠️ 已踩

### 6. chromadb 在 Windows + Python 3.12 装不上（底层缺 wheel）

- **现象**：`pip install chromadb` 报
  `error: Microsoft Visual C++ 14.0 or greater is required`（在编译 `chroma-hnswlib` 时报）。
- **原因**：chromadb（0.5.11～0.6.3）精确 pin 了 `chroma-hnswlib==0.7.6`；
  而 `chroma-hnswlib 0.7.6` 的 Windows wheel **只覆盖 Python 3.7～3.11，没有 3.12**，
  于是 pip 退回源码编译，要求 MSVC。3.12 的 Windows wheel 只有 `chroma-hnswlib 0.7.5` 有。
- **解决（本项目采用，强制用 0.7.5）**：
  ```bash
  M="-i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 60"
  pip install chroma-hnswlib==0.7.5 $M
  pip install chromadb==0.6.3 --no-deps $M          # 跳过 chromadb 对 0.7.6 的精确 pin
  pip install arq openai pypdf python-docx openpyxl python-multipart $M
  # 再补 chromadb 的传递依赖（剔除 chroma-hnswlib）：
  pip install build posthog onnxruntime opentelemetry-api \
      opentelemetry-exporter-otlp-proto-grpc opentelemetry-instrumentation-fastapi \
      opentelemetry-sdk tokenizers pypika overrides importlib-resources grpcio \
      typer kubernetes tenacity mmh3 orjson rich $M
  ```
  - 0.7.5 与 0.7.6 仅 patch 差异、API 兼容，实测 add/count/query 正常。
  - 代价：`requirements.txt` 无法一键复现，重装环境需按上面步骤来。
  - 备选方案：装 Python 3.11（0.7.6 有 cp311 win wheel）重建 venv，最干净。

### 7. pip 官方源超时（国内网络）

- **现象**：`pip install` 报 `ReadTimeoutError ... files.pythonhosted.org`、`from versions: none`。
- **解决**：加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`（清华镜像），并 `--timeout 60`。

### 8. posthog 版本过新导致 chromadb 遥测报错（非致命）

- **现象**：运行 chromadb 时刷 `Failed to send telemetry event: capture() takes 1 positional argument but 3 were given`。
- **原因**：chromadb 0.6.3 是按 posthog 2.x/3.x 写的，pip 装到了 7.x，`capture()` 签名变了。
- **影响**：仅遥测上报失败，不影响功能；但每次向量操作都会刷一行 warning，日志噪音很大。
- **解决**：`requirements.txt` 已显式锁 `posthog>=3.5,<4`；同时
  [vector_store.py](api/app/repo/vector/vector_store.py) 创建 client 时传 `anonymized_telemetry=False`，
  双保险（3.x 会真正尊重该开关，不再尝试上报）。

### 9. Redis 需手动启动（本机原生安装，非 docker）

- **现象**：ARQ worker 启动报 `redis.exceptions.TimeoutError: Timeout connecting to server`。
- **原因**：本机没装 docker，Redis 是原生 Windows 版（`C:\Redis\Redis\redis-server.exe`），不会自启。
- **解决**：启动后端前先起 Redis：
  ```bash
  /c/Redis/Redis/redis-server.exe   # 或 Windows 服务方式注册为开机自启
  ```

### 10. 配置了 embedding_model_name 就走真实 API，本地验证要用降级伪向量

- **现象**：上传后文档卡 `processing` → 最终 `failed`，worker 报 `openai.APITimeoutError`。
- **原因**：`index_service._build_embedder` 只要用户的默认配置里有 `embedding_model_name`，
  就用 `base_url + api_key` 调真实 OpenAI 兼容接口；测试用的假 key 会超时/报错。
- **解决**：本地无有效 key 时，把默认配置的 `embedding_model_name` 清空（置 null），
  入库自动降级为 `DeterministicEmbedder`（确定性伪向量），流程即可跑通、Chroma count 正常增加。

---

## 六、阶段 3：系统默认模型 + 火山方舟 embedding ⚠️ 已踩

### 11. 火山方舟 embedding 是非标准 multimodal 端点，且不支持批量

- **现象**：
  - 用标准 OpenAI SDK `embeddings.create` 报 `InvalidEndpointOrModel.NotFound`；
  - 走 `/embeddings/multimodal` 时，一次传多条 input 也只返回**单个**向量（`data` 是对象不是数组）。
- **原因**：火山方舟的 Doubao-embedding 系列（如 `doubao-embedding-vision-251215`）走
  `/embeddings/multimodal`，input 需用 `{"type": "text", "text": ...}` 封装（为图文多模态设计）；
  该端点每次只产出一个 dense embedding，**不支持像 OpenAI 那样批量返回**。
- **解决**：在 [embedding.py](api/app/repo/clients/embedding.py) 写了专用 `VolcanoArkEmbedder`，
  按 base_url 含 `volces.com` 自动分流，逐条 POST 并解析 `data["embedding"]`。
  - 注意：逐条请求对 chunk 多的文档较慢、易触 QPS 上限；追求效率可换文本版
    `doubao-embedding-text-*` 模型（走标准 `/embeddings` 端点、支持批量）。

### 12. 换 embedding 模型维度不一致 → Chroma 报 InvalidDimensionException

- **现象**：上传入库报
  `chromadb.errors.InvalidDimensionException: Embedding dimension 2048 does not match collection dimensionality 384`。
- **原因**：Chroma collection 的维度在**首次创建时固定**。之前用 384 维的降级伪向量建了
  collection，换到火山 2048 维后维度对不上。
- **解决**：清空 Chroma 数据目录（`api/chroma/`）后重启 worker，让 collection 以新维度重建。
  - 这正是计划书「修改 embedding 模型必须重建向量」的实例：换 embedding 模型（尤其维度变化）后，
    旧向量全部失效，必须重建整个知识库向量。
  - 现已自动化：修改默认配置的 embedding 模型 / 地址后，后端会自动投递
    `rebuild_embeddings` 任务，按 `doc_chunks` 重新向量化并替换旧向量；若维度变化且该用户
    独占 collection，会自动删除重建 collection。**但 collection 是所有租户共用的**：
    若库里还有其他用户的向量，无法只重建当前用户，任务会报错，仍需人工清空 `api/chroma/`
    全量重建（单用户部署不受影响）。
