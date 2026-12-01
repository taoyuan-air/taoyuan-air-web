"""
文章驗證、送審冷卻、狀態轉換輔助函式。
與前端 validate.ts 保持完全一致的驗證規則。
"""
import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select, update, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models.user import User
from ..models.article import Article, ArticleRevision
from ..core.deps import api_error

ARTICLE_TAGS = {
    "空氣污染基礎", "AQI與標準", "污染來源",
    "防護與生活", "法規政策", "研究新知",
}


# ── 驗證 ──────────────────────────────────────────────────────────────────────

def _has_forbidden_content(body_md: str) -> bool:
    """檢查 body_md 是否含禁止內容（HTML、圖片語法、危險協定）。"""
    if re.search(r"<\s*[A-Za-z!/]", body_md):
        return True
    if "![" in body_md:
        return True
    if re.search(r"javascript:", body_md, re.IGNORECASE):
        return True
    if re.search(r"data:", body_md, re.IGNORECASE):
        return True
    return False


def _is_valid_https_url(url: str) -> bool:
    return bool(re.match(r"^https://[^\s]+$", url))


def validate_content_strict(data: dict) -> dict[str, str]:
    """嚴格驗證（送審用）。回傳 {欄位: 錯誤訊息}，空 dict 表示通過。"""
    errors: dict[str, str] = {}

    title = (data.get("title") or "").strip()
    if not (5 <= len(title) <= 80):
        errors["title"] = "標題需為 5–80 字"

    summary = data.get("summary") or ""
    if len(summary) > 140:
        errors["summary"] = "摘要最多 140 字"

    body_md = data.get("body_md") or ""
    body_len = len(body_md)
    if not (200 <= body_len <= 10000):
        errors["body_md"] = "內文需為 200–10000 字"
    elif _has_forbidden_content(body_md):
        errors["body_md"] = "不支援 HTML 標籤、圖片語法或危險連結"

    tags = data.get("tags") or []
    if not (1 <= len(tags) <= 5) or not all(t in ARTICLE_TAGS for t in tags):
        errors["tags"] = "請選擇 1–5 個分類"

    refs = data.get("refs") or []
    if not (1 <= len(refs) <= 10):
        errors["refs"] = "請至少附 1 筆、最多 10 筆 https 參考來源"
    else:
        for i, ref in enumerate(refs):
            rt = (ref.get("title") or "").strip()
            ru = (ref.get("url") or "").strip()
            if not (1 <= len(rt) <= 100):
                errors[f"refs[{i}].title"] = "來源標題需為 1–100 字"
            if not _is_valid_https_url(ru):
                errors[f"refs[{i}].url"] = "來源網址需為合法 https:// 連結"

    return errors


def validate_content_loose(data: dict) -> dict[str, str]:
    """寬鬆驗證（草稿存檔用）：只驗標題非空與上限，tags 在白名單，refs url 若有則需 https。"""
    errors: dict[str, str] = {}

    title = (data.get("title") or "").strip()
    if not title:
        errors["title"] = "標題不可為空"
    elif len(title) > 80:
        errors["title"] = "標題最多 80 字"

    summary = data.get("summary") or ""
    if len(summary) > 140:
        errors["summary"] = "摘要最多 140 字"

    body_md = data.get("body_md") or ""
    if len(body_md) > 10000:
        errors["body_md"] = "內文最多 10000 字"

    tags = data.get("tags") or []
    if len(tags) > 5 or not all(t in ARTICLE_TAGS for t in tags):
        errors["tags"] = "分類超出範圍"

    refs = data.get("refs") or []
    if len(refs) > 10:
        errors["refs"] = "來源最多 10 筆"
    else:
        for i, ref in enumerate(refs):
            ru = (ref.get("url") or "").strip()
            if ru and not _is_valid_https_url(ru):
                errors[f"refs[{i}].url"] = "來源網址需為合法 https:// 連結"

    return errors


# ── 送審冷卻（原子操作，防併發繞過）────────────────────────────────────────────

async def acquire_submit_slot(db: AsyncSession, user: User) -> None:
    """
    嘗試取得送審槽。
    條件式 UPDATE 是單一原子操作：只有在冷卻已過時才更新時間戳並成功。
    若更新失敗表示冷卻中，讀取剩餘秒數後拋 429。
    """
    cooldown = timedelta(minutes=settings.ARTICLE_SUBMIT_COOLDOWN_MINUTES)
    now = datetime.now(timezone.utc)

    res = await db.execute(
        update(User)
        .where(User.id == user.id)
        .where(
            or_(
                User.last_article_submitted_at.is_(None),
                User.last_article_submitted_at <= now - cooldown,
            )
        )
        .values(last_article_submitted_at=now)
        .returning(User.id)
    )
    if res.scalar_one_or_none() is None:
        result = await db.execute(
            select(User.last_article_submitted_at).where(User.id == user.id)
        )
        last = result.scalar_one()
        retry = max(1, int((last + cooldown - now).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "送審過於頻繁，請稍後再試",
                "retry_after_seconds": retry,
            },
            headers={"Retry-After": str(retry)},
        )


# ── 資料庫查詢輔助 ─────────────────────────────────────────────────────────────

async def get_owned_article(
    db: AsyncSession, article_id: uuid.UUID, user: User
) -> Article:
    """取得文章；若不存在或不屬於當前使用者，一律回 404（不洩漏存在性）。"""
    result = await db.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one_or_none()
    if article is None or article.author_id != user.id:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")
    return article


async def get_open_revision(
    db: AsyncSession, article_id: uuid.UUID, for_update: bool = False
) -> ArticleRevision | None:
    """取得文章的開放修訂（draft/pending/rejected），可選鎖列。"""
    stmt = select(ArticleRevision).where(
        ArticleRevision.article_id == article_id,
        ArticleRevision.status.in_(["draft", "pending", "rejected"]),
    )
    if for_update:
        stmt = stmt.with_for_update()
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_public_revision(
    db: AsyncSession, article: Article
) -> ArticleRevision | None:
    """取得文章目前公開的修訂版本。"""
    if not article.public_revision_id:
        return None
    result = await db.execute(
        select(ArticleRevision).where(ArticleRevision.id == article.public_revision_id)
    )
    return result.scalar_one_or_none()
