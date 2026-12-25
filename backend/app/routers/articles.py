"""
Health articles router
======================
GET    /api/articles            → list articles (all logged-in users)
POST   /api/articles            → create article (mod/admin)
GET    /api/articles/{id}       → article detail (all logged-in users)
PATCH  /api/articles/{id}       → update open revision (mod/admin)
POST   /api/articles/{id}/action → publish | unpublish | approve | reject (mod/admin)
DELETE /api/articles/{id}       → hard delete (admin only)
"""
from datetime import datetime, timezone
from typing import List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, joinedload

from ..database import get_db
from ..core.deps import get_current_user
from ..models.user import User
from ..models.article import Article, ArticleRevision
from ..schemas.article import (
    ArticleCard, ArticleDetail, ArticleCreate, ArticleUpdate,
    ArticlePublishAction, AuthorEmbed, RevisionPublic,
)

router = APIRouter(prefix="/articles", tags=["articles"])


# ─── Permission helpers ───────────────────────────────────────────────────────

def _is_editor(user: User) -> bool:
    return user.role in ("moderator", "admin")


def _require_editor(user: User) -> None:
    if not _is_editor(user):
        raise HTTPException(status_code=403, detail="需要 moderator 或 admin 權限")


def _require_admin(user: User) -> None:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="需要 admin 權限")


# ─── ORM → dict helpers ───────────────────────────────────────────────────────

def _rev_dict(r: Optional[ArticleRevision]) -> Optional[dict]:
    if r is None:
        return None
    return {
        "id": r.id,
        "title": r.title,
        "summary": r.summary,
        "body_md": r.body_md,
        "tags": r.tags or [],
        "refs": r.refs or [],
        "status": r.status,
        "reject_reason": r.reject_reason,
        "submitted_at": r.submitted_at,
        "reviewed_at": r.reviewed_at,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
    }


def _author_dict(user: Optional[User]) -> Optional[dict]:
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "expert_title": getattr(user, "expert_title", None),
    }


def _open_rev(revisions: list) -> Optional[ArticleRevision]:
    return next((r for r in revisions if r.status in ("draft", "pending", "rejected")), None)


# ─── DB helpers ──────────────────────────────────────────────────────────────

async def _fetch_article(article_id: uuid.UUID, db: AsyncSession) -> Article:
    result = await db.execute(
        select(Article)
        .options(
            selectinload(Article.revisions),
            joinedload(Article.public_revision),
            joinedload(Article.author),
        )
        .where(Article.id == article_id, Article.removed_at.is_(None))
    )
    article = result.scalar_one_or_none()
    if article is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return article


def _to_detail(article: Article) -> dict:
    return {
        "id": article.id,
        "author": _author_dict(article.author),
        "published_at": article.published_at,
        "created_at": article.created_at,
        "updated_at": article.updated_at,
        "public_revision": _rev_dict(article.public_revision),
        "open_revision": _rev_dict(_open_rev(article.revisions)),
    }


def _to_card(article: Article, include_open: bool) -> Optional[dict]:
    rev = article.public_revision
    open = _open_rev(article.revisions)

    # For editors without a public revision, show the open draft
    if rev is None and include_open and open is not None:
        rev = open

    if rev is None:
        return None

    return {
        "id": article.id,
        "author": _author_dict(article.author),
        "published_at": article.published_at,
        "created_at": article.created_at,
        "updated_at": article.updated_at,
        "title": rev.title,
        "summary": rev.summary,
        "tags": rev.tags or [],
        "open_status": open.status if (include_open and open) else None,
    }


# ─── Routes ───────────────────────────────────────────────────────────────────

