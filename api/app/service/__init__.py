"""业务逻辑层：调用 repo 完成业务，返回 types 中的 Pydantic 模型。

严格分层约束：service/ 只允许向下调用 repo/ 与 config/，不直接接触路由细节；
也不得被 config/ 或 types/ 反向依赖。
"""