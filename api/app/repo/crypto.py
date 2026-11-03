"""Fernet 对称加密工具：用于加密存储租户的 api_key。

密钥从环境变量 FERNET_KEY 读取；加密 / 解密互逆。
"""
from cryptography.fernet import Fernet

from app.config.settings import get_settings


def _get_fernet() -> Fernet:
    """根据配置中的 FERNET_KEY 构造 Fernet 实例。"""
    settings = get_settings()
    try:
        # Fernet 要求 key 是 32 字节 URL-safe base64
        return Fernet(settings.FERNET_KEY.encode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - 统一转换为可读的错误提示
        raise ValueError(
            "FERNET_KEY 非法，请用以下命令生成："
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        ) from exc


def encrypt_secret(plaintext: str) -> str:
    """加密明文，返回字符串形式的密文。"""
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """解密密文，返回明文。"""
    return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")