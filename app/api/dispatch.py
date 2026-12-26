from fastapi import APIRouter, Depends
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.permissions import require
from app.database import get_db
from app.models import DispatchOffer, User
from app.services import dispatch_service
from app.workers.celery_app import enqueue

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/dispatch/stats")
def stats(_: User = Depends(require("ADMIN")), db: Session = Depends(get_db)):
    return dispatch_service.stats(db)


@router.post("/orders/{order_id}/redispatch", status_code=202)
def redispatch(order_id: str, _: User = Depends(require("ADMIN")), db: Session = Depends(get_db)):
    """Let riders who already declined or timed out be asked again."""
    db.execute(update(DispatchOffer).where(
        DispatchOffer.order_id == order_id, DispatchOffer.status.in_(["EXPIRED", "REJECTED"]))
        .values(status="RESET"))
    db.commit()
    enqueue("dispatch_order", order_id)
    return {"queued": True}
