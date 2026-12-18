"""文档相关的响应模型与状态枚举。

注意：DocumentStatus 属于跨层共享的领域枚举，放在 types/ 层（无业务逻辑、无外部依赖），
repo 层（ORM 默认值）与 service 层（状态流转）都从这里引用，避免破坏分层依赖方向。
"""
import enum
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class DocumentStatus(str, enum.Enum):
    """文档解析 / 入库状态。"""

    # 待处理（上传后尚未进入 worker）
    PENDING = "pending"
    # 处理中（worker 正在解析 / 切分 / embedding）
    PROCESSING = "processing"
    # 已入库（解析 + 切分 + 向量写入全部完成）
    INDEXED = "indexed"
    # 失败（解析或 embedding 出错）
    FAILED = "failed"


class DocumentResponse(BaseModel):
    """文档元数据 + 状态响应体。"""

    id: int
    # 创建者 / 上传者 user_id
    user_id: int = 0
    # 归属组织 id：None 表示个人文档
    org_id: int | None = None
    # 归属范围：personal / org
    scope: Literal["personal", "org"] = "personal"
    # 上传者展示信息（昵称缺省取邮箱前缀）
    uploader_nickname: str | None = None
    uploader_email: str | None = None
    folder_id: int | None
    filename: str
    file_ext: str
    file_size: int
    file_hash: str
    parse_status: DocumentStatus
    chunk_count: int
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime
