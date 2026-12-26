import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core import rules
from app.database import utcnow
from app.models import Order, Restaurant, Rider


def drive_minutes(a, b) -> float:
    return rules.travel_minutes(rules.haversine_km(a, b), settings.avg_speed_kmph,
                                settings.road_factor)


def eta_minutes(db: Session, order: Order) -> int | None:
    if order.status in rules.TERMINAL:
        return None
    restaurant = db.get(Restaurant, order.restaurant_id)
    pickup = (restaurant.latitude, restaurant.longitude)
    drop = (order.delivery_latitude, order.delivery_longitude)
    rider = db.get(Rider, order.rider_id) if order.rider_id else None

    if rider and rider.latitude is not None:
        # follow the rider's whole batch route up to this order's drop-off
        batch = db.scalars(select(Order).where(
            Order.rider_id == rider.id, Order.status.in_(["READY", "PICKED_UP"]))).all()
        stops = []
        for o in batch:
            res = db.get(Restaurant, o.restaurant_id)
            stops.append({"id": o.id, "pickup": (res.latitude, res.longitude),
                          "dropoff": (o.delivery_latitude, o.delivery_longitude),
                          "picked_up": o.status == "PICKED_UP"})
        start = (rider.latitude, rider.longitude)
        km = rules.route_km_until_dropoff(start, rules.plan_route(start, stops), order.id)
        return math.ceil(rules.travel_minutes(km, settings.avg_speed_kmph, settings.road_factor))

    prep_left = 0.0
    if order.status == "PLACED":
        prep_left = restaurant.prep_minutes
    elif order.status == "ACCEPTED":
        waited = (utcnow() - order.status_changed_at).total_seconds() / 60
        prep_left = max(restaurant.prep_minutes - waited, 0)
    return math.ceil(prep_left + drive_minutes(pickup, drop))
