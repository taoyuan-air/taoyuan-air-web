"""
兩步驟驗證（TOTP，相容 Google Authenticator / Microsoft Authenticator 等 App）

- 密鑰用 Fernet 加密後才存進資料庫（users.totp_secret_enc / totp_pending_enc）
- 驗證碼允許前後各 1 個時間窗（±30 秒）的時鐘誤差
- 記錄最後一次用過的時間窗（totp_last_counter），同一組驗證碼不能重複使用
"""
import base64
import hashlib
import io
import time
from typing import Optional

import pyotp
import qrcode
import qrcode.image.svg
from cryptography.fernet import Fernet, InvalidToken

from ..config import settings

TOTP_INTERVAL = 30
VALID_WINDOW = 1


def _fernet() -> Fernet:
    material = settings.TOTP_ENCRYPTION_KEY or f"totp:{settings.SECRET_KEY}"
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode()).digest())
    return Fernet(key)


def new_secret() -> str:
    return pyotp.random_base32()


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt_secret(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def provisioning_uri(secret: str, account_name: str) -> str:
    return pyotp.TOTP(secret, interval=TOTP_INTERVAL).provisioning_uri(
        name=account_name, issuer_name=settings.TOTP_ISSUER
    )


def qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()


def verify_code(secret: str, code: str, last_counter: Optional[int]) -> Optional[int]:
    """驗證成功回傳這次用掉的時間窗編號；失敗或重複使用回 None。"""
    code = (code or "").strip().replace(" ", "")
    if not (len(code) == 6 and code.isdigit()):
        return None
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    now_counter = int(time.time()) // TOTP_INTERVAL
    for offset in range(-VALID_WINDOW, VALID_WINDOW + 1):
        counter = now_counter + offset
        if last_counter is not None and counter <= last_counter:
            continue
        if pyotp.utils.strings_equal(totp.at(counter * TOTP_INTERVAL), code):
            return counter
    return None
