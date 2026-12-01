from sqlalchemy.ext.asyncio import AsyncSession
from ..models.audit import AuditLog
from ..models.user import User


async def write_audit(
    db: AsyncSession,
    actor: User,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict | None = None,
) -> None:
    """寫入一筆稽核紀錄。fire-and-forget（與主交易同一個 session）。"""
    db.add(AuditLog(
        actor_id=actor.id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail or {},
    ))
