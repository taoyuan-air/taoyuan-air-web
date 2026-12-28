from datetime import datetime, date
from typing import Optional
from pydantic import BaseModel, EmailStr, field_validator
import uuid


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
    role: str = "user"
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
    email_verified_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class UserUpdateSecurity(BaseModel):
    # 已停用：2FA 改用 /api/auth/2fa/*，這裡傳 true/false 會回 400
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
    """登入結果。

    - 一般情況：access_token 有值（cookie 也已設好）
    - 帳號有開 2FA：two_factor_required=True、access_token 為 None，
      前端拿 challenge_token + 6 位數驗證碼呼叫 POST /api/auth/login/2fa
    """
    access_token: Optional[str] = None
    token_type: str = "bearer"
    two_factor_required: bool = False
    challenge_token: Optional[str] = None


def _check_new_password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("密碼至少需要 8 個字元")
    return v


class TwoFactorLogin(BaseModel):
    challenge_token: str
    code: str


class TwoFactorSetupRequest(BaseModel):
    password: str


class TwoFactorSetupResponse(BaseModel):
    secret: str          # 手動輸入用（Base32）
    otpauth_uri: str     # otpauth://totp/...
    qr_svg: str          # 可直接放進 <img src="data:image/svg+xml;utf8,..."> 或 innerHTML


class TwoFactorCode(BaseModel):
    code: str


class TwoFactorDisable(BaseModel):
    password: str
    code: str


class ForgotPassword(BaseModel):
    email: EmailStr


class ResetPassword(BaseModel):
    token: str
    new_password: str
    new_password_confirm: str

    @field_validator("new_password")
    @classmethod
    def new_password_strength(cls, v: str) -> str:
        return _check_new_password(v)

    @field_validator("new_password_confirm")
    @classmethod
    def passwords_match(cls, v: str, info) -> str:
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("兩次密碼輸入不一致")
        return v


class EmailVerify(BaseModel):
    token: str


class AuthFeatures(BaseModel):
    registration_open: bool
    mail_enabled: bool          # 忘記密碼、email 驗證是否可用
    two_factor_available: bool
