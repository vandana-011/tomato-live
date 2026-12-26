"""Server-Sent Events. One database read when the client connects; after that every event
arrives ready-made from Redis, so 1000 watchers cause no extra queries."""
import json
import time

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.core import rules
from app.core.exceptions import AppError
from app.core.permissions import require
from app.database import SessionLocal
from app.integrations.redis_client import async_client
from app.models import Order, User
from app.services import tracking_service

router = APIRouter(prefix="/api/orders", tags=["tracking"])
HEARTBEAT_SECONDS = 15


def _check(order_id: str, user: User) -> None:
    with SessionLocal() as db:
        order = db.get(Order, order_id)
        if order is None:
            raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
        if user.role != "ADMIN" and order.customer_id != user.id:
            raise AppError(403, "FORBIDDEN", "This is not your order")


def _snapshot(order_id: str) -> dict:
    with SessionLocal() as db:
        return tracking_service.snapshot(db, db.get(Order, order_id))


def _sse(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


@router.get("/{order_id}/track", response_class=StreamingResponse, responses={200: {
    "description": "SSE stream of `tracking` and `heartbeat` events. data = {type, order_id, "
                   "status, rider{id,latitude,longitude}|null, eta_minutes, updated_at}",
    "content": {"text/event-stream": {"schema": {"type": "string"}}}}})
async def track(order_id: str, request: Request, user: User = Depends(require("CUSTOMER", "ADMIN"))):
    await run_in_threadpool(_check, order_id, user)

    async def stream():
        client = async_client()
        pubsub = client.pubsub()
        try:
            # subscribe BEFORE reading the snapshot so no change can slip between them
            await pubsub.subscribe(tracking_service.channel(order_id))
            first = await run_in_threadpool(_snapshot, order_id)
            yield _sse("tracking", json.dumps(first))
            if first["status"] in rules.TERMINAL:
                return
            last = time.monotonic()
            while not await request.is_disconnected():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg:
                    yield _sse("tracking", msg["data"])
                    if json.loads(msg["data"])["status"] in rules.TERMINAL:
                        return
                if time.monotonic() - last >= HEARTBEAT_SECONDS:
                    yield _sse("heartbeat", "{}")
                    last = time.monotonic()
        finally:
            await pubsub.aclose()
            await client.aclose()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
