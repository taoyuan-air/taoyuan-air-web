"""
文章系統端點。
路由順序：/articles/mine 和 /articles/submit-cooldown 必須在 /articles/{id} 之前。
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, delete
from sqlalchemy.exc import IntegrityError

from ..database import get_db
from ..models.user import User
from ..models.article import Article, ArticleRevision, ArticleReport
from ..schemas.article import (
    ArticleContentIn, ArticleOut, PublicArticleListItem, PublicArticleDetail,
    ReportIn, CooldownOut, RevisionOut,
)
from ..core.deps import get_current_user, require_permission, api_error
from ..core.permissions import Permission
from ..services.article_rules import (
    validate_content_strict, validate_content_loose,
    acquire_submit_slot, get_owned_article, get_open_revision, get_public_revision,
)
from ..services.audit import write_audit
from ..config import settings

router = APIRouter(prefix="/articles", tags=["articles"])

utcnow = lambda: datetime.now(timezone.utc)  # noqa: E731


# ── 序列化輔助 ────────────────────────────────────────────────────────────────

async def _author_info(db: AsyncSession, author_id: uuid.UUID | None) -> dict:
    if author_id is None:
        return {"id": None, "username": "已註銷使用者", "expert_title": None}
    result = await db.execute(select(User).where(User.id == author_id))
    u = result.scalar_one_or_none()
    if not u:
        return {"id": None, "username": "已註銷使用者", "expert_title": None}
    return {"id": str(u.id), "username": u.username, "expert_title": u.expert_title}


def _rev_to_dict(rev: ArticleRevision) -> dict:
    return {
        "id": str(rev.id),
        "article_id": str(rev.article_id),
        "title": rev.title,
        "summary": rev.summary,
        "body_md": rev.body_md,
        "tags": rev.tags or [],
        "refs": rev.refs or [],
        "status": rev.status,
        "reject_reason": rev.reject_reason,
        "submitted_at": rev.submitted_at.isoformat() if rev.submitted_at else None,
        "updated_at": rev.updated_at.isoformat() if rev.updated_at else None,
    }


def _content_dict(rev: ArticleRevision) -> dict:
    return {
        "title": rev.title,
        "summary": rev.summary,
        "body_md": rev.body_md,
        "tags": rev.tags or [],
        "refs": rev.refs or [],
    }


async def _serialize_article(db: AsyncSession, article: Article) -> dict:
    author = await _author_info(db, article.author_id)

    public_content = None
    if article.public_revision_id:
        pub_rev = await get_public_revision(db, article)
        if pub_rev:
            public_content = _content_dict(pub_rev)

    open_rev = await get_open_revision(db, article.id)

    removed = None
    if article.removed_at:
        removed = {
            "at": article.removed_at.isoformat(),
            "by": str(article.removed_by) if article.removed_by else None,
            "reason": article.removed_reason,
        }

    return {
        "id": str(article.id),
        "author": author,
        "created_at": article.created_at.isoformat(),
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "public_content": public_content,
        "public_revision_id": str(article.public_revision_id) if article.public_revision_id else None,
        "open_revision": _rev_to_dict(open_rev) if open_rev else None,
        "removed": removed,
    }


# ── 讀者端點 ─────────────────────────────────────────────────────────────────

@router.get("", response_model=dict)
async def list_published(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    tag: str | None = Query(None),
    q: str | None = Query(None),
    current_user: User = Depends(require_permission(Permission.ARTICLE_READ)),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Article)
        .where(
            Article.removed_at.is_(None),
            Article.public_revision_id.isnot(None),
        )
        .order_by(Article.published_at.desc())
    )

    # 取得有公開版的文章後在應用層過濾（文章數量尚小，可接受）
    result = await db.execute(stmt)
    articles = result.scalars().all()

    # 組裝列表（需 join revision 取 title/tags）
    items = []
    for art in articles:
        pub_rev = await get_public_revision(db, art)
        if not pub_rev:
            continue
        # tag 篩選
        if tag and tag not in (pub_rev.tags or []):
            continue
        # 標題搜尋（ILIKE 模擬）
        if q and q.lower() not in pub_rev.title.lower():
            continue
        author = await _author_info(db, art.author_id)
        summary = pub_rev.summary or pub_rev.body_md[:120]
        items.append({
            "id": str(art.id),
            "title": pub_rev.title,
            "summary": summary,
            "tags": pub_rev.tags or [],
            "author": author,
            "published_at": art.published_at.isoformat() if art.published_at else None,
        })

    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start: start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/submit-cooldown", response_model=CooldownOut)
async def get_submit_cooldown(
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    from datetime import timedelta
    cooldown = timedelta(minutes=settings.ARTICLE_SUBMIT_COOLDOWN_MINUTES)
    now = utcnow()
    last = current_user.last_article_submitted_at
    if last is None:
        return {"retry_after_seconds": 0}
    # last 可能是 naive datetime，補上 tzinfo
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    elapsed = now - last
    if elapsed >= cooldown:
        return {"retry_after_seconds": 0}
    remaining = max(0, int((cooldown - elapsed).total_seconds()))
    return {"retry_after_seconds": remaining}


@router.get("/mine", response_model=list)
async def list_mine(
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Article)
        .where(Article.author_id == current_user.id)
        .order_by(Article.created_at.desc())
    )
    articles = result.scalars().all()
    return [await _serialize_article(db, a) for a in articles]


@router.get("/{article_id}", response_model=dict)
async def get_published(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_READ)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one_or_none()
    if not article or article.removed_at or not article.public_revision_id:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")

    pub_rev = await get_public_revision(db, article)
    if not pub_rev:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")

    author = await _author_info(db, article.author_id)
    return {
        "id": str(article.id),
        "title": pub_rev.title,
        "summary": pub_rev.summary,
        "body_md": pub_rev.body_md,
        "tags": pub_rev.tags or [],
        "refs": pub_rev.refs or [],
        "author": author,
        "published_at": article.published_at.isoformat() if article.published_at else None,
    }


@router.get("/{article_id}/mine", response_model=dict)
async def get_mine(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)
    return await _serialize_article(db, article)


# ── 作者端點 ─────────────────────────────────────────────────────────────────

@router.post("", response_model=dict, status_code=201)
async def create_draft(
    body: ArticleContentIn,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    errors = validate_content_loose(body.model_dump(mode="json"))
    if errors:
        raise api_error(422, "VALIDATION_ERROR", "請修正標示的欄位", field_errors=errors)

    article = Article(author_id=current_user.id)
    db.add(article)
    await db.flush()

    rev = ArticleRevision(
        article_id=article.id,
        title=body.title,
        summary=body.summary,
        body_md=body.body_md,
        tags=body.tags,
        refs=[r.model_dump() for r in body.refs],
        status="draft",
    )
    db.add(rev)
    await db.flush()
    await db.refresh(article)
    await db.refresh(rev)
    return await _serialize_article(db, article)


@router.put("/{article_id}/revision", response_model=dict)
async def save_revision(
    article_id: uuid.UUID,
    body: ArticleContentIn,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)
    errors = validate_content_loose(body.model_dump(mode="json"))
    if errors:
        raise api_error(422, "VALIDATION_ERROR", "請修正標示的欄位", field_errors=errors)

    open_rev = await get_open_revision(db, article.id, for_update=True)

    if open_rev and open_rev.status == "pending":
        raise api_error(409, "INVALID_STATE", "目前有待審中的修訂，請先撤回再編輯")

    new_data = dict(
        title=body.title,
        summary=body.summary,
        body_md=body.body_md,
        tags=body.tags,
        refs=[r.model_dump() for r in body.refs],
    )

    if open_rev and open_rev.status in ("draft", "rejected"):
        for k, v in new_data.items():
            setattr(open_rev, k, v)
        open_rev.updated_at = utcnow()
    else:
        # 無開放修訂（已公開或全新）→ 建立新 draft
        rev = ArticleRevision(article_id=article.id, status="draft", **new_data)
        db.add(rev)

    await db.flush()
    await db.refresh(article)
    return await _serialize_article(db, article)


@router.post("/{article_id}/submit", response_model=dict)
async def submit_article(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_SUBMIT)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)
    rev = await get_open_revision(db, article.id, for_update=True)

    if not rev or rev.status not in ("draft", "rejected"):
        raise api_error(409, "INVALID_STATE", "目前狀態無法送審，請確認文章狀態")

    # 嚴格驗證（送審用）
    content = {
        "title": rev.title, "summary": rev.summary,
        "body_md": rev.body_md, "tags": rev.tags or [],
        "refs": rev.refs or [],
    }
    errors = validate_content_strict(content)
    if errors:
        raise api_error(422, "VALIDATION_ERROR", "內容未通過驗證", field_errors=errors)

    # 驗證通過後才消耗冷卻
    await acquire_submit_slot(db, current_user)

    rev.status = "pending"
    rev.submitted_at = utcnow()
    rev.reject_reason = None
    rev.updated_at = utcnow()

    await write_audit(db, current_user, "article.submit", "article", str(article.id))
    await db.flush()
    await db.refresh(article)
    return await _serialize_article(db, article)


@router.post("/{article_id}/withdraw", response_model=dict)
async def withdraw_article(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)
    rev = await get_open_revision(db, article.id, for_update=True)

    if not rev or rev.status != "pending":
        raise api_error(409, "INVALID_STATE", "目前修訂不在待審狀態")

    rev.status = "draft"
    rev.updated_at = utcnow()
    # 撤回不重置冷卻（last_article_submitted_at 保持不變）

    await db.flush()
    await db.refresh(article)
    return await _serialize_article(db, article)


@router.delete("/{article_id}/revision", response_model=dict)
async def discard_revision(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)
    rev = await get_open_revision(db, article.id, for_update=True)

    if not rev or rev.status not in ("draft", "rejected"):
        raise api_error(409, "INVALID_STATE", "沒有可丟棄的草稿或退件修訂")

    await db.delete(rev)
    await db.flush()

    # 若無公開版，整篇文章一起刪除
    if not article.public_revision_id:
        await db.delete(article)
        await db.flush()
        return {"deleted": True, "article_id": str(article_id)}

    await db.refresh(article)
    return await _serialize_article(db, article)


@router.delete("/{article_id}", status_code=204)
async def delete_article(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_EDIT_OWN)),
    db: AsyncSession = Depends(get_db),
):
    article = await get_owned_article(db, article_id, current_user)

    if article.public_revision_id:
        # 已公開 → 下架
        article.removed_at = utcnow()
        article.removed_by = current_user.id
        article.removed_reason = "author_deleted"
    else:
        # 未公開 → 直接刪除
        await db.delete(article)

    await db.flush()


# ── 檢舉 ─────────────────────────────────────────────────────────────────────

@router.post("/{article_id}/reports", status_code=201)
async def report_article(
    article_id: uuid.UUID,
    body: ReportIn,
    current_user: User = Depends(require_permission(Permission.REPORT_CREATE)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one_or_none()

    if not article or article.removed_at or not article.public_revision_id:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")

    # 不能檢舉自己的文章
    if article.author_id == current_user.id:
        raise api_error(403, "FORBIDDEN", "不可檢舉自己的文章")

    report = ArticleReport(
        article_id=article_id,
        reporter_id=current_user.id,
        reason=body.reason,
        detail=body.detail,
    )
    db.add(report)
    try:
        await db.flush()
    except IntegrityError:
        raise api_error(409, "ALREADY_REPORTED", "您已檢舉過此文章")

    return {"message": "已收到檢舉"}


# ── 審核員：下架/恢復 ─────────────────────────────────────────────────────────

@router.post("/{article_id}/remove", status_code=200)
async def remove_article(
    article_id: uuid.UUID,
    body: dict,
    current_user: User = Depends(require_permission(Permission.ARTICLE_REMOVE)),
    db: AsyncSession = Depends(get_db),
):
    reason = (body.get("reason") or "").strip()
    if len(reason) < 4:
        raise api_error(422, "VALIDATION_ERROR", "下架理由至少 4 字")

    result = await db.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one_or_none()
    if not article:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")

    article.removed_at = utcnow()
    article.removed_by = current_user.id
    article.removed_reason = reason

    await write_audit(db, current_user, "article.remove", "article", str(article_id), {"reason": reason})
    await db.flush()
    return {"message": "已下架"}


@router.post("/{article_id}/restore", status_code=200)
async def restore_article(
    article_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_REMOVE)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Article).where(Article.id == article_id))
    article = result.scalar_one_or_none()
    if not article:
        raise api_error(404, "NOT_FOUND", "找不到這篇文章")

    article.removed_at = None
    article.removed_by = None
    article.removed_reason = None

    await write_audit(db, current_user, "article.restore", "article", str(article_id))
    await db.flush()
    return {"message": "已恢復"}
