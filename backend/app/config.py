from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    FRONTEND_URL: str = "http://localhost:3000"

    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "lax"
    COOKIE_PATH: str = "/"

    LOGIN_MAX_ATTEMPTS: int = 10
    LOGIN_LOCKOUT_MINUTES: int = 10

    # 管理員帳號：只有 role='admin' 能登入；一般民眾不需要帳號
    # 信件裡的連結開頭（含 basePath），例如 https://example.edu.tw/tyair；未設定時用 FRONTEND_URL
    APP_PUBLIC_URL: Optional[str] = None

    # 兩步驟驗證（TOTP）
    TOTP_ISSUER: str = "Taoyuan Air"
    # 加密 TOTP 密鑰用；未設定時由 SECRET_KEY 推導（換 SECRET_KEY 會讓已啟用的 2FA 全部失效）
    TOTP_ENCRYPTION_KEY: Optional[str] = None
    TWO_FACTOR_CHALLENGE_MINUTES: int = 5

    # 寄信（忘記密碼、email 驗證）。SMTP_HOST 或 SMTP_FROM 未設定時，相關功能回 503
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM: Optional[str] = None
    SMTP_STARTTLS: bool = True
    SMTP_SSL: bool = False
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30
    EMAIL_VERIFY_EXPIRE_HOURS: int = 24

    # NAQO 中大空品站：2026-12-01 起從 Supabase 搬到同一台 VM（naqo-v2-api 容器）
    NAQO_API_BASE: Optional[str] = "http://127.0.0.1:8002/api/naqo"
    NAQO_DEFAULT_DATA_TYPE: str = "min60"
    NAQO_TZ_WORKAROUND: bool = False
    # 已停用：舊 Supabase 設定。保留欄位只是讓還留著這幾行的舊 .env 不會啟動失敗，可以從 .env 刪掉
    NAQO_SUPABASE_URL: Optional[str] = None
    NAQO_SUPABASE_ANON_KEY: Optional[str] = None
    NAQO_SUPABASE_TABLE: str = "min60"

    CWA_API_KEY: Optional[str] = None
    MOE_API_KEY: Optional[str] = None

    ML_HISTORY_RUN_ID: str = 'regional-history-16-20261118-v1'
    ML_PYTHON: Optional[str] = None
    ML_DATA_ROOT: Optional[str] = None
    ML_HISTORY_SNAPSHOT_ENABLED: bool = False
    ML_HISTORY_STORAGE_ROOT: Optional[str] = None

    class Config:
        env_file = ".env"


settings = Settings()
