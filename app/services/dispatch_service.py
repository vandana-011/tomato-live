"""Offers, acceptance, expiry. Lock order everywhere: order row, then rider row.

A PENDING offer reserves one capacity slot, so a rider is never offered more than they
can carry. All decisions that change data happen while holding row locks."""
import json
import logging
from datetime import timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import rules
from app.core.claim_sql import claim
from app.core.exceptions import AppError
from app.database import utcnow
from app.integrations.redis_client import r
from app.models import DispatchOffer, Order, Restaurant, Rider
from app.services import location_service, tracking_service
from app.services.order_service import lock_order
from app.workers.celery_app import enqueue

log = logging.getLogger("tomato")


def _stop(order: Order, res: Restaurant) -> dict:
    return {"pickup": (res.latitude, res.longitude),
            "dropoff": (order.delivery_latitude, order.delivery_longitude)}


def _eligible(db: Session, order: Order, res: Restaurant, near: list) -> list[dict]:
    """Keep online riders with a free slot whose current trip fits this order."""
    ids = [rider_id for rider_id, _ in near]
    if not ids:
        return []
    riders = {x.id: x for x in db.scalars(select(Rider).where(
        Rider.id.in_(ids), Rider.last_seen >= location_service.online_cutoff())
        .execution_options(populate_existing=True))}
    pending = db.execute(
        select(DispatchOffer.rider_id, Order, Restaurant)
        .join(Order, Order.id == DispatchOffer.order_id)
        .join(Restaurant, Restaurant.id == Order.restaurant_id)
        .where(DispatchOffer.rider_id.in_(ids), DispatchOffer.status == "PENDING",
               DispatchOffer.expires_at > utcnow())).all()
    held = db.execute(
        select(Order.rider_id, Order, Restaurant)
        .join(Restaurant, Restaurant.id == Order.restaurant_id)
        .where(Order.rider_id.in_(ids), Order.status.in_(["READY", "PICKED_UP"]))).all()
    result = []
    for rider_id, km in near:
        rider = riders.get(rider_id)
        if rider is None:
            continue
        offers = [(o, x) for rid, o, x in pending if rid == rider_id]
        trips = [(o, x) for rid, o, x in held if rid == rider_id]
        if rider.active_load + len(offers) >= rider.capacity:
            continue
        others = offers + trips
        if others:  # batching: only before leaving, and only for similar routes
            if any(o.status == "PICKED_UP" for o, _ in others):
                continue
            if not rules.compatible(_stop(order, res), [_stop(o, x) for o, x in others],
                                    settings.batch_max_pickup_km, settings.batch_max_dropoff_km):
                continue
        result.append({"id": rider_id, "km": km, "batching": bool(others)})
    return result


def _surging(db: Session, res: Restaurant, free_riders: int) -> bool:
    points = db.execute(
        select(Restaurant.latitude, Restaurant.longitude)
        .join(Order, Order.restaurant_id == Restaurant.id)
        .where(Order.status == "READY", Order.rider_id.is_(None))).all()
    waiting = sum(rules.haversine_km((res.latitude, res.longitude), (a, b))
                  <= settings.search_radius_km for a, b in points)
    return rules.surge_ratio(waiting, free_riders) > 1


def dispatch_order(db: Session, order_id: str) -> str | None:
    """Create the next offer for a READY order. Safe to run many times in parallel."""
    skip: set[str] = set()
    for _ in range(5):
        order = lock_order(db, order_id)
        if order is None or order.status != "READY" or order.rider_id:
            db.rollback()
            return None
        now = utcnow()
        db.execute(update(DispatchOffer).where(
            DispatchOffer.order_id == order_id, DispatchOffer.status == "PENDING",
            DispatchOffer.expires_at <= now).values(status="EXPIRED", responded_at=now))
        offers = db.execute(select(DispatchOffer.rider_id, DispatchOffer.status)
                            .where(DispatchOffer.order_id == order_id)).all()
        if any(status == "PENDING" for _, status in offers):
            db.commit()
            return None
        tried = {rid for rid, status in offers if status in ("EXPIRED", "REJECTED")} | skip
        res = db.get(Restaurant, order.restaurant_id)
        near = [x for x in location_service.nearby(res.latitude, res.longitude,
                                                   settings.search_radius_km) if x[0] not in tried]
        candidates = _eligible(db, order, res, near)
        if not candidates:
            db.commit()  # stays READY; the sweeper tries again later
            return None
        if _surging(db, res, len(candidates)):
            # busy period: a compatible batch counts as 1 km closer
            candidates.sort(key=lambda c: c["km"] - (1.0 if c["batching"] else 0.0))
        chosen = candidates[0]
        db.execute(select(Rider.id).where(Rider.id == chosen["id"]).with_for_update())
        if not _eligible(db, order, res, [(chosen["id"], chosen["km"])]):
            db.rollback()  # another worker took the slot first
            skip.add(chosen["id"])
            continue
        offer = DispatchOffer(
            order_id=order_id, rider_id=chosen["id"], distance_km=round(chosen["km"], 3),
            expires_at=utcnow() + timedelta(seconds=settings.offer_timeout_seconds))
        db.add(offer)
        try:
            db.commit()
        except IntegrityError:  # the unique index refused a second pending offer
            db.rollback()
            return None
        enqueue("expire_offer", offer.id, countdown=settings.offer_timeout_seconds + 0.5)
        try:
            r.publish(f"rider:{offer.rider_id}",
                      json.dumps({"offer_id": offer.id, "order_id": order_id}))
        except Exception:
            log.warning("rider notification failed; rider can still poll offers")
        return offer.id
    return None


