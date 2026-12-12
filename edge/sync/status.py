"""Queue status for the kiosk: what is waiting, what was acknowledged, what needs review."""

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from edge.storage.models import SyncOutbox

ATTENTION_LIMIT = 50


def queue_status(db: Session) -> dict:
    """Counts by state, the latest acknowledgement and the entries that halted.

    ``held`` rows wait for the operator to submit; ``queued`` rows wait for the worker.
    """
    state = case(
        (
            (SyncOutbox.status == "pending") & SyncOutbox.next_attempt_at.is_(None),
            "held",
        ),
        (SyncOutbox.status == "pending", "queued"),
        else_=SyncOutbox.status,
    )
    counts = {"held": 0, "queued": 0, "acknowledged": 0, "quarantined_conflict": 0, "failed": 0}
    counts |= {name: n for name, n in db.execute(select(state, func.count()).group_by(state))}
    halted = db.scalars(
        select(SyncOutbox)
        .where(SyncOutbox.status.in_(("quarantined_conflict", "failed")))
        .order_by(SyncOutbox.last_attempt_at.desc())
        .limit(ATTENTION_LIMIT)
    ).all()
    return {
        "counts": counts,
        "last_acknowledged_at": db.scalar(select(func.max(SyncOutbox.acknowledged_at))),
        "next_attempt_at": db.scalar(
            select(func.min(SyncOutbox.next_attempt_at)).where(SyncOutbox.status == "pending")
        ),
        "attention": [
            {
                "idempotency_key": row.idempotency_key,
                "image_pair_id": row.image_pair_id,
                "status": row.status,
                "retry_count": row.retry_count,
                "last_error": row.last_error,
                "server_response": row.server_response,
                "last_attempt_at": row.last_attempt_at,
            }
            for row in halted
        ],
    }
