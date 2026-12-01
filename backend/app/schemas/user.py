from datetime import datetime, date
from typing import Optional
from pydantic import BaseModel, EmailStr, field_validator
import uuid

from ..core.permissions import effective_permissions


class UserRegister(BaseModel):
    username: str
    email: EmailStr
    password: str
    password_confirm: str
    birth_date: Optional[date] = None
    gender: Optional[str] = None
    default_district: Optional[str] = None
    sensitivity: str = "一般民眾"
    has_respiratory: bool = False

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("密碼至少需要 8 個字元")
        return v

    @field_validator("password_confirm")
    @classmethod
    def passwords_match(cls, v: str, info) -> str:
        if "password" in info.data and v != info.data["password"]:
            raise ValueError("兩次密碼輸入不一致")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserPublic(BaseModel):
    id: uuid.UUID
    username: str
    email: str
    birth_date: Optional[date]
    gender: Optional[str]
    default_district: Optional[str]
    sensitivity: str
    has_respiratory: bool
    has_elderly: bool
    has_child: bool
    two_factor_enabled: bool
    notif_pm25: bool
    notif_aqi: bool
    notif_health: bool
    notif_system: bool
    created_at: datetime
    password_changed_at: datetime

    # RBAC 新欄位
    role: str
    permissions: list[str]
    blocked_permissions: dict[str, str]
    email_verified: bool
    expert_title: Optional[str]

    model_config = {"from_attributes": True}


def to_public(user) -> UserPublic:
    """
    把 ORM User 轉為 UserPublic，計算並注入 permissions/blocked_permissions/email_verified。
    所有回傳 UserPublic 的端點都應透過這個函式，不要直接 return user。
    """
    perms, blocked = effective_permissions(user)
    return UserPublic(
        id=user.id,
        username=user.username,
        email=user.email,
        birth_date=user.birth_date,
        gender=user.gender,
        default_district=user.default_district,
        sensitivity=user.sensitivity,
        has_respiratory=user.has_respiratory or False,
        has_elderly=user.has_elderly or False,
        has_child=user.has_child or False,
        two_factor_enabled=user.two_factor_enabled or False,
        notif_pm25=user.notif_pm25 if user.notif_pm25 is not None else True,
        notif_aqi=user.notif_aqi if user.notif_aqi is not None else True,
        notif_health=user.notif_health or False,
        notif_system=user.notif_system if user.notif_system is not None else True,
        created_at=user.created_at,
        password_changed_at=user.password_changed_at,
        role=user.role or "user",
        permissions=sorted(p.value for p in perms),
        blocked_permissions=blocked,
        email_verified=user.email_verified_at is not None,
        expert_title=user.expert_title,
    )


class UserUpdateSecurity(BaseModel):
    two_factor_enabled: Optional[bool] = None
    current_password: Optional[str] = None
    new_password: Optional[str] = None

    @field_validator("new_password")
    @classmethod
    def new_password_strength(cls, v: Optional[str]) -> Optional[str]:
        if v and len(v) < 8:
            raise ValueError("新密碼至少需要 8 個字元")
        return v


class UserUpdateHealth(BaseModel):
    birth_date: Optional[date] = None
    gender: Optional[str] = None
    default_district: Optional[str] = None
    sensitivity: Optional[str] = None
    has_respiratory: Optional[bool] = None
    has_elderly: Optional[bool] = None
    has_child: Optional[bool] = None


class UserUpdateProfile(BaseModel):
    username: Optional[str] = None
    email: Optional[EmailStr] = None
    birth_date: Optional[date] = None


class UserUpdateNotifications(BaseModel):
    notif_pm25: Optional[bool] = None
    notif_aqi: Optional[bool] = None
    notif_health: Optional[bool] = None
    notif_system: Optional[bool] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
