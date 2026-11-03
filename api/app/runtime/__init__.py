"""运行时层：FastAPI 路由。

严格分层约束：runtime/ 只调用 service/，不直接 import repo/，
也不直接接触 sqlalchemy。所有数据以 Pydantic 模型进出。
"""