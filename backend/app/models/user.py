import uuid
from datetime import datetime
from sqlalchemy import BigInteger, Boolean, Column, DateTime, Integer, String, Text, func, Date, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from ..database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username = Column(String(50), nullable=False)
    email = Column(String(255), nullable=False, unique=True)
    hashed_password = Column(Text, nullable=False)
    birth_date = Column(Date, nullable=True)
    gender = Column(String(10))
    default_district = Column(String(20))
    sensitivity = Column(String(20), default="一般民眾")
    has_respiratory = Column(Boolean, default=False)
    has_elderly = Column(Boolean, default=False)
    has_child = Column(Boolean, default=False)
    two_factor_enabled = Column(Boolean, default=False)
    notif_pm25 = Column(Boolean, default=True)
    notif_aqi = Column(Boolean, default=True)
    notif_health = Column(Boolean, default=False)
    notif_system = Column(Boolean, default=True)
    is_active = Column(Boolean, default=True)
    # RBAC（database/rbac_schema.sql）
    role = Column(String(20), nullable=False, server_default="user")
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    expert_title = Column(String(50), nullable=True)
    last_article_submitted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now())
    password_changed_at = Column(DateTime(timezone=True), server_default=func.now())
    # 登入失敗鎖定
    failed_login_count = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    # 兩步驟驗證（database/admin_auth_schema.sql）：密鑰加密後存放
    totp_secret_enc = Column(Text, nullable=True)
    totp_pending_enc = Column(Text, nullable=True)
    totp_last_counter = Column(BigInteger, nullable=True)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(Text, nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    revoked = Column(Boolean, default=False)


class PasswordResetToken(Base):
    """忘記密碼的一次性 token（只存 sha256，原始值只出現在信件）"""
    __tablename__ = "password_reset_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class EmailVerificationToken(Base):
    """email 驗證的一次性 token（database/rbac_schema.sql）"""
    __tablename__ = "email_verification_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
