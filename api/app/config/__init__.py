"""配置层：读取环境变量。

严格分层约束：config/ 层不依赖 repo/service/runtime，仅依赖标准库与 pydantic。
"""