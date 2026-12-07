"""Didox parollarini bazada shifrlash — Fernet, kalit DIDOX_ENC_KEY (.env). Lokal/testlarda bo'sh bo'lsa JWT_SECRET'dan."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class NoKey(ValueError):
    pass


def _fernet() -> Fernet:
    s = get_settings()
    if s.didox_enc_key:
        try:
            return Fernet(s.didox_enc_key.encode())
        except (ValueError, TypeError):
            raise NoKey("DIDOX_ENC_KEY Fernet kaliti emas") from None
    if s.app_env == "production":
        raise NoKey("DIDOX_ENC_KEY bo'sh — Didox ulanishi o'chiq")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("didox:" + s.jwt_secret).encode()).digest()))


def available() -> bool:
    try:
        _fernet()
        return True
    except NoKey:
        return False


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, NoKey):
        return None
