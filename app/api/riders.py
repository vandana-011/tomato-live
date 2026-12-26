from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.core import rate_limit
from app.core.permissions import require, require_self
from app.database import get_db
from app.models import User
from app.schemas import LocationIn, OffersOut
from app.services import dispatch_service, location_service

router = APIRouter(prefix="/api/riders", tags=["riders"])
rider_or_admin = require("RIDER", "ADMIN")


@router.post("/{rider_id}/location")
def location(rider_id: str, data: LocationIn, user: User = Depends(require("RIDER")),
             db: Session = Depends(get_db)):
    require_self(rider_id, user)
    rate_limit.hit("location", rider_id, settings.rate_location_per_min)
    location_service.record(db, rider_id, data)
    return {"ok": True}


@router.get("/{rider_id}/offers", response_model=OffersOut)
def offers(rider_id: str, user: User = Depends(rider_or_admin), db: Session = Depends(get_db)):
    require_self(rider_id, user)
    return {"offers": [{"offer_id": o.id, "order_id": o.order_id, "expires_at": o.expires_at,
                        "distance_km": o.distance_km}
                       for o in dispatch_service.pending_offers(db, rider_id)]}


@router.post("/{rider_id}/offers/{offer_id}/accept")
def accept(rider_id: str, offer_id: str, user: User = Depends(require("RIDER")),
           db: Session = Depends(get_db)):
    require_self(rider_id, user)
    order_id = dispatch_service.accept_offer(db, rider_id, offer_id)
    return {"offer_id": offer_id, "order_id": order_id, "status": "ACCEPTED"}


@router.post("/{rider_id}/offers/{offer_id}/reject")
def reject(rider_id: str, offer_id: str, user: User = Depends(require("RIDER")),
           db: Session = Depends(get_db)):
    require_self(rider_id, user)
    dispatch_service.reject_offer(db, rider_id, offer_id)
    return {"offer_id": offer_id, "status": "REJECTED"}
