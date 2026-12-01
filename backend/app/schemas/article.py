import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, field_validator


# ── 內容 ──────────────────────────────────────────────────────────────────────

class ArticleReference(BaseModel):
    title: str
    url: str


class ArticleContentIn(BaseModel):
    """前端送入的文章內容（建立/更新用）。"""
    title: str
    summary: str = ""
    body_md: str = ""
    tags: list[str] = []
    refs: list[ArticleReference] = []


# ── 作者資訊 ──────────────────────────────────────────────────────────────────

class AuthorInfo(BaseModel):
    id: Optional[uuid.UUID]
    username: str
    expert_title: Optional[str] = None


# ── 修訂 ─────────────────────────────────────────────────────────────────────

class RevisionOut(BaseModel):
    id: uuid.UUID
    article_id: uuid.UUID
    title: str
    summary: str
    body_md: str
    tags: list[str]
    refs: list[dict]
    status: str
    reject_reason: Optional[str]
    submitted_at: Optional[datetime]
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── 文章（作者視角）──────────────────────────────────────────────────────────

class ArticleOut(BaseModel):
    id: uuid.UUID
    author: AuthorInfo
    created_at: datetime
    published_at: Optional[datetime]
    public_content: Optional[dict]       # None = 尚未公開
    public_revision_id: Optional[uuid.UUID]
    open_revision: Optional[RevisionOut]
    removed: Optional[dict]              # None 或 {at, by, reason}

    model_config = {"from_attributes": True}


# ── 公開文章列表 ──────────────────────────────────────────────────────────────

class PublicArticleListItem(BaseModel):
    id: uuid.UUID
    title: str
    summary: str
    tags: list[str]
    author: AuthorInfo
    published_at: datetime


class PublicArticleDetail(PublicArticleListItem):
    body_md: str
    refs: list[dict]


# ── 分頁 ─────────────────────────────────────────────────────────────────────

class Page(BaseModel):
    items: list
    total: int
    page: int
    page_size: int


# ── 審核佇列 ─────────────────────────────────────────────────────────────────

class ReviewQueueItem(BaseModel):
    revision: RevisionOut
    article: dict          # {id, author, public_content}
    is_update: bool        # 是否為已公開文章的修訂


# ── 檢舉 ─────────────────────────────────────────────────────────────────────

class ReportIn(BaseModel):
    reason: str
    detail: Optional[str] = None

    @field_validator("reason")
    @classmethod
    def valid_reason(cls, v: str) -> str:
        valid = {"misinformation", "medical_advice", "spam", "offensive", "copyright", "other"}
        if v not in valid:
            raise ValueError("無效的檢舉原因")
        return v


class ReportOut(BaseModel):
    id: uuid.UUID
    article_id: uuid.UUID
    reporter_id: Optional[uuid.UUID]
    reason: str
    detail: Optional[str]
    status: str
    handled_by: Optional[uuid.UUID]
    handled_at: Optional[datetime]
    resolution_note: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class ReportQueueItem(BaseModel):
    report: ReportOut
    article: dict
    report_count_for_article: int


# ── 審核操作 ─────────────────────────────────────────────────────────────────

class RejectIn(BaseModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def reason_min_length(cls, v: str) -> str:
        if len(v.strip()) < 4:
            raise ValueError("退件理由至少 4 字")
        return v


class RemoveIn(BaseModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def reason_min_length(cls, v: str) -> str:
        if len(v.strip()) < 4:
            raise ValueError("下架理由至少 4 字")
        return v


class ResolveReportIn(BaseModel):
    note: Optional[str] = None
    remove_article: bool = False


class DismissReportIn(BaseModel):
    note: Optional[str] = None


# ── 冷卻 ─────────────────────────────────────────────────────────────────────

class CooldownOut(BaseModel):
    retry_after_seconds: int
