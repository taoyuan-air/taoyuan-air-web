-- 角色權限、email 驗證、稽核紀錄（03_PERMISSIONS_AND_BACKEND.md §3.1）
-- 需先執行 database/auth_schema.sql（users）
-- 可重複執行：欄位、表、索引用 IF NOT EXISTS，約束先檢查 pg_constraint 再加
--
-- 執行（VM）：
--   docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -v ON_ERROR_STOP=1 < database/rbac_schema.sql
--
-- 第一位管理員（部署後在 VM 上手動執行一次，email 不要寫進 repo）：
--   UPDATE users SET role = 'admin' WHERE email = '<管理員 email>';

BEGIN;

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. users 新欄位
-- ─────────────────────────────────────────────────────────────────────────────
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS role                      VARCHAR(20) NOT NULL DEFAULT 'user',
    ADD COLUMN IF NOT EXISTS email_verified_at         TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS expert_title              VARCHAR(50),
    ADD COLUMN IF NOT EXISTS last_article_submitted_at TIMESTAMPTZ;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'users_role_check' AND conrelid = 'users'::regclass
    ) THEN
        ALTER TABLE users
            ADD CONSTRAINT users_role_check CHECK (role IN ('user', 'moderator', 'admin'));
    END IF;
END
$$;

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. email 驗證 token（只存 sha256，原始值只出現在信件）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS email_verification_tokens (
    id          UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  VARCHAR(64)  NOT NULL UNIQUE,          -- sha256(raw token)
    expires_at  TIMESTAMPTZ  NOT NULL,
    used_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_evt_user ON email_verification_tokens(user_id, created_at DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. 稽核紀錄（角色、徽章、停用、審核、下架、檢舉處理）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS audit_logs (
    id           UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id     UUID         REFERENCES users(id) ON DELETE SET NULL,
    action       VARCHAR(50)  NOT NULL,                -- 例：role.change、article.approve
    target_type  VARCHAR(30)  NOT NULL,
    target_id    TEXT         NOT NULL,
    detail       JSONB        NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_target  ON audit_logs(target_type, target_id);

COMMENT ON COLUMN users.role              IS 'user / moderator / admin；不放進 JWT，每次請求查資料庫';
COMMENT ON COLUMN users.email_verified_at IS '非空 = 已驗證 email；改 email 時清為 NULL';
COMMENT ON COLUMN users.expert_title      IS '專家徽章文字（≤ 50 字），由 admin 設定，只是顯示用，不增加權限';
COMMENT ON TABLE  audit_logs              IS '管理動作稽核紀錄';

COMMIT;
