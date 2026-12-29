-- 管理員登入強化：兩步驟驗證（TOTP）、忘記密碼
-- 需先執行 database/auth_schema.sql、database/rbac_schema.sql
-- 可重複執行：欄位、表、索引都用 IF NOT EXISTS
--
-- 執行（VM，先於後端更新之前）：
--   docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -v ON_ERROR_STOP=1 < database/admin_auth_schema.sql
--
-- 管理員帳號改用 backend/manage_admin.py 建立與管理（公開註冊已關閉）

BEGIN;

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. 兩步驟驗證：密鑰加密後存放（金鑰見 backend/.env 的 TOTP_ENCRYPTION_KEY / SECRET_KEY）
-- ─────────────────────────────────────────────────────────────────────────────
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS totp_secret_enc   TEXT,     -- 已啟用的密鑰
    ADD COLUMN IF NOT EXISTS totp_pending_enc  TEXT,     -- 掃 QR code 後、輸入驗證碼確認前的暫存密鑰
    ADD COLUMN IF NOT EXISTS totp_last_counter BIGINT;   -- 最後用過的時間窗，防止同一組驗證碼重複使用

-- 舊的 two_factor_enabled 只是使用者自己勾的開關，沒有真正的密鑰；全部重設，避免登入時卡住
UPDATE users SET two_factor_enabled = FALSE
WHERE two_factor_enabled = TRUE AND totp_secret_enc IS NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. 忘記密碼的一次性 token（只存 sha256，原始值只出現在信件）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  VARCHAR(64)  NOT NULL UNIQUE,          -- sha256(raw token)
    expires_at  TIMESTAMPTZ  NOT NULL,
    used_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_prt_user ON password_reset_tokens(user_id, created_at DESC);

COMMENT ON COLUMN users.totp_secret_enc IS '兩步驟驗證密鑰（Fernet 加密）';
COMMENT ON TABLE password_reset_tokens IS '忘記密碼一次性 token，只存 sha256';

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. 移除一般民眾用的欄位（已不再使用；後端 ORM 也已移除對應欄位）
--    這些欄位在 auth_schema.sql 建表時存在，但登入模式改為「僅管理員」後不再需要。
-- ─────────────────────────────────────────────────────────────────────────────
ALTER TABLE users
    DROP COLUMN IF EXISTS birth_date,
    DROP COLUMN IF EXISTS gender,
    DROP COLUMN IF EXISTS default_district,
    DROP COLUMN IF EXISTS sensitivity,
    DROP COLUMN IF EXISTS has_respiratory,
    DROP COLUMN IF EXISTS has_elderly,
    DROP COLUMN IF EXISTS has_child,
    DROP COLUMN IF EXISTS notif_pm25,
    DROP COLUMN IF EXISTS notif_aqi,
    DROP COLUMN IF EXISTS notif_health,
    DROP COLUMN IF EXISTS notif_system;

COMMIT;
