import uuid
from collections.abc import Callable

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


def api_error(status_code: int, code: str, message: str, **extra) -> HTTPException:
    """統一錯誤格式：detail = {code, message, ...extra}"""
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, **extra},
    )


def require_permission(*needed: "Permission") -> Callable:  # type: ignore[name-defined]
    """回傳一個 FastAPI Depends，驗證當前使用者擁有所有指定權限。"""
    from ..core.permissions import Permission, effective_permissions

    async def checker(current_user: User = Depends(get_current_user)) -> User:
        perms, blocked = effective_permissions(current_user)
        for p in needed:
            perm = Permission(p) if isinstance(p, str) else p
            if perm not in perms:
                code = blocked.get(perm.value, "FORBIDDEN")
                raise api_error(403, code, "您沒有執行此操作的權限")
        return current_user

    return checker