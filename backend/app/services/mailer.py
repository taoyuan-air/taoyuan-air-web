"""
寄信（忘記密碼、email 驗證）

用標準函式庫 smtplib，在背景執行緒寄出，不擋 API 回應。
SMTP_HOST、SMTP_FROM 沒設定時 mail_enabled() 回 False，相關 API 回 503。
寄信失敗只寫 log，不把錯誤細節回給使用者。
"""
import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from ..config import settings

logger = logging.getLogger(__name__)


def mail_enabled() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_FROM)


def public_url(path: str) -> str:
    base = (settings.APP_PUBLIC_URL or settings.FRONTEND_URL).rstrip("/")
    return f"{base}{path}"


def _send_sync(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    context = ssl.create_default_context()
    if settings.SMTP_SSL:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=context, timeout=20)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20)
    try:
        if settings.SMTP_STARTTLS and not settings.SMTP_SSL:
            server.starttls(context=context)
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.send_message(msg)
    finally:
        server.quit()


async def send_mail(to: str, subject: str, body: str) -> None:
    if not mail_enabled():
        logger.warning("SMTP 未設定，略過寄信：%s", subject)
        return
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
    except Exception:  # noqa: BLE001 — 寄信失敗不影響 API
        logger.exception("寄信失敗：%s", subject)
