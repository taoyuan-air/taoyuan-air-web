"""
登入相關（只有管理員有帳號，一般民眾不用登入）

POST /api/auth/register            → 已關閉，回 403（管理員帳號由 backend/manage_admin.py 建立）
GET  /api/auth/features            → 前端判斷：是否開放註冊、能不能寄信、有沒有 2FA
POST /api/auth/login               → 密碼正確；有開 2FA 時回 challenge_token
POST /api/auth/login/2fa           → challenge_token + 6 位數驗證碼 → 完成登入
POST /api/auth/refresh / logout, GET /api/auth/me

POST /api/auth/2fa/setup           → （管理員）輸入密碼，產生密鑰與 QR code
POST /api/auth/2fa/enable          → （管理員）輸入 App 上的驗證碼，正式啟用
POST /api/auth/2fa/disable         → （管理員）密碼 + 驗證碼，關閉 2FA

POST /api/auth/password/forgot     → 寄重設密碼連結（SMTP 未設定回 503）
POST /api/auth/password/reset      → token + 新密碼
POST /api/auth/email/verify-request→ （管理員）寄 email 驗證信
POST /api/auth/email/verify        → token → 標記 email 已驗證
"""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, Cookie, status
from jose import JWTError, jwt
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update
from ..core.deps import get_current_user, require_admin, ADMIN_ROLE
from ..core.limiter import limiter
from ..core import totp

from ..database import get_db
from ..models.user import User, RefreshToken, PasswordResetToken, EmailVerificationToken
from ..schemas.user import (
    UserLogin, UserPublic, TokenResponse, TwoFactorLogin, TwoFactorSetupRequest,
    TwoFactorSetupResponse, TwoFactorCode, TwoFactorDisable, ForgotPassword,
    ResetPassword, EmailVerify, AuthFeatures,
)
from ..core.security import (
    hash_password, verify_password,
    create_access_token, create_refresh_token, hash_token,
)
from ..config import settings
from ..services.mailer import mail_enabled, public_url, send_mail

router = APIRouter(prefix="/auth", tags=["auth"])

# 由 env 控制：本機開發預設 secure=False，Production 透過 COOKIE_SECURE=true 啟用
COOKIE_OPTS = dict(
    httponly=True,
    samesite=settings.COOKIE_SAMESITE,
    secure=settings.COOKIE_SECURE,
    path=settings.COOKIE_PATH,
)

# Access token 黑名單（已登出但尚未到期的 token jti/sub+exp hash）
# 重啟後清空，殘留風險等於 ACCESS_TOKEN_EXPIRE_MINUTES 分鐘內的舊 token
_revoked_access_tokens: set[str] = set()


def _revoke_access_token(token: str) -> None:
    """把 access token 加入黑名單，直到它自然到期。"""
    _revoked_access_tokens.add(token)


def is_access_token_revoked(token: str) -> bool:
    return token in _revoked_access_tokens


GENERIC_LOGIN_ERROR = "電子郵件或密碼錯誤"
CHALLENGE_TYPE = "2fa_challenge"


def _two_factor_on(user: User) -> bool:
    # 只有真的設定過密鑰才算啟用（舊資料的 two_factor_enabled 可能是使用者自己勾的）
    return bool(user.two_factor_enabled and user.totp_secret_enc)


def _pwd_stamp(user: User) -> int:
    return int(user.password_changed_at.timestamp()) if user.password_changed_at else 0


async def _register_failure(user: User, db: AsyncSession, now: datetime) -> HTTPException:
    """密碼或驗證碼錯誤：累計失敗次數，達上限就鎖定。回傳要丟出的例外。"""
    user.failed_login_count = (user.failed_login_count or 0) + 1
    if user.failed_login_count >= settings.LOGIN_MAX_ATTEMPTS:
        user.locked_until = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
        user.failed_login_count = 0
        await db.commit()
        return HTTPException(
            status_code=429,
            detail=f"登入失敗次數過多，帳號已鎖定 {settings.LOGIN_LOCKOUT_MINUTES} 分鐘",
        )
    await db.commit()
    return HTTPException(status_code=401, detail=GENERIC_LOGIN_ERROR)


