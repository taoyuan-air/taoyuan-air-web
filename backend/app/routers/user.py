from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, Cookie
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from ..database import get_db
from ..models.user import User, RefreshToken
from ..schemas.user import (
    UserPublic, UserUpdateSecurity, UserUpdateHealth, UserUpdateNotifications, UserUpdateProfile
)
from ..core.deps import require_admin
from ..core.security import verify_password, hash_password
from ..config import settings

# 帳號設定只給管理員（一般民眾沒有帳號）
router = APIRouter(prefix="/users", tags=["users"])


@router.patch("/me/security", response_model=UserPublic)
async def update_security(
    body: UserUpdateSecurity,
    response: Response,
    access_token: str = Cookie(default=None),
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if body.two_factor_enabled is not None:
        raise HTTPException(status_code=400, detail="兩步驟驗證請改用 /api/auth/2fa/setup、/enable、/disable")

    if body.new_password:
        if not body.current_password:
            raise HTTPException(status_code=400, detail="請提供目前密碼")
        if not verify_password(body.current_password, current_user.hashed_password):
            raise HTTPException(status_code=400, detail="目前密碼不正確")
        current_user.hashed_password = hash_password(body.new_password)
        current_user.password_changed_at = datetime.now(timezone.utc)

        # 撤銷所有 refresh token（踢掉其他裝置）
        await db.execute(
            delete(RefreshToken).where(RefreshToken.user_id == current_user.id)
        )

        # 把當前 access token 加入黑名單
        if access_token:
            from ..routers.auth import _revoke_access_token
            _revoke_access_token(access_token)

        # 清除 cookie，讓前端重新登入
        response.delete_cookie("access_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)
        response.delete_cookie("refresh_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)

    await db.flush()
    await db.refresh(current_user)
    return current_user


@router.patch("/me/health", response_model=UserPublic)
async def update_health(
    body: UserUpdateHealth,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(current_user, field, value)
    await db.flush()
    await db.refresh(current_user)
    return current_user


@router.patch("/me/notifications", response_model=UserPublic)
async def update_notifications(
    body: UserUpdateNotifications,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(current_user, field, value)
    await db.flush()
    await db.refresh(current_user)
    return current_user


@router.patch('/me/profile', response_model=UserPublic)
async def update_profile(
    body: UserUpdateProfile,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    data = body.model_dump(exclude_none=True)
    if 'email' in data and data['email'] != current_user.email:
        result = await db.execute(select(User).where(User.email == data['email']))
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail='此電子郵件已被使用')

    if 'email' in data and data['email'] != current_user.email:
        # 換 email 後要重新驗證
        current_user.email_verified_at = None

    for field, value in data.items():
        setattr(current_user, field, value)

    await db.flush()
    await db.refresh(current_user)
    return current_user


@router.delete("/me", status_code=204)
async def delete_account(
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    await db.delete(current_user)
    await db.flush()
    response = Response(status_code=204)
    # 清除認證 cookie
    response.delete_cookie("access_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)
    response.delete_cookie("refresh_token", path=settings.COOKIE_PATH, samesite=settings.COOKIE_SAMESITE, secure=settings.COOKIE_SECURE)
    return response
