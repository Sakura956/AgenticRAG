"""安全相关单元测试：密码哈希、JWT、api_key 加密。"""
from app.repo.crypto import decrypt_secret, encrypt_secret
from app.service.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_crypto_roundtrip() -> None:
    cipher = encrypt_secret("sk-test-123")
    assert cipher != "sk-test-123"
    assert decrypt_secret(cipher) == "sk-test-123"


def test_password_hash_and_verify() -> None:
    hashed = hash_password("Passw0rd!")
    assert hashed != "Passw0rd!"
    assert verify_password("Passw0rd!", hashed)
    assert not verify_password("wrong-password", hashed)


def test_jwt_roundtrip() -> None:
    assert decode_access_token(create_access_token(42)) == 42


def test_jwt_invalid_token_returns_none() -> None:
    assert decode_access_token("not-a-token") is None