def _check_locked(user: User, now: datetime) -> None:
    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds() / 60) + 1
        raise HTTPException(
            status_code=429,
            detail=f"登入失敗次數過多，帳號已鎖定，請 {remaining} 分鐘後再試",
        )


async def _issue_session(user: User, response: Response, db: AsyncSession, now: datetime) -> dict:
    user.failed_login_count = 0
    user.locked_until = None

    access_token = create_access_token(str(user.id))
    raw_refresh, refresh_hash, expires = create_refresh_token()

    # 清除該用戶已過期的 refresh token，避免表無限累積
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.user_id == user.id,
            RefreshToken.expires_at < now,
        )
    )
    db.add(RefreshToken(user_id=user.id, token_hash=refresh_hash, expires_at=expires))

    response.set_cookie("access_token", access_token, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **COOKIE_OPTS)
    response.set_cookie("refresh_token", raw_refresh, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, **COOKIE_OPTS)
    return {"access_token": access_token}


def _create_challenge(user: User) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.TWO_FACTOR_CHALLENGE_MINUTES)
    return jwt.encode(
        {"sub": str(user.id), "type": CHALLENGE_TYPE, "exp": expire, "pwd": _pwd_stamp(user)},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )


def _decode_challenge(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None
    return payload if payload.get("type") == CHALLENGE_TYPE else None


def _new_one_time_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def _require_mail() -> None:
    if not mail_enabled():
        raise HTTPException(status_code=503, detail="寄信功能尚未設定，請聯絡系統管理者")


@router.post("/register", status_code=403)
async def register():
    """一般民眾不需要帳號；管理員帳號由現有管理員在 VM 上用 backend/manage_admin.py 建立。"""
    raise HTTPException(status_code=403, detail="已關閉公開註冊，管理員帳號請洽系統管理者")


@router.get("/features", response_model=AuthFeatures)
async def features():
    return {"registration_open": False, "mail_enabled": mail_enabled(), "two_factor_available": True}


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: UserLogin, response: Response, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_ERROR)

    now = datetime.now(timezone.utc)
    _check_locked(user, now)

    if not verify_password(body.password, user.hashed_password):
        raise await _register_failure(user, db, now)

    if not user.is_active:
        raise HTTPException(status_code=403, detail="帳號已停用")
    if user.role != ADMIN_ROLE:
        raise HTTPException(status_code=403, detail="此帳號沒有管理權限；一般使用不需要登入")

    if _two_factor_on(user):
        return {"two_factor_required": True, "challenge_token": _create_challenge(user)}

    return await _issue_session(user, response, db, now)


