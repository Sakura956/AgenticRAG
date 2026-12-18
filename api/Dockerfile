# 后端镜像：FastAPI（api 服务）与 ARQ worker 共用同一镜像，仅在 compose 中覆盖启动命令
# 构建上下文为 api/ 目录（见 .dockerignore，排除 .venv、.env、chroma、storage 等本地文件）
FROM python:3.12-slim

# 关闭字节码写入、日志实时输出、不缓存 pip 轮子，减小镜像体积
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 先复制依赖清单再安装，代码改动时可复用这一层缓存
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制业务代码（main.py、app/、alembic/、alembic.ini 等）
COPY . .

EXPOSE 8000

# 默认启动 API；worker 在 docker-compose.prod.yml 中覆盖为 arq 命令
# 注意：Chroma 使用本地目录，只允许单 worker 进程
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
