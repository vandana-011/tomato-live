import hashlib
import json
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import rules
from app.core.exceptions import AppError
from app.core.validators import money, number, order_total
from app.database import utcnow
from app.models import (DispatchOffer, Order, OrderIdempotencyKey, OrderItem,
                        OrderStatusHistory, Payment, Restaurant, Rider, User, new_id)
from app.schemas import OrderIn, OrderOut
from app.services import tracking_service
from app.services.eta_service import drive_minutes
from app.workers.celery_app import enqueue


def lock_order(db: Session, order_id: str) -> Order | None:
    """SELECT ... FOR UPDATE: other transactions wait until we commit or roll back."""
    return db.execute(select(Order).where(Order.id == order_id).with_for_update()
                      .execution_options(populate_existing=True)).scalar_one_or_none()


def set_status(db: Session, order: Order, new: str, actor_id: str | None) -> None:
    db.add(OrderStatusHistory(order_id=order.id, from_status=order.status, to_status=new,
                              actor_id=actor_id))
    order.status = new
    order.status_changed_at = utcnow()


def to_out(o: Order) -> OrderOut:
    return OrderOut(
        id=o.id, status=o.status, total=number(o.total), customer_id=o.customer_id,
        restaurant_id=o.restaurant_id, rider_id=o.rider_id,
        items=[{"name": i.name, "quantity": i.quantity,
                "price": None if i.price is None else float(i.price)} for i in o.items],
        delivery_address=o.delivery_address, delivery_latitude=o.delivery_latitude,
        delivery_longitude=o.delivery_longitude, created_at=o.created_at,
        updated_at=o.updated_at)


def _replay(db: Session, customer_id: str, key: str, digest: str) -> Order | None:
    row = db.scalar(select(OrderIdempotencyKey).where(
        OrderIdempotencyKey.customer_id == customer_id, OrderIdempotencyKey.key == key))
    if row is None:
        return None
    if row.request_hash != digest:
        raise AppError(422, "IDEMPOTENCY_KEY_REUSED", "Key was used with a different request")
    return db.get(Order, row.order_id)


def create_order(db: Session, customer_id: str, data: OrderIn, key: str) -> tuple[Order, bool]:
    digest = hashlib.sha256(json.dumps(data.model_dump(mode="json"),
                                       sort_keys=True).encode()).hexdigest()
    if existing := _replay(db, customer_id, key, digest):
        return existing, True
    if db.get(Restaurant, data.restaurant_id) is None:
        raise AppError(404, "RESTAURANT_NOT_FOUND", "Restaurant not found")
    total = order_total(data.items, data.total)
    order_id = new_id()
    db.add(OrderIdempotencyKey(customer_id=customer_id, key=key, request_hash=digest,
                               order_id=order_id))
    try:
        db.flush()  # a simultaneous request with the same key blocks here, then fails
    except IntegrityError:
        db.rollback()
        if existing := _replay(db, customer_id, key, digest):
            return existing, True
        raise
    order = Order(
        id=order_id, customer_id=customer_id, restaurant_id=data.restaurant_id, total=total,
        status="PLACED", delivery_address=data.delivery_address,
        delivery_latitude=data.delivery_latitude, delivery_longitude=data.delivery_longitude,
        items=[OrderItem(name=i.name, quantity=i.quantity,
                         price=None if i.price is None else money(i.price)) for i in data.items])
    db.add(order)
    db.flush()
    db.add(OrderStatusHistory(order_id=order_id, to_status="PLACED", actor_id=customer_id))
    db.commit()
    return order, False


def mark_paid(db: Session, order: Order) -> None:
    restaurant = db.get(Restaurant, order.restaurant_id)
    set_status(db, order, "ACCEPTED", None)
    minutes = restaurant.prep_minutes + drive_minutes(
        (restaurant.latitude, restaurant.longitude),
        (order.delivery_latitude, order.delivery_longitude))
    order.promised_at = utcnow() + timedelta(minutes=minutes + 10)  # 10 min for dispatch


def change_status(db: Session, user: User, order_id: str, new: str) -> Order:
    order = lock_order(db, order_id)
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    owner = {"CUSTOMER": order.customer_id, "RESTAURANT": order.restaurant_id,
             "RIDER": order.rider_id, "ADMIN": user.id}[user.role]
    if owner != user.id:
        raise AppError(403, "FORBIDDEN", "This is not your order")
    if not rules.can_transition(order.status, new):
        raise AppError(409, "ILLEGAL_TRANSITION", f"Cannot go from {order.status} to {new}")
    if new == "ACCEPTED":
        raise AppError(409, "PAYMENT_REQUIRED", "Only a verified payment accepts an order")
    if not rules.role_may_set(user.role, order.status, new):
        raise AppError(403, "FORBIDDEN", f"Your role cannot set {new}")
    if new == "PICKED_UP" and not order.rider_id:
        raise AppError(409, "NO_RIDER", "No rider is assigned yet")

    set_status(db, order, new, user.id)
    if new == "PICKED_UP":
        res = db.get(Restaurant, order.restaurant_id)
        order.expected_trip_minutes = drive_minutes(
            (res.latitude, res.longitude), (order.delivery_latitude, order.delivery_longitude))
    if new == "CANCELLED":
        db.execute(update(DispatchOffer).where(
            DispatchOffer.order_id == order.id, DispatchOffer.status == "PENDING")
            .values(status="CANCELLED"))
        db.execute(update(Payment).where(
            Payment.order_id == order.id, Payment.status == "SUCCEEDED")
            .values(status="REFUND_PENDING"))
    if new in rules.TERMINAL and order.rider_id:  # free the rider's slot exactly once
        db.execute(update(Rider).where(Rider.id == order.rider_id, Rider.active_load > 0)
                   .values(active_load=Rider.active_load - 1))
    db.commit()
    tracking_service.publish(order.id, "status")
    if new == "READY":
        enqueue("dispatch_order", order.id)  # the worker does the work, not this request
    return order
