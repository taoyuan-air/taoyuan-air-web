import uuid
from datetime import datetime
from sqlalchemy import (
    Boolean, Column, DateTime, String, Text, ForeignKey, ARRAY, func
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from ..database import Base


class Article(Base):
    __tablename__ = "articles"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    author_id          = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    public_revision_id = Column(UUID(as_uuid=True), ForeignKey("article_revisions.id", ondelete="SET NULL"), nullable=True)
    published_at       = Column(DateTime(timezone=True), nullable=True)
    removed_at         = Column(DateTime(timezone=True), nullable=True)
    removed_by         = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    removed_reason     = Column(String(300), nullable=True)
    created_at         = Column(DateTime(timezone=True), server_default=func.now())
    updated_at         = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    revisions          = relationship("ArticleRevision", back_populates="article",
                                      foreign_keys="ArticleRevision.article_id",
                                      order_by="ArticleRevision.created_at.desc()")
    public_revision    = relationship("ArticleRevision",
                                      foreign_keys=[public_revision_id],
                                      primaryjoin="Article.public_revision_id == ArticleRevision.id",
                                      uselist=False,
                                      lazy="joined")
    author             = relationship("User", foreign_keys=[author_id], lazy="joined")


class ArticleRevision(Base):
    __tablename__ = "article_revisions"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id   = Column(UUID(as_uuid=True), ForeignKey("articles.id", ondelete="CASCADE"), nullable=False)
    title        = Column(String(80), nullable=False)
    summary      = Column(String(140), nullable=False, default="")
    body_md      = Column(Text, nullable=False, default="")
    tags         = Column(ARRAY(Text), nullable=False, default=list)
    refs         = Column(JSONB, nullable=False, default=list)
    status       = Column(String(10), nullable=False)   # draft | pending | rejected | approved
    reject_reason= Column(String(300), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at  = Column(DateTime(timezone=True), nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())
    updated_at   = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    article      = relationship("Article", back_populates="revisions",
                                foreign_keys=[article_id])
    reviewer     = relationship("User", foreign_keys=[reviewed_by], lazy="joined")
