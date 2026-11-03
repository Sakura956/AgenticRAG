"""数据访问层：MySQL / Chroma / LangChain / Tavily。

严格分层约束：
- 只有 repo/ 层允许 import sqlalchemy / chromadb / langchain。
- repo/ 只做数据读写，不包含业务规则；业务规则上移到 service/ 层。
"""