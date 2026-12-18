"""初始化 / 管理系统超级管理员账号（幂等）。

用法（在 api/ 目录下）：
    # 把已有用户提升为系统管理员
    python scripts/create_admin.py --email admin@example.com

    # 用户不存在时直接创建管理员（密码不传则交互输入）
    python scripts/create_admin.py --email admin@example.com --create

    # 重置已有用户密码（配合 --password 使用）
    python scripts/create_admin.py --email admin@example.com --reset-password --password 新密码

    # 降级为普通用户
    python scripts/create_admin.py --email admin@example.com --revoke
"""
import argparse
import asyncio
import getpass
import sys
from pathlib import Path

# 允许直接以脚本方式运行：把 api/ 加入模块搜索路径
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.repo.db.database import SessionLocal, engine  # noqa: E402
from app.repo.repositories.user_repo import UserRepo  # noqa: E402
from app.service.security import hash_password  # noqa: E402
from app.types.auth import UserRole  # noqa: E402


async def run(
    email: str,
    password: str | None,
    create: bool,
    revoke: bool,
    reset_password: bool = False,
) -> int:
    """执行管理员提升 / 创建 / 重置密码 / 降级，返回进程退出码。"""
    async with SessionLocal() as session:
        repo = UserRepo(session)
        user = await repo.get_by_email(email)

        # 重置密码模式：仅更新已有用户的密码哈希
        if reset_password:
            if user is None:
                print(f"用户不存在：{email}")
                return 1
            pwd = password if password is not None else getpass.getpass("请输入新密码：")
            if len(pwd) < 6 or len(pwd) > 72:
                print("密码长度需在 6~72 位之间")
                return 1
            user.password_hash = hash_password(pwd)
            await session.commit()
            print(f"已重置 {email} 的密码")
            return 0

        # 降级模式
        if revoke:
            if user is None:
                print(f"用户不存在：{email}")
                return 1
            if user.role != UserRole.SUPER_ADMIN.value:
                print(f"{email} 不是系统管理员，无需降级")
                return 0
            user.role = UserRole.USER.value
            await session.commit()
            print(f"已将 {email} 降级为普通用户")
            return 0

        # 用户不存在：仅在 --create 时创建
        if user is None:
            if not create:
                print(f"用户不存在：{email}；如需创建管理员请追加 --create")
                return 1
            pwd = password if password is not None else getpass.getpass("请输入管理员密码：")
            if len(pwd) < 6 or len(pwd) > 72:
                print("密码长度需在 6~72 位之间")
                return 1
            nickname = email.split("@", 1)[0][:50]
            user = await repo.create(email, hash_password(pwd), nickname)
            user.role = UserRole.SUPER_ADMIN.value
            await session.commit()
            print(f"已创建系统管理员：{email}（id={user.id}）")
            return 0

        # 已存在：提升为管理员（幂等）
        if user.role == UserRole.SUPER_ADMIN.value:
            print(f"{email} 已经是系统管理员")
            return 0
        user.role = UserRole.SUPER_ADMIN.value
        await session.commit()
        print(f"已将 {email} 提升为系统管理员")
        return 0


def main() -> None:
    """解析命令行参数并执行。"""
    parser = argparse.ArgumentParser(description="初始化 / 管理系统超级管理员账号")
    parser.add_argument("--email", required=True, help="管理员邮箱")
    parser.add_argument(
        "--password", default=None, help="仅 --create 新建时使用；不传则交互输入"
    )
    parser.add_argument("--create", action="store_true", help="用户不存在时创建管理员账号")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="重置已有用户的密码（配合 --password 使用）",
    )
    parser.add_argument("--revoke", action="store_true", help="把该用户降级为普通用户")
    args = parser.parse_args()
    code = asyncio.run(
        run(
            args.email.strip(),
            args.password,
            args.create,
            args.revoke,
            args.reset_password,
        )
    )
    # 释放连接池，避免脚本退出时事件循环已关闭导致 aiomysql 连接析构告警
    asyncio.run(engine.dispose())
    sys.exit(code)


if __name__ == "__main__":
    main()
