import uuid

from fastapi import HTTPException, status, Depends, Cookie
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ..database import get_db
from ..models.user import User
from ..core.security import decode_access_token


ADMIN_ROLE = "admin"


async def get_current_user(
    access_token: str = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> User:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="未登入或 Token 已過期",
    )
    if not access_token:
        raise credentials_exc

    from ..routers.auth import is_access_token_revoked
    if is_access_token_revoked(access_token):
        raise credentials_exc

    user_id_str = decode_access_token(access_token)
    if not user_id_str:
        raise credentials_exc

    try:
        user_id = uuid.UUID(user_id_str)
    except (ValueError, AttributeError):
        raise credentials_exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise credentials_exc
    return user


async def get_optional_user(
    access_token: str = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """公開端點用：有登入就回使用者，沒登入或 token 無效回 None（不擋請求）。"""
    if not access_token:
        return None
    try:
        return await get_current_user(access_token=access_token, db=db)
    except HTTPException:
        return None


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """管理員才能用的端點：IOP 資料、CSV 下載、文章管理、帳號設定。"""
    if current_user.role != ADMIN_ROLE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要管理員權限")
    return current_user


def is_admin(user: User | None) -> bool:
    return user is not None and user.role == ADMIN_ROLE
