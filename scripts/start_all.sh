#!/bin/bash
# API + worker + scheduler in ONE container, for hosts without a free worker service.
set -e
alembic upgrade head
python -m scripts.seed_data
celery -A app.workers.celery_app:celery worker -B --pool=threads --concurrency=4 \
  --schedule=/tmp/celerybeat-schedule --loglevel=WARNING &
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*' &
wait -n   # if either process dies, stop so the host restarts the container
exit 1
