"""数据访问层：MySQL / Chroma / 外部服务客户端 / 入库前处理。

子包划分：
- ``db/``            数据库连接与 ORM 模型
- ``repositories/``  表级仓储（``*_repo.py``），只做 SQL 读写
- ``vector/``        Chroma 向量库访问与混合检索
- ``clients/``       LLM / Embedding / 联网搜索客户端
- ``ingest/``        文件解析与文本切分
- ``crypto.py``      字段加密工具
- ``queue.py``       ARQ 任务队列

严格分层约束：
- 只有 repo/ 层允许 import sqlalchemy / chromadb / langchain。
- repo/ 只做数据读写，不包含业务规则；业务规则上移到 service/ 层。
"""
