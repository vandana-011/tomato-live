import logging
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import AppError
from app.core.validators import device_time
from app.database import utcnow
from app.integrations.redis_client import GEO_KEY, r
from app.models import Order, Rider, RiderLocation
from app.schemas import LocationIn
from app.services import tracking_service

REDIS_MAX_LAT = 85.05  # Redis GEO cannot index the poles


def index(rider_id: str, lat: float, lng: float) -> None:
    if abs(lat) <= REDIS_MAX_LAT:
        r.geoadd(GEO_KEY, (lng, lat, rider_id))  # note: longitude first


def record(db: Session, rider_id: str, data: LocationIn) -> None:
    at = device_time(data.timestamp)
    rider = db.execute(select(Rider).where(Rider.id == rider_id).with_for_update()) \
        .scalar_one_or_none()
    if rider is None:
        raise AppError(404, "RIDER_NOT_FOUND", "Rider not found")
    newest = rider.location_at is None or at >= rider.location_at
    rider.last_seen, rider.is_online = utcnow(), True
    if newest:  # a delayed, older ping must not move the rider backwards
        rider.latitude, rider.longitude, rider.location_at = data.latitude, data.longitude, at
    db.add(RiderLocation(rider_id=rider_id, latitude=data.latitude, longitude=data.longitude,
                         heading=data.heading, speed=data.speed, recorded_at=at))
    db.commit()
    if not newest:
        return
    try:
        index(rider_id, data.latitude, data.longitude)
    except Exception:
        logging.getLogger("tomato").exception("geo index failed; next ping repairs it")
    for order_id in db.scalars(select(Order.id).where(
            Order.rider_id == rider_id, Order.status.in_(["READY", "PICKED_UP"]))).all():
        tracking_service.publish(order_id, "location")


def nearby(lat: float, lng: float, radius_km: float, count: int = 200) -> list[tuple[str, float]]:
    found = r.geosearch(GEO_KEY, longitude=lng, latitude=lat, radius=radius_km, unit="km",
                        sort="ASC", count=count, withdist=True)
    return [(member, float(dist)) for member, dist in found]


def online_cutoff():
    return utcnow() - timedelta(seconds=settings.rider_offline_seconds)


def mark_offline(db: Session) -> int:
    ids = db.scalars(update(Rider).where(Rider.is_online, Rider.last_seen < online_cutoff())
                     .values(is_online=False).returning(Rider.id)).all()
    db.commit()
    if ids:
        r.zrem(GEO_KEY, *ids)
    return len(ids)