@router.post("/login/2fa", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login_two_factor(request: Request, body: TwoFactorLogin, response: Response, db: AsyncSession = Depends(get_db)):
    expired = HTTPException(status_code=401, detail="驗證逾時，請重新登入")
    payload = _decode_challenge(body.challenge_token)
    if not payload:
        raise expired

    result = await db.execute(select(User).where(User.id == payload.get("sub")))
    user = result.scalar_one_or_none()
    if (
        not user or not user.is_active or user.role != ADMIN_ROLE
        or not _two_factor_on(user) or payload.get("pwd") != _pwd_stamp(user)
    ):
        raise expired

    now = datetime.now(timezone.utc)
    _check_locked(user, now)

    secret = totp.decrypt_secret(user.totp_secret_enc)
    counter = totp.verify_code(secret, body.code, user.totp_last_counter) if secret else None
    if counter is None:
        exc = await _register_failure(user, db, now)
        if exc.status_code == 401:
            exc = HTTPException(status_code=401, detail="驗證碼錯誤")
        raise exc

    user.totp_last_counter = counter
    return await _issue_session(user, response, db, now)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(response: Response, refresh_token: str = Cookie(default=None), db: AsyncSession = Depends(get_db)):
    if not refresh_token:
        raise HTTPException(status_code=401, detail="無 Refresh Token")

    token_hash = hash_token(refresh_token)
    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked == False,
            RefreshToken.expires_at > datetime.now(timezone.utc),
        )
    )
    db_token = result.scalar_one_or_none()
    if not db_token:
        raise HTTPException(status_code=401, detail="Refresh Token 無效或已過期")

    # 帳號被停用或拿掉管理員權限後，不能再換新 token
    owner = await db.get(User, db_token.user_id)
    if not owner or not owner.is_active or owner.role != ADMIN_ROLE:
        await db.execute(delete(RefreshToken).where(RefreshToken.user_id == db_token.user_id))
        await db.commit()
        raise HTTPException(status_code=401, detail="帳號已停用或沒有管理權限")

    db_token.revoked = True
    raw_refresh, refresh_hash, expires = create_refresh_token()
    db.add(RefreshToken(user_id=db_token.user_id, token_hash=refresh_hash, expires_at=expires))

    access_token = create_access_token(str(db_token.user_id))
    response.set_cookie("access_token", access_token, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **COOKIE_OPTS)
    response.set_cookie("refresh_token", raw_refresh, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, **COOKIE_OPTS)

    return {"access_token": access_token}