def _own_offer(db: Session, rider_id: str, offer_id: str) -> DispatchOffer:
    offer = db.get(DispatchOffer, offer_id)
    if offer is None or offer.rider_id != rider_id:
        raise AppError(404, "OFFER_NOT_FOUND", "Offer not found")
    return offer


def accept_offer(db: Session, rider_id: str, offer_id: str) -> str:
    order_id = _own_offer(db, rider_id, offer_id).order_id
    order = lock_order(db, order_id)
    db.execute(select(Rider.id).where(Rider.id == rider_id).with_for_update())
    now = utcnow()  # read the clock AFTER waiting for locks
    failure = claim(lambda sql, p: db.execute(text(sql), p).rowcount,
                    order_id=order.id, rider_id=rider_id, offer_id=offer_id, now=now)
    if failure:
        db.rollback()
        expires = _own_offer(db, rider_id, offer_id).expires_at
        if expires <= now:
            raise AppError(410, "OFFER_EXPIRED", "The offer expired")
        raise AppError(409, failure, "The offer can no longer be accepted")
    db.commit()
    tracking_service.publish(order_id, "assignment")
    return order_id


def reject_offer(db: Session, rider_id: str, offer_id: str) -> None:
    order_id = _own_offer(db, rider_id, offer_id).order_id
    lock_order(db, order_id)
    changed = db.execute(update(DispatchOffer).where(
        DispatchOffer.id == offer_id, DispatchOffer.status == "PENDING")
        .values(status="REJECTED", responded_at=utcnow())).rowcount
    db.commit()
    if not changed:
        raise AppError(409, "OFFER_NOT_ACTIVE", "The offer is not active")
    enqueue("dispatch_order", order_id)


def expire_offer(db: Session, offer_id: str) -> bool:
    offer = db.get(DispatchOffer, offer_id)
    if offer is None:
        return False
    order_id = offer.order_id
    lock_order(db, order_id)
    now = utcnow()
    changed = db.execute(update(DispatchOffer).where(
        DispatchOffer.id == offer_id, DispatchOffer.status == "PENDING",
        DispatchOffer.expires_at <= now).values(status="EXPIRED", responded_at=now)).rowcount
    db.commit()
    if changed:
        enqueue("dispatch_order", order_id)
    return bool(changed)


def pending_offers(db: Session, rider_id: str) -> list[DispatchOffer]:
    return list(db.scalars(select(DispatchOffer).where(
        DispatchOffer.rider_id == rider_id, DispatchOffer.status == "PENDING",
        DispatchOffer.expires_at > utcnow()).order_by(DispatchOffer.created_at)))


def sweep(db: Session) -> None:
    """Safety net run every few seconds: nothing is lost if a queue message is lost."""
    location_service.mark_offline(db)
    for offer_id in db.scalars(select(DispatchOffer.id).where(
            DispatchOffer.status == "PENDING", DispatchOffer.expires_at <= utcnow())).all():
        expire_offer(db, offer_id)
    live = select(DispatchOffer.order_id).where(DispatchOffer.status == "PENDING")
    for order_id in db.scalars(select(Order.id).where(
            Order.status == "READY", Order.rider_id.is_(None), Order.id.not_in(live))
            .order_by(Order.created_at).limit(500)).all():
        enqueue("dispatch_order", order_id, expires=10)


def stats(db: Session) -> dict:
    def grouped(column):
        return dict(db.execute(select(column, func.count()).group_by(column)).all())
    return {"orders": grouped(Order.status), "offers": grouped(DispatchOffer.status),
            "riders_online": db.scalar(select(func.count()).select_from(Rider).where(
                Rider.last_seen >= location_service.online_cutoff()))}
