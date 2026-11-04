"""认证路由：注册 / 登录。"""
#FastAPI 子路由工具，用来拆分接口
from fastapi import APIRouter

#来自runtime/deps.py，是带Depends(get_db)注解的类型；路由函数写db: DBSession，FastAPI 依赖注入自动给这个接口分配一个数据库异步会话
from app.runtime.deps import DBSession
#业务服务类，真正实现注册、登录逻辑；路由把 db 会话传给 Service
from app.service.auth_service import AuthService
#types 下面 4 个 Pydantic 模型
from app.types.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse

#prefix="/auth"：本文件所有接口自动加上前缀
#tags=["认证"]：在 Swagger 文档把这一组接口归类到「认证」分组
router = APIRouter(prefix="/auth", tags=["认证"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    summary="用户注册",
)
async def register(req: RegisterRequest, db: DBSession) -> UserResponse:
    """注册新用户。"""
    return await AuthService(db).register(req)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="用户登录",
)
async def login(req: LoginRequest, db: DBSession) -> TokenResponse:
    """登录并返回 JWT。"""
    return await AuthService(db).login(req)