from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core import rate_limit
from app.core.exceptions import AppError
from app.core.permissions import can_view_order, current_user, require
from app.database import get_db
from app.models import Order, User
from app.schemas import OrderIn, OrderOut, StatusIn
from app.services import order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", response_model=OrderOut, status_code=201)
def create(data: OrderIn, response: Response,
           idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
           user: User = Depends(require("CUSTOMER")), db: Session = Depends(get_db)):
    if not idempotency_key or len(idempotency_key) > 200:
        raise AppError(400, "IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header")
    rate_limit.hit("order", user.id, settings.rate_order_per_min)
    order, replay = order_service.create_order(db, user.id, data, idempotency_key)
    if replay:
        response.headers["Idempotent-Replay"] = "true"
    return order_service.to_out(order)


@router.get("", response_model=list[OrderOut])
def my_orders(user: User = Depends(require("CUSTOMER")), db: Session = Depends(get_db)):
    rows = db.scalars(select(Order).where(Order.customer_id == user.id)
                      .order_by(Order.created_at.desc()).limit(100))
    return [order_service.to_out(o) for o in rows]


@router.get("/{order_id}", response_model=OrderOut)
def get_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    if not can_view_order(user, order):
        raise AppError(403, "FORBIDDEN", "This is not your order")
    return order_service.to_out(order)


@router.post("/{order_id}/status", response_model=OrderOut)
def set_status(order_id: str, data: StatusIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    return order_service.to_out(order_service.change_status(db, user, order_id, data.status))
