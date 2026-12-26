"""Redis-backed queue. acks_late means a task is redelivered if a worker dies mid-task."""
import logging

from celery import Celery

from app.config import settings

celery = Celery("tomato", broker=settings.redis_url,
                include=["app.workers.dispatch_worker", "app.workers.offer_expiry_worker"])
celery.conf.update(
    task_acks_late=True, task_ignore_result=True, worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 3},
    beat_schedule={
        "sweep": {"task": "sweep", "schedule": 3.0, "options": {"expires": 3}},
        "purge-history": {"task": "purge_locations", "schedule": 3600.0},
    })


def enqueue(task: str, *args, **options) -> None:
    """Never fail the HTTP request if the queue is down: the sweeper recovers the work."""
    try:
        celery.send_task(task, args=list(args), retry=False, **options)
    except Exception:
        logging.getLogger("tomato").exception("could not enqueue %s", task)
