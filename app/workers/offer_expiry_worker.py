from app.database import SessionLocal
from app.services import dispatch_service
from app.workers.celery_app import celery


@celery.task(name="expire_offer", autoretry_for=(Exception,), retry_backoff=True,
             max_retries=3)
def expire_offer(offer_id: str):
    with SessionLocal() as db:
        dispatch_service.expire_offer(db, offer_id)
