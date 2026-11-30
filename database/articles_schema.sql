-- 健康科普文章、修訂、檢舉（03_PERMISSIONS_AND_BACKEND.md §3.2）
-- 需先執行 database/auth_schema.sql、database/rbac_schema.sql
-- 可重複執行：表、索引用 IF NOT EXISTS，循環外鍵先檢查 pg_constraint 再加
--
-- 執行（VM）：
--   docker exec -i taoyuan-air-db psql -U taoyuan_user -d taoyuan_air -v ON_ERROR_STOP=1 < database/articles_schema.sql
--
-- 資料對應（02 前端型別 → 資料庫）：
--   Article.publicContent = articles.public_revision_id 指到的 article_revisions 列
--   Article.openRevision  = 該文章 status IN ('draft','pending','rejected') 的唯一一列
--   核准後該修訂變 approved（成為歷史，並被 public_revision_id 指到）
-- 注意：references 是 PostgreSQL 保留字，參考來源欄位命名為 refs

BEGIN;

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. 文章（一篇一列；內容都在修訂表）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS articles (
    id                  UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    author_id           UUID          REFERENCES users(id) ON DELETE SET NULL,  -- 帳號刪除 → 匿名化
    public_revision_id  UUID,                                                   -- 目前對外顯示的修訂（FK 見下方）
    published_at        TIMESTAMPTZ,                                            -- 首次公開時間
    removed_at          TIMESTAMPTZ,
    removed_by          UUID          REFERENCES users(id) ON DELETE SET NULL,
    removed_reason      VARCHAR(300),
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. 修訂（草稿 / 待審 / 退件 / 已核准）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS article_revisions (
    id             UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id     UUID          NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    title          VARCHAR(80)   NOT NULL,
    summary        VARCHAR(140)  NOT NULL DEFAULT '',
    body_md        TEXT          NOT NULL DEFAULT '',
    tags           TEXT[]        NOT NULL DEFAULT '{}',
    refs           JSONB         NOT NULL DEFAULT '[]',   -- [{title, url}]
    status         VARCHAR(10)   NOT NULL
                   CHECK (status IN ('draft', 'pending', 'rejected', 'approved')),
    reject_reason  VARCHAR(300),
    submitted_at   TIMESTAMPTZ,
    reviewed_by    UUID          REFERENCES users(id) ON DELETE SET NULL,
    reviewed_at    TIMESTAMPTZ,
    created_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- articles ↔ article_revisions 互相參照，表都建好後才加這個外鍵
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_articles_public_revision' AND conrelid = 'articles'::regclass
    ) THEN
        ALTER TABLE articles
            ADD CONSTRAINT fk_articles_public_revision
            FOREIGN KEY (public_revision_id) REFERENCES article_revisions(id) ON DELETE SET NULL;
    END IF;
END
$$;

-- 每篇文章同時最多一個「開放中」的修訂（草稿 / 待審 / 退件）
CREATE UNIQUE INDEX IF NOT EXISTS uq_article_open_revision
    ON article_revisions(article_id) WHERE status IN ('draft', 'pending', 'rejected');
CREATE INDEX IF NOT EXISTS idx_revisions_pending
    ON article_revisions(submitted_at) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_revisions_tags   ON article_revisions USING GIN (tags);
CREATE INDEX IF NOT EXISTS idx_articles_author  ON articles(author_id);
CREATE INDEX IF NOT EXISTS idx_articles_published
    ON articles(published_at DESC) WHERE removed_at IS NULL AND public_revision_id IS NOT NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. 檢舉（不會自動下架，由審核員處理）
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS article_reports (
    id               UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id       UUID          NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    reporter_id      UUID          REFERENCES users(id) ON DELETE SET NULL,
    reason           VARCHAR(20)   NOT NULL
                     CHECK (reason IN ('misinformation', 'medical_advice', 'spam',
                                       'offensive', 'copyright', 'other')),
    detail           VARCHAR(500),
    status           VARCHAR(10)   NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open', 'resolved', 'dismissed')),
    handled_by       UUID          REFERENCES users(id) ON DELETE SET NULL,
    handled_at       TIMESTAMPTZ,
    resolution_note  VARCHAR(300),
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    UNIQUE (article_id, reporter_id)                      -- 同一人對同一篇只能檢舉一次
);
CREATE INDEX IF NOT EXISTS idx_reports_status ON article_reports(status, created_at);

COMMENT ON TABLE articles          IS '健康科普文章（內容在 article_revisions）';
COMMENT ON TABLE article_revisions IS '文章修訂：draft / pending / rejected / approved';
COMMENT ON TABLE article_reports   IS '文章檢舉';

COMMIT;
