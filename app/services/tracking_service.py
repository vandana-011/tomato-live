"""Build one snapshot per change and fan it out through Redis Pub/Sub.
Call publish() only AFTER the database commit, so clients never see rolled-back data."""
import json
import logging

from sqlalchemy.orm import Session

from app.core import rules
from app.database import SessionLocal, utcnow
from app.integrations.redis_client import r
from app.models import Order, Rider, TrackingEvent
from app.services.eta_service import eta_minutes


def channel(order_id: str) -> str:
    return f"order:{order_id}"


def snapshot(db: Session, order: Order, kind: str = "snapshot") -> dict:
    rider = None
    if order.rider_id and order.status not in rules.TERMINAL:
        row = db.get(Rider, order.rider_id)
        rider = {"id": row.id, "latitude": row.latitude, "longitude": row.longitude}
    return {"type": kind, "order_id": order.id, "status": order.status, "rider": rider,
            "eta_minutes": eta_minutes(db, order), "updated_at": utcnow().isoformat()}


def publish(order_id: str, kind: str) -> None:
    try:
        with SessionLocal() as db:
            order = db.get(Order, order_id)
            data = snapshot(db, order, kind)
            if kind != "location":  # positions are already kept in rider_locations
                db.add(TrackingEvent(order_id=order_id, type=kind, payload=data))
                db.commit()
        r.publish(channel(order_id), json.dumps(data))
    except Exception:  # the business change is already saved; never fail it here
        logging.getLogger("tomato").exception("could not publish %s for %s", kind, order_id)
