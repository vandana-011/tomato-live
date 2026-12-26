from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.permissions import current_user, require
from app.database import get_db
from app.models import Order, Restaurant, User
from app.schemas import OrderOut
from app.services.order_service import to_out

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("")
def list_restaurants(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"id": x.id, "name": x.name, "latitude": x.latitude, "longitude": x.longitude}
            for x in db.scalars(select(Restaurant).limit(200))]


@router.get("/{restaurant_id}/orders", response_model=list[OrderOut])
def orders(restaurant_id: str, user: User = Depends(require("RESTAURANT", "ADMIN")),
           db: Session = Depends(get_db)):
    if user.role != "ADMIN" and user.id != restaurant_id:
        raise AppError(403, "FORBIDDEN", "These are not your orders")
    rows = db.scalars(select(Order).where(Order.restaurant_id == restaurant_id)
                      .order_by(Order.created_at.desc()).limit(200))
    return [to_out(o) for o in rows]
