"""Test hook for the automated evaluator. Creates REAL rows and REAL tokens.
It is open to anyone while ENABLE_EVAL_ENDPOINTS=true, so turn it off outside evaluation."""
import logging
import random
import secrets

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import AppError
from app.core.security import create_token, hash_password
from app.database import get_db, utcnow
from app.models import Restaurant, Rider, User, new_id
from app.schemas import ActorsIn
from app.services import location_service

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/actors")
def actors(data: ActorsIn, db: Session = Depends(get_db)):
    if not settings.enable_eval_endpoints:
        raise AppError(404, "NOT_FOUND", "Not found")
    password = hash_password(secrets.token_urlsafe(24))  # hashed once: bcrypt is slow

    def users(role, n):
        rows = [User(id=new_id(), name=f"eval {role.lower()}", role=role, password_hash=password,
                     email=f"eval-{secrets.token_hex(12)}@example.com") for _ in range(n)]
        db.add_all(rows)
        db.flush()
        return rows

    def around():  # within about 500 m of the requested point
        return (max(-90, min(90, data.near.lat + random.uniform(-0.0045, 0.0045))),
                max(-180, min(180, data.near.lng + random.uniform(-0.0045, 0.0045))))

    riders, positions, now = users("RIDER", data.riders), {}, utcnow()
    for u in riders:
        lat, lng = positions[u.id] = around()
        # location_at stays empty so the rider's first real ping is always accepted
        db.add(Rider(id=u.id, capacity=data.rider_capacity, latitude=lat, longitude=lng,
                     last_seen=now, is_online=True))
    restaurants = users("RESTAURANT", data.restaurants)
    for u in restaurants:
        lat, lng = around()
        db.add(Restaurant(id=u.id, name="Eval Kitchen", latitude=lat, longitude=lng,
                          prep_minutes=settings.default_prep_minutes))
    customers = users("CUSTOMER", data.customers)
    db.commit()
    for rider_id, (lat, lng) in positions.items():
        try:
            location_service.index(rider_id, lat, lng)
        except Exception:
            logging.getLogger("tomato").exception("geo index failed")

    def out(u):
        return {"id": u.id, "token": create_token(u.id, u.role)}

    return {"riders": [{**out(u), "capacity": data.rider_capacity} for u in riders],
            "restaurants": [out(u) for u in restaurants],
            "customers": [out(u) for u in customers]}