@router.post("/logout")
async def logout(
    response: Response,
    access_token: str = Cookie(default=None),
    refresh_token: str = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    # 把當前 access token 加入黑名單，讓它在剩餘效期內也無法使用
    if access_token:
        _revoke_access_token(access_token)

    if refresh_token:
        token_hash = hash_token(refresh_token)
        await db.execute(delete(RefreshToken).where(RefreshToken.token_hash == token_hash))

    response.delete_cookie("access_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)
    response.delete_cookie("refresh_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)
    return {"message": "已登出"}


@router.get("/me", response_model=UserPublic)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


# ─── 兩步驟驗證（TOTP） ────────────────────────────────────────────────────────

@router.post("/2fa/setup", response_model=TwoFactorSetupResponse)
@limiter.limit("10/minute")
async def two_factor_setup(
    request: Request,
    body: TwoFactorSetupRequest,
    current_user: User = Depends(require_admin),
):
    if _two_factor_on(current_user):
        raise HTTPException(status_code=400, detail="已啟用兩步驟驗證，要重設請先關閉")
    if not verify_password(body.password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="密碼不正確")

    secret = totp.new_secret()
    current_user.totp_pending_enc = totp.encrypt_secret(secret)
    uri = totp.provisioning_uri(secret, current_user.email)
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": totp.qr_svg(uri)}


@router.post("/2fa/enable", response_model=UserPublic)
@limiter.limit("10/minute")
async def two_factor_enable(
    request: Request,
    body: TwoFactorCode,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    secret = totp.decrypt_secret(current_user.totp_pending_enc)
    if not secret:
        raise HTTPException(status_code=400, detail="請先產生 QR code")
    counter = totp.verify_code(secret, body.code, None)
    if counter is None:
        raise HTTPException(status_code=400, detail="驗證碼錯誤，請確認手機時間正確後再試")

    current_user.totp_secret_enc = current_user.totp_pending_enc
    current_user.totp_pending_enc = None
    current_user.totp_last_counter = counter
    current_user.two_factor_enabled = True
    await db.flush()
    await db.refresh(current_user)
    return current_user


@router.post("/2fa/disable", response_model=UserPublic)
@limiter.limit("10/minute")
async def two_factor_disable(
    request: Request,
    body: TwoFactorDisable,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if not _two_factor_on(current_user):
        raise HTTPException(status_code=400, detail="尚未啟用兩步驟驗證")
    if not verify_password(body.password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="密碼不正確")
    secret = totp.decrypt_secret(current_user.totp_secret_enc)
    counter = totp.verify_code(secret, body.code, current_user.totp_last_counter) if secret else None
    if counter is None:
        raise HTTPException(status_code=400, detail="驗證碼錯誤")

    current_user.two_factor_enabled = False
    current_user.totp_secret_enc = None
    current_user.totp_pending_enc = None
    current_user.totp_last_counter = None
    await db.flush()
    await db.refresh(current_user)
    return current_user


# ─── 忘記密碼 ─────────────────────────────────────────────────────────────────

FORGOT_MESSAGE = "如果這個 email 是管理員帳號，重設密碼的連結已寄出，請在 {m} 分鐘內完成"


@router.post("/password/forgot")
@limiter.limit("5/minute")
async def forgot_password(
    request: Request,
    body: ForgotPassword,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    _require_mail()
    message = {"message": FORGOT_MESSAGE.format(m=settings.PASSWORD_RESET_EXPIRE_MINUTES)}

    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    # 不論帳號存不存在都回一樣的訊息，避免被拿來猜 email
    if not user or not user.is_active or user.role != ADMIN_ROLE:
        return message

    now = datetime.now(timezone.utc)
    # 舊的未使用連結作廢，只留最新一封有效
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw, token_hash = _new_one_time_token()
    db.add(PasswordResetToken(
        user_id=user.id,
        token_hash=token_hash,
        expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_EXPIRE_MINUTES),
    ))

    link = public_url(f"/reset-password?token={raw}")
    background.add_task(
        send_mail,
        user.email,
        "【桃園空品】重設密碼",
        f"{user.username} 您好：\n\n請在 {settings.PASSWORD_RESET_EXPIRE_MINUTES} 分鐘內點以下連結重設密碼：\n{link}\n\n"
        "如果不是您本人申請，請忽略這封信，您的密碼不會改變。",
    )
    return message


@router.post("/password/reset")
@limiter.limit("10/minute")
async def reset_password(request: Request, body: ResetPassword, db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_token(body.token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
    )
    token = result.scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=400, detail="連結無效或已過期，請重新申請")

    user = await db.get(User, token.user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=400, detail="連結無效或已過期，請重新申請")

    user.hashed_password = hash_password(body.new_password)
    user.password_changed_at = now
    user.failed_login_count = 0
    user.locked_until = None
    token.used_at = now
    # 重設密碼後所有裝置都要重新登入
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    return {"message": "密碼已重設，請重新登入"}


# ─── email 驗證 ───────────────────────────────────────────────────────────────

@router.post("/email/verify-request")
@limiter.limit("5/minute")
async def email_verify_request(
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    _require_mail()
    if current_user.email_verified_at:
        raise HTTPException(status_code=400, detail="email 已驗證")

    now = datetime.now(timezone.utc)
    await db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == current_user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw, token_hash = _new_one_time_token()
    db.add(EmailVerificationToken(
        user_id=current_user.id,
        token_hash=token_hash,
        expires_at=now + timedelta(hours=settings.EMAIL_VERIFY_EXPIRE_HOURS),
    ))
    link = public_url(f"/verify-email?token={raw}")
    background.add_task(
        send_mail,
        current_user.email,
        "【桃園空品】驗證您的 email",
        f"{current_user.username} 您好：\n\n請在 {settings.EMAIL_VERIFY_EXPIRE_HOURS} 小時內點以下連結完成 email 驗證：\n{link}\n",
    )
    return {"message": "驗證信已寄出"}


@router.post("/email/verify")
@limiter.limit("10/minute")
async def email_verify(request: Request, body: EmailVerify, db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == hash_token(body.token),
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
    )
    token = result.scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=400, detail="連結無效或已過期，請重新申請")
    user = await db.get(User, token.user_id)
    if not user:
        raise HTTPException(status_code=400, detail="連結無效或已過期，請重新申請")
    user.email_verified_at = now
    token.used_at = now
    return {"message": "email 已驗證"}
