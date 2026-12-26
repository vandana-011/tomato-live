import time

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.config import settings
from app.core import rules
from app.core.exceptions import AppError
from app.database import SessionLocal
from app.schemas import WebhookIn
from app.services import payment_service

router = APIRouter(prefix="/api/payments", tags=["payments"])


def _process(event: WebhookIn) -> dict:
    with SessionLocal() as db:
        return payment_service.process(db, event)


_BODY_DOC = {"requestBody": {"required": True, "content": {"application/json": {"schema": {
    "type": "object", "required": ["id", "type", "data"], "properties": {
        "id": {"type": "string"},
        "type": {"type": "string", "enum": ["payment.succeeded", "payment.failed"]},
        "data": {"type": "object", "required": ["order_id", "amount"], "properties": {
            "order_id": {"type": "string"}, "amount": {"type": "number"}}}}}}}}}


@router.post("/webhook", openapi_extra=_BODY_DOC)
async def webhook(request: Request, x_signature: str = Header("", alias="X-Signature")):
    raw = await request.body()  # exact bytes: never re-serialise before verifying
    if len(raw) > 65536:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "Body too large")
    problem = rules.verify_signature(settings.payment_webhook_secret, x_signature, raw,
                                     time.time(), settings.webhook_tolerance_seconds)
    if problem:
        raise AppError(401, problem, "Webhook signature rejected")
    try:
        event = WebhookIn.model_validate_json(raw)
    except ValidationError as e:
        raise RequestValidationError(e.errors())
    return await run_in_threadpool(_process, event)
