from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.validators import money
from app.models import Payment, PaymentWebhookEvent
from app.schemas import WebhookIn
from app.services import order_service, tracking_service


def process(db: Session, event: WebhookIn) -> dict:
    """Runs only after the signature was verified. One transaction, one effect per event."""
    order = order_service.lock_order(db, event.data.order_id)
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    result = {"received": True, "duplicate": False, "order_id": order.id}
    if db.get(PaymentWebhookEvent, event.id):
        status = order.status
        db.rollback()
        return {**result, "duplicate": True, "status": status}
    succeeded = event.type == "payment.succeeded"
    if succeeded and money(event.data.amount) != order.total:
        raise AppError(400, "AMOUNT_MISMATCH", "Amount does not match the order total")
    db.add(PaymentWebhookEvent(event_id=event.id, type=event.type, order_id=order.id))
    try:
        db.flush()
    except IntegrityError:  # same event id arriving at the same moment
        db.rollback()
        return {**result, "duplicate": True}
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id))
    accepted = False
    if payment is None:
        payment = Payment(order_id=order.id, amount=money(event.data.amount), status="FAILED")
        db.add(payment)
    if succeeded and payment.status != "SUCCEEDED":
        payment.amount = money(event.data.amount)
        if order.status == "PLACED":
            payment.status, accepted = "SUCCEEDED", True
            order_service.mark_paid(db, order)
        elif order.status == "CANCELLED":
            payment.status = "REFUND_PENDING"
    result["status"] = order.status
    db.commit()
    if accepted:
        tracking_service.publish(order.id, "status")
    return result
