"""应用全局配置。

通过 pydantic-settings 从环境变量 / .env 文件读取，所有服务端自身配置与密钥
一律走环境变量注入，绝不硬编码在代码中。

注意：用户的 base_url / api_key 属于租户数据，存 model_configs 表并加密，
不放进服务端环境变量；这里只放服务自身的配置与密钥。
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置对象。
    字段名与 .env 中的变量名一一对应（大小写敏感）。
    """

    # -- 基础 --------------------------------------------------------------
    # 应用名称，展示在 Swagger 标题栏
    APP_NAME: str = "Agentic RAG 知识库平台"

    # -- 数据库 ------------------------------------------------------------
    # MySQL 连接串，使用 aiomysql 异步驱动
    DATABASE_URL: str = "mysql+aiomysql://root:root@localhost:3306/rag"

    # -- Redis -------------------------------------------------------------
    # ARQ 任务队列连接串（阶段 2 开始真正的入库任务，阶段 1 先保留占位）
    REDIS_URL: str = "redis://localhost:6379"

    # -- 安全 --------------------------------------------------------------
    # JWT 签名密钥，生产环境务必替换为高强度随机串
    JWT_SECRET: str = "please-change-me"
    # JWT 签名算法
    JWT_ALGORITHM: str = "HS256"
    # Token 有效期（分钟）
    JWT_EXPIRE_MINUTES: int = 60 * 24

    # Fernet 对称加密密钥，用于加密存储租户的 api_key
    # 生成方式：python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    FERNET_KEY: str = "please-change-me"

    # -- CORS --------------------------------------------------------------
    # 允许的前端来源，逗号分隔（开发期是 Vite dev server）
    CORS_ORIGINS: str = "http://localhost:5173"

    # -- 文件与向量存储 ----------------------------------------------------
    # 上传文件落盘目录（相对 api/ 运行目录）
    STORAGE_DIR: str = "storage"
    # Chroma 向量库持久化目录（相对 api/ 运行目录）
    CHROMA_DIR: str = "chroma"
    # 单文件上传大小上限（字节），默认 50MB
    MAX_UPLOAD_SIZE: int = 50 * 1024 * 1024
    # 允许上传的文件扩展名（小写、含点，逗号分隔）
    ALLOWED_EXTENSIONS: str = ".pdf,.docx,.xlsx,.txt,.md"
    # 文本切分参数：单 chunk 目标长度 / 相邻 chunk 重叠长度（字符）
    CHUNK_SIZE: int = 800
    CHUNK_OVERLAP: int = 120

    # -- 联网搜索兜底（阶段 7，Tavily）--------------------------------------
    # Tavily API Key，留空则关闭联网兜底（知识库低相关时直接拒答）
    TAVILY_API_KEY: str = ""
    # 联网兜底单次返回的最大结果条数
    WEB_SEARCH_MAX_RESULTS: int = 5
    # Tavily 搜索接口地址（便于测试时替换为 mock 服务）
    TAVILY_API_URL: str = "https://api.tavily.com/search"
    # 联网搜索请求超时（秒），避免外部服务卡住 SSE 流
    WEB_SEARCH_TIMEOUT: float = 15.0

    # -- 系统默认模型（已废弃的 .env 兜底，字段保留避免旧 .env 启动报错）------
    # 对话链路已不再读取这三个字段；全局默认模型改由系统管理后台
    # 「默认模型与额度」页配置（system_default_models 表，api_key 加密落库）。
    DEFAULT_LLM_BASE_URL: str = "https://api.deepseek.com"
    DEFAULT_LLM_API_KEY: str = ""
    DEFAULT_LLM_MODEL: str = "deepseek-chat"
    # 流式对话是否请求 token 用量（OpenAI 的 stream_options.include_usage）。
    # 部分 OpenAI 兼容服务不支持该参数并返回 400，遇到时可设为 false。
    LLM_STREAM_USAGE: bool = True
    # 默认模型额度统计时区（自然日 / 自然月切分与前端重置时间展示）
    QUOTA_TIMEZONE: str = "Asia/Shanghai"
    # 默认 Embedding 模型（OpenAI 兼容），当前指向火山方舟 Doubao
    DEFAULT_EMBEDDING_BASE_URL: str = "https://ark.cn-beijing.volces.com/api/v3"
    DEFAULT_EMBEDDING_API_KEY: str = ""
    DEFAULT_EMBEDDING_MODEL: str = "doubao-embedding-vision-251215"

    # 让 pydantic-settings 自动从 api/.env 读取全部变量
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        """把逗号分隔的 CORS 来源拆成列表，供 CORSMiddleware 使用。"""
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def allowed_extension_list(self) -> set[str]:
        """把逗号分隔的允许上传扩展名拆成集合（统一小写），供上传接口校验。"""
        return {
            ext.strip().lower()
            for ext in self.ALLOWED_EXTENSIONS.split(",")
            if ext.strip()
        }

#lru_cache缓存装饰器：整个应用生命周期只会实例化一次 Settings 对象；
@lru_cache
def get_settings() -> Settings:
    """返回单例配置对象（带缓存，避免每次请求重复解析 .env）。"""
    return Settings()