@router.get("", response_model=List[ArticleCard])
async def list_articles(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    is_editor = _is_editor(current_user)

    stmt = (
        select(Article)
        .options(
            selectinload(Article.revisions),
            joinedload(Article.public_revision),
            joinedload(Article.author),
        )
        .where(Article.removed_at.is_(None))
    )
    if not is_editor:
        stmt = stmt.where(Article.public_revision_id.isnot(None))

    stmt = stmt.order_by(Article.published_at.desc().nullslast(), Article.created_at.desc())

    rows = await db.execute(stmt)
    articles = rows.scalars().unique().all()

    return [c for a in articles if (c := _to_card(a, is_editor)) is not None]


@router.post("", response_model=ArticleDetail, status_code=201)
async def create_article(
    body: ArticleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_editor(current_user)
    now = datetime.now(timezone.utc)

    article = Article(author_id=current_user.id)
    if body.publish:
        article.published_at = now
    db.add(article)
    await db.flush()

    rev_status = "approved" if body.publish else "draft"
    revision = ArticleRevision(
        article_id=article.id,
        title=body.title,
        summary=body.summary,
        body_md=body.body_md,
        tags=body.tags,
        refs=body.refs,
        status=rev_status,
        reviewed_by=current_user.id if body.publish else None,
        reviewed_at=now if body.publish else None,
        submitted_at=now if body.publish else None,
    )
    db.add(revision)
    await db.flush()

    if body.publish:
        article.public_revision_id = revision.id
        await db.flush()

    return _to_detail(await _fetch_article(article.id, db))


@router.get("/{article_id}", response_model=ArticleDetail)
async def get_article(
    article_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    article = await _fetch_article(article_id, db)
    if not _is_editor(current_user) and article.public_revision_id is None:
        raise HTTPException(status_code=404, detail="文章不存在")
    return _to_detail(article)


@router.patch("/{article_id}", response_model=ArticleDetail)
async def update_article(
    article_id: uuid.UUID,
    body: ArticleUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_editor(current_user)
    article = await _fetch_article(article_id, db)

    open = _open_rev(article.revisions)
    if open is None:
        # Create a new draft branching from public revision
        pub = article.public_revision
        open = ArticleRevision(
            article_id=article_id,
            title=pub.title if pub else "",
            summary=pub.summary if pub else "",
            body_md=pub.body_md if pub else "",
            tags=list(pub.tags) if pub else [],
            refs=list(pub.refs) if pub else [],
            status="draft",
        )
        db.add(open)
        await db.flush()
        article.revisions.append(open)

    if body.title is not None:
        open.title = body.title
    if body.summary is not None:
        open.summary = body.summary
    if body.body_md is not None:
        open.body_md = body.body_md
    if body.tags is not None:
        open.tags = body.tags
    if body.refs is not None:
        open.refs = body.refs

    await db.flush()
    return _to_detail(await _fetch_article(article_id, db))


@router.post("/{article_id}/action", response_model=ArticleDetail)
async def article_action(
    article_id: uuid.UUID,
    body: ArticlePublishAction,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_editor(current_user)
    article = await _fetch_article(article_id, db)
    now = datetime.now(timezone.utc)

    if body.action == "publish":
        open = _open_rev(article.revisions)
        if open is None:
            raise HTTPException(status_code=400, detail="沒有草稿可發布")
        open.status = "approved"
        open.reviewed_by = current_user.id
        open.reviewed_at = now
        open.submitted_at = open.submitted_at or now
        article.public_revision_id = open.id
        if article.published_at is None:
            article.published_at = now

    elif body.action == "unpublish":
        article.public_revision_id = None
        article.published_at = None

    elif body.action == "approve":
        open = _open_rev(article.revisions)
        if open is None:
            raise HTTPException(status_code=400, detail="沒有待審修訂")
        open.status = "approved"
        open.reviewed_by = current_user.id
        open.reviewed_at = now
        article.public_revision_id = open.id
        if article.published_at is None:
            article.published_at = now

    elif body.action == "reject":
        open = _open_rev(article.revisions)
        if open is None:
            raise HTTPException(status_code=400, detail="沒有待審修訂")
        open.status = "rejected"
        open.reject_reason = body.reason
        open.reviewed_by = current_user.id
        open.reviewed_at = now

    else:
        raise HTTPException(status_code=400, detail=f"不認識的 action: {body.action}")

    await db.flush()
    return _to_detail(await _fetch_article(article_id, db))


@router.delete("/{article_id}", status_code=204)
async def delete_article(
    article_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin(current_user)
    article = await _fetch_article(article_id, db)
    await db.delete(article)
    await db.flush()
