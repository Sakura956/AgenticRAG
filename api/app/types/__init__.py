"""类型层：Pydantic 模型。

严格分层约束：types/ 层只承载数据结构，不含任何业务逻辑与数据访问。
跨层（runtime <-> service <-> repo）传递的数据一律用这里的 Pydantic 模型，不传裸 dict。
"""