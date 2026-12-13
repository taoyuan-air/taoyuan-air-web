import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, Cookie, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from ..core.deps import get_current_user

from ..database import get_db
from ..models.user import User, RefreshToken
from ..schemas.user import UserRegister, UserLogin, UserPublic, TokenResponse
from ..core.security import (
    hash_password, verify_password,
    create_access_token, create_refresh_token, hash_token,
    decode_access_token,
)
from ..config import settings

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


@router.post("/register", response_model=UserPublic, status_code=201)
async def register(body: UserRegister, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == body.email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="此電子郵件已被使用")

    user = User(
        username=body.username,
        email=body.email,
        hashed_password=hash_password(body.password),
        birth_date=body.birth_date,
        gender=body.gender,
        default_district=body.default_district,
        sensitivity=body.sensitivity,
        has_respiratory=body.has_respiratory,
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(body: UserLogin, response: Response, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=401, detail="電子郵件或密碼錯誤")

    now = datetime.now(timezone.utc)

    # 檢查是否還在鎖定期
    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds() / 60) + 1
        raise HTTPException(
            status_code=429,
            detail=f"登入失敗次數過多，帳號已鎖定，請 {remaining} 分鐘後再試",
        )

    if not verify_password(body.password, user.hashed_password):
        user.failed_login_count = (user.failed_login_count or 0) + 1
        if user.failed_login_count >= settings.LOGIN_MAX_ATTEMPTS:
            user.locked_until = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
            user.failed_login_count = 0
            await db.commit()
            raise HTTPException(
                status_code=429,
                detail=f"登入失敗次數過多，帳號已鎖定 {settings.LOGIN_LOCKOUT_MINUTES} 分鐘",
            )
        await db.commit()
        raise HTTPException(status_code=401, detail="電子郵件或密碼錯誤")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="帳號已停用")

    # 登入成功，重置失敗計數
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

    db.add(RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        expires_at=expires,
    ))

    response.set_cookie("access_token", access_token, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **COOKIE_OPTS)
    response.set_cookie("refresh_token", raw_refresh, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, **COOKIE_OPTS)

    return {"access_token": access_token}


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
