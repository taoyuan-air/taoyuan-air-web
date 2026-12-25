from __future__ import annotations
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid


# ── Revision ──────────────────────────────────────────────────────────────────

class RevisionPublic(BaseModel):
    id: uuid.UUID
    title: str
    summary: str
    body_md: str
    tags: List[str]
    refs: list
    status: str
    reject_reason: Optional[str] = None
    submitted_at: Optional[datetime] = None
    reviewed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ── Author (embedded) ─────────────────────────────────────────────────────────

class AuthorEmbed(BaseModel):
    id: uuid.UUID
    username: str
    expert_title: Optional[str] = None

    model_config = {"from_attributes": True}


# ── Article list item (card) ──────────────────────────────────────────────────

class ArticleCard(BaseModel):
    id: uuid.UUID
    author: Optional[AuthorEmbed] = None
    published_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # from public_revision
    title: str
    summary: str
    tags: List[str]
    # for editors: also expose open revision status
    open_status: Optional[str] = None   # draft | pending | rejected | None

    model_config = {"from_attributes": True}


# ── Article detail ────────────────────────────────────────────────────────────

class ArticleDetail(BaseModel):
    id: uuid.UUID
    author: Optional[AuthorEmbed] = None
    published_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    public_revision: Optional[RevisionPublic] = None
    # for editors: open (draft/pending/rejected) revision if any
    open_revision: Optional[RevisionPublic] = None

    model_config = {"from_attributes": True}


# ── Write requests ────────────────────────────────────────────────────────────

class ArticleCreate(BaseModel):
    title: str = Field(..., max_length=80)
    summary: str = Field("", max_length=140)
    body_md: str = Field("")
    tags: List[str] = Field(default_factory=list)
    refs: list = Field(default_factory=list)
    publish: bool = False   # True → status=approved immediately (mod/admin shortcut)


class ArticleUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=80)
    summary: Optional[str] = Field(None, max_length=140)
    body_md: Optional[str] = None
    tags: Optional[List[str]] = None
    refs: Optional[list] = None


class ArticlePublishAction(BaseModel):
    action: str   # "publish" | "unpublish" | "approve" | "reject"
    reason: Optional[str] = None
