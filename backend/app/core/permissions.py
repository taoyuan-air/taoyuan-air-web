from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..models.user import User


class Role(str, Enum):
    USER = "user"
    MODERATOR = "moderator"
    ADMIN = "admin"


class Permission(str, Enum):
    ARTICLE_READ = "article:read"
    ARTICLE_EDIT_OWN = "article:edit_own"
    ARTICLE_SUBMIT = "article:submit"
    REPORT_CREATE = "report:create"
    ARTICLE_REVIEW = "article:review"
    ARTICLE_REMOVE = "article:remove"
    REPORT_HANDLE = "report:handle"
    USER_VIEW = "user:view"
    USER_MANAGE_ROLE = "user:manage_role"
    USER_MANAGE_BADGE = "user:manage_badge"
    USER_DEACTIVATE = "user:deactivate"
    AUDIT_VIEW = "audit:view"


P = Permission

_USER_PERMS = frozenset({
    P.ARTICLE_READ, P.ARTICLE_EDIT_OWN, P.ARTICLE_SUBMIT, P.REPORT_CREATE,
})
_MOD_PERMS = _USER_PERMS | frozenset({
    P.ARTICLE_REVIEW, P.ARTICLE_REMOVE, P.REPORT_HANDLE,
})
_ADMIN_PERMS = _MOD_PERMS | frozenset({
    P.USER_VIEW, P.USER_MANAGE_ROLE, P.USER_MANAGE_BADGE,
    P.USER_DEACTIVATE, P.AUDIT_VIEW,
})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.USER: _USER_PERMS,
    Role.MODERATOR: _MOD_PERMS,
    Role.ADMIN: _ADMIN_PERMS,
}


def effective_permissions(user: "User") -> tuple[set[Permission], dict[str, str]]:
    """回傳 (生效權限集合, 被擋權限→原因)。整個系統唯一的權限計算點。"""
    role = Role(user.role) if user.role else Role.USER
    perms: set[Permission] = set(ROLE_PERMISSIONS[role])
    blocked: dict[str, str] = {}
    # Email 驗證閘門（預留，目前 EMAIL_VERIFICATION_REQUIRED 預設 false）
    # from ..config import settings
    # if settings.EMAIL_VERIFICATION_REQUIRED and user.email_verified_at is None:
    #     if P.ARTICLE_SUBMIT in perms:
    #         perms.discard(P.ARTICLE_SUBMIT)
    #         blocked[P.ARTICLE_SUBMIT.value] = "EMAIL_NOT_VERIFIED"
    return perms, blocked
