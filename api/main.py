"""FastAPI 应用入口。"""
"""启动命令：uvicorn main:app --reload --host 127.0.0.1 --port 8000"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import get_settings
#全部路由模块，就是runtime 层（路由层），所有 HTTP 接口定义分散在这 6 个路由文件，main 只负责导入注册
from app.runtime import (
    admin_routes,#系统管理后台 `/admin`
    auth_routes,#登录、注册 `/auth`
    chat_routes,#对话接口，包含 SSE 流式问答 `/chat`、`/chat/stream`
    conversation_routes,#会话管理 `/conversations`
    default_model_routes,#用户端默认模型额度状态 `/default-model`
    document_routes,#文档上传、删除、查询 `/documents`
    folder_routes,#知识库文件夹 CRUD `/folders`
    model_config_routes,#LLM/Embedding 模型配置管理 `/model‑configs`
    notification_routes,#站内通知 `/notifications`
    organization_routes,#组织、成员与邀请 `/orgs`、`/invites`
)

#读取`.env`环境变量生成全局配置单例(做了lru_cache缓存，只会读取一次环境配置,来自`app/config/settings.py`)
settings = get_settings()#获取全局配置对象

# 创建应用实例；Swagger 文档默认挂在 /docs
#`title`取自环境变量`APP_NAME`
app = FastAPI(title=settings.APP_NAME)

#CORS 跨域中间件
#CORS：允许前端开发服务器跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,#允许请求携带 Cookie、Authorization JWT 请求头
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
#.router：访问这个模块里面定义的 router = APIRouter(...) 实例
app.include_router(auth_routes.router)
app.include_router(model_config_routes.router)
app.include_router(folder_routes.router)
app.include_router(document_routes.router)
app.include_router(conversation_routes.router)
app.include_router(chat_routes.router)
app.include_router(organization_routes.router)
app.include_router(organization_routes.invites_router)
app.include_router(notification_routes.router)
app.include_router(default_model_routes.router)
app.include_router(admin_routes.router)


@app.get("/health", tags=["健康检查"], summary="探活接口")
async def health() -> dict[str, str]:
    """返回服务存活状态，供部署探针使用。"""
    return {"status": "ok"}