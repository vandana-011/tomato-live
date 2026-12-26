from datetime import timedelta

from sqlalchemy import delete

from app.database import SessionLocal, utcnow
from app.models import RiderLocation
from app.services import dispatch_service
from app.workers.celery_app import celery


@celery.task(name="dispatch_order", autoretry_for=(Exception,), retry_backoff=True,
             max_retries=3)
def dispatch_order(order_id: str):
    with SessionLocal() as db:
        dispatch_service.dispatch_order(db, order_id)


@celery.task(name="sweep")
def sweep():
    with SessionLocal() as db:
        dispatch_service.sweep(db)


@celery.task(name="purge_locations")
def purge_locations():
    with SessionLocal() as db:
        db.execute(delete(RiderLocation).where(
            RiderLocation.recorded_at < utcnow() - timedelta(hours=24)))
        db.commit()
