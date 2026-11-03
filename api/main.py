"""FastAPI 应用入口。"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import get_settings
from app.runtime import (
    auth_routes,
    chat_routes,
    conversation_routes,
    document_routes,
    folder_routes,
    model_config_routes,
)

settings = get_settings()

# 创建应用实例；Swagger 文档默认挂在 /docs
app = FastAPI(title=settings.APP_NAME)

# CORS：允许前端开发服务器跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(auth_routes.router)
app.include_router(model_config_routes.router)
app.include_router(folder_routes.router)
app.include_router(document_routes.router)
app.include_router(conversation_routes.router)
app.include_router(chat_routes.router)


@app.get("/health", tags=["健康检查"], summary="探活接口")
async def health() -> dict[str, str]:
    """返回服务存活状态，供部署探针使用。"""
    return {"status": "ok"}