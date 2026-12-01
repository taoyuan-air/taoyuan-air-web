"""
審核中心端點（moderator / admin）。
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from ..database import get_db
from ..models.user import User
from ..models.article import Article, ArticleRevision, ArticleReport
from ..schemas.article import RejectIn, RemoveIn, ResolveReportIn, DismissReportIn
from ..core.deps import get_current_user, require_permission, api_error
from ..core.permissions import Permission
from ..services.article_rules import get_public_revision
from ..services.audit import write_audit

router = APIRouter(prefix="/review", tags=["review"])

utcnow = lambda: datetime.now(timezone.utc)  # noqa: E731


async def _author_info(db: AsyncSession, author_id: uuid.UUID | None) -> dict:
    if author_id is None:
        return {"id": None, "username": "已註銷使用者", "expert_title": None}
    result = await db.execute(
        select(User.id, User.username, User.expert_title).where(User.id == author_id)
    )
    row = result.one_or_none()
    if not row:
        return {"id": None, "username": "已註銷使用者", "expert_title": None}
    return {"id": str(row.id), "username": row.username, "expert_title": row.expert_title}


def _rev_dict(rev: ArticleRevision) -> dict:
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


# ── 待審修訂 ──────────────────────────────────────────────────────────────────

@router.get("/revisions", response_model=list)
async def list_pending_revisions(
    current_user: User = Depends(require_permission(Permission.ARTICLE_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ArticleRevision)
        .where(ArticleRevision.status == "pending")
        .order_by(ArticleRevision.submitted_at.asc())
    )
    revisions = result.scalars().all()

    items = []
    for rev in revisions:
        art_result = await db.execute(select(Article).where(Article.id == rev.article_id))
        article = art_result.scalar_one_or_none()
        if not article:
            continue

        author = await _author_info(db, article.author_id)
        is_update = article.public_revision_id is not None

        public_content = None
        if is_update:
            pub_rev = await get_public_revision(db, article)
            if pub_rev:
                public_content = {
                    "title": pub_rev.title,
                    "summary": pub_rev.summary,
                    "body_md": pub_rev.body_md,
                    "tags": pub_rev.tags or [],
                    "refs": pub_rev.refs or [],
                }

        items.append({
            "revision": _rev_dict(rev),
            "article": {
                "id": str(article.id),
                "author": author,
                "public_content": public_content,
            },
            "is_update": is_update,
        })

    return items


@router.post("/revisions/{revision_id}/approve", status_code=200)
async def approve_revision(
    revision_id: uuid.UUID,
    current_user: User = Depends(require_permission(Permission.ARTICLE_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ArticleRevision)
        .where(ArticleRevision.id == revision_id)
        .with_for_update()
    )
    rev = result.scalar_one_or_none()
    if not rev or rev.status != "pending":
        raise api_error(409, "INVALID_STATE", "此修訂已非待審狀態")

    art_result = await db.execute(
        select(Article).where(Article.id == rev.article_id).with_for_update()
    )
    article = art_result.scalar_one_or_none()
    if not article:
        raise api_error(404, "NOT_FOUND", "找不到對應文章")

    # 自審禁止
    if article.author_id and article.author_id == current_user.id:
        raise api_error(403, "SELF_REVIEW_FORBIDDEN", "不可審核自己的文章")

    rev.status = "approved"
    rev.reviewed_by = current_user.id
    rev.reviewed_at = utcnow()

    article.public_revision_id = rev.id
    if not article.published_at:
        article.published_at = utcnow()

    await write_audit(
        db, current_user, "article.approve", "article", str(article.id),
        {"revision": str(rev.id)},
    )
    await db.flush()
    return {"message": "已通過審核"}


@router.post("/revisions/{revision_id}/reject", status_code=200)
async def reject_revision(
    revision_id: uuid.UUID,
    body: RejectIn,
    current_user: User = Depends(require_permission(Permission.ARTICLE_REVIEW)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ArticleRevision)
        .where(ArticleRevision.id == revision_id)
        .with_for_update()
    )
    rev = result.scalar_one_or_none()
    if not rev or rev.status != "pending":
        raise api_error(409, "INVALID_STATE", "此修訂已非待審狀態")

    art_result = await db.execute(select(Article).where(Article.id == rev.article_id))
    article = art_result.scalar_one_or_none()

    # 自審禁止
    if article and article.author_id and article.author_id == current_user.id:
        raise api_error(403, "SELF_REVIEW_FORBIDDEN", "不可審核自己的文章")

    rev.status = "rejected"
    rev.reject_reason = body.reason
    rev.reviewed_by = current_user.id
    rev.reviewed_at = utcnow()

    await write_audit(
        db, current_user, "article.reject", "article", str(rev.article_id),
        {"revision": str(rev.id), "reason": body.reason},
    )
    await db.flush()
    return {"message": "已退件"}


# ── 檢舉 ─────────────────────────────────────────────────────────────────────

@router.get("/reports", response_model=list)
async def list_reports(
    status: str = Query("open"),
    current_user: User = Depends(require_permission(Permission.REPORT_HANDLE)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ArticleReport)
        .where(ArticleReport.status == status)
        .order_by(ArticleReport.created_at.asc())
    )
    reports = result.scalars().all()

    items = []
    for rep in reports:
        # 文章資訊
        art_result = await db.execute(select(Article).where(Article.id == rep.article_id))
        article = art_result.scalar_one_or_none()

        article_info: dict
        if not article:
            article_info = {"id": str(rep.article_id), "title": "（文章已刪除）", "removed": True}
        elif article.removed_at:
            pub_rev = await get_public_revision(db, article) if article.public_revision_id else None
            article_info = {
                "id": str(article.id),
                "title": pub_rev.title if pub_rev else "（已下架）",
                "removed": True,
            }
        else:
            pub_rev = await get_public_revision(db, article) if article.public_revision_id else None
            author = await _author_info(db, article.author_id)
            article_info = {
                "id": str(article.id),
                "title": pub_rev.title if pub_rev else "（無公開版）",
                "summary": pub_rev.summary if pub_rev else "",
                "tags": pub_rev.tags if pub_rev else [],
                "author": author,
                "published_at": article.published_at.isoformat() if article.published_at else None,
                "removed": False,
            }

        # 同一篇文章被檢舉的次數
        count_result = await db.execute(
            select(func.count()).where(ArticleReport.article_id == rep.article_id)
        )
        count = count_result.scalar_one()

        items.append({
            "report": {
                "id": str(rep.id),
                "article_id": str(rep.article_id),
                "reporter_id": str(rep.reporter_id) if rep.reporter_id else None,
                "reason": rep.reason,
                "detail": rep.detail,
                "status": rep.status,
                "handled_by": str(rep.handled_by) if rep.handled_by else None,
                "handled_at": rep.handled_at.isoformat() if rep.handled_at else None,
                "resolution_note": rep.resolution_note,
                "created_at": rep.created_at.isoformat(),
            },
            "article": article_info,
            "report_count_for_article": count,
        })

    return items


@router.post("/reports/{report_id}/dismiss", status_code=200)
async def dismiss_report(
    report_id: uuid.UUID,
    body: DismissReportIn,
    current_user: User = Depends(require_permission(Permission.REPORT_HANDLE)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ArticleReport).where(ArticleReport.id == report_id))
    rep = result.scalar_one_or_none()
    if not rep:
        raise api_error(404, "NOT_FOUND", "找不到此檢舉")

    rep.status = "dismissed"
    rep.handled_by = current_user.id
    rep.handled_at = utcnow()
    rep.resolution_note = body.note

    await write_audit(db, current_user, "report.dismiss", "report", str(report_id))
    await db.flush()
    return {"message": "已駁回檢舉"}


@router.post("/reports/{report_id}/resolve", status_code=200)
async def resolve_report(
    report_id: uuid.UUID,
    body: ResolveReportIn,
    current_user: User = Depends(require_permission(Permission.REPORT_HANDLE)),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ArticleReport).where(ArticleReport.id == report_id))
    rep = result.scalar_one_or_none()
    if not rep:
        raise api_error(404, "NOT_FOUND", "找不到此檢舉")

    rep.status = "resolved"
    rep.handled_by = current_user.id
    rep.handled_at = utcnow()
    rep.resolution_note = body.note

    if body.remove_article:
        # 需同時具備 article:remove 權限
        from ..core.permissions import effective_permissions
        perms, _ = effective_permissions(current_user)
        if Permission.ARTICLE_REMOVE not in perms:
            raise api_error(403, "FORBIDDEN", "您沒有下架文章的權限")

        art_result = await db.execute(select(Article).where(Article.id == rep.article_id))
        article = art_result.scalar_one_or_none()
        if article:
            article.removed_at = utcnow()
            article.removed_by = current_user.id
            article.removed_reason = body.note or "檢舉成立"
            await write_audit(
                db, current_user, "article.remove", "article", str(rep.article_id),
                {"via_report": str(report_id)},
            )

    await write_audit(db, current_user, "report.resolve", "report", str(report_id))
    await db.flush()
    return {"message": "已處理檢舉"}
