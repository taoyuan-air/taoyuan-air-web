import uuid

from fastapi import HTTPException, status, Depends, Cookie
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ..database import get_db
from ..models.user import User
from ..core.security import decode_access_token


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
