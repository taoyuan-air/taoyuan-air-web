from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from ..database import get_db
from ..models.user import User
from ..schemas.user import (
    UserPublic, UserUpdateSecurity, UserUpdateHealth,
    UserUpdateNotifications, UserUpdateProfile, to_public,
)
from ..core.deps import get_current_user
from ..core.security import verify_password, hash_password
from ..config import settings

router = APIRouter(prefix="/users", tags=["users"])


@router.patch("/me/security", response_model=UserPublic)
async def update_security(
    body: UserUpdateSecurity,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.two_factor_enabled is not None:
        current_user.two_factor_enabled = body.two_factor_enabled

    if body.new_password:
        if not body.current_password:
            raise HTTPException(status_code=400, detail="請提供目前密碼")
        if not verify_password(body.current_password, current_user.hashed_password):
            raise HTTPException(status_code=400, detail="目前密碼不正確")
        current_user.hashed_password = hash_password(body.new_password)
        current_user.password_changed_at = datetime.now(timezone.utc)

    await db.flush()
    await db.refresh(current_user)
    return to_public(current_user)


@router.patch("/me/health", response_model=UserPublic)
async def update_health(
    body: UserUpdateHealth,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(current_user, field, value)
    await db.flush()
    await db.refresh(current_user)
    return to_public(current_user)


@router.patch("/me/notifications", response_model=UserPublic)
async def update_notifications(
    body: UserUpdateNotifications,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(current_user, field, value)
    await db.flush()
    await db.refresh(current_user)
    return to_public(current_user)


@router.patch("/me/profile", response_model=UserPublic)
async def update_profile(
    body: UserUpdateProfile,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    data = body.model_dump(exclude_none=True)
    if "email" in data and data["email"] != current_user.email:
        result = await db.execute(select(User).where(User.email == data["email"]))
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="此電子郵件已被使用")
        # 改 email 時清除 email 驗證狀態
        current_user.email_verified_at = None

    for field, value in data.items():
        setattr(current_user, field, value)

    await db.flush()
    await db.refresh(current_user)
    return to_public(current_user)


@router.delete("/me", status_code=204)
async def delete_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from ..models.article import Article

    # 刪除「沒有公開版」的文章（草稿/待審/退件）
    await db.execute(
        delete(Article).where(
            Article.author_id == current_user.id,
            Article.public_revision_id.is_(None),
        )
    )

    # 已公開文章保留，ON DELETE SET NULL 自動匿名化 author_id
    await db.delete(current_user)
    await db.flush()

    response = Response(status_code=204)
    response.delete_cookie(
        "access_token",
        path=settings.COOKIE_PATH,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
    )
    response.delete_cookie(
        "refresh_token",
        path=settings.COOKIE_PATH,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
    )
    return response
