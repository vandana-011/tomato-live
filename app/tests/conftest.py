"""Integration tests need a real PostgreSQL and Redis:
TEST_DATABASE_URL=... TEST_REDIS_URL=... pytest      (both are WIPED by the tests)"""
import hashlib
import hmac
import json
import os
import time
import uuid

import pytest

if not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")):
    pytest.exit("Set TEST_DATABASE_URL and TEST_REDIS_URL", returncode=1)

os.environ.update(
    DATABASE_URL=os.environ["TEST_DATABASE_URL"], REDIS_URL=os.environ["TEST_REDIS_URL"],
    JWT_SECRET="test-secret-that-is-at-least-32-bytes-long",
    PAYMENT_WEBHOOK_SECRET="whsec_aiopen_r2_test", ENABLE_EVAL_ENDPOINTS="true",
    RATE_LOGIN_PER_MIN="1000", AI_API_KEY="", AI_MODEL="")

from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.integrations.redis_client import r  # noqa: E402
from app.main import app  # noqa: E402
from app.services import dispatch_service, order_service  # noqa: E402

CENTRE = (13.0827, 80.2707)


class World:
    def __init__(self, client):
        self.client = client
        self.queued = []

    @staticmethod
    def auth(actor):
        return {"Authorization": f"Bearer {actor['token']}"}

    def actors(self, riders=2, capacity=1, customers=2):
        res = self.client.post("/api/eval/actors", json={
            "riders": riders, "restaurants": 1, "customers": customers,
            "near": {"lat": CENTRE[0], "lng": CENTRE[1]}, "rider_capacity": capacity})
        assert res.status_code == 200, res.text
        return res.json()

    def order_body(self, actors):
        return {"restaurant_id": actors["restaurants"][0]["id"],
                "items": [{"name": "Dosa", "quantity": 2, "price": 125}],
                "delivery_address": "1 Test Street", "delivery_latitude": 13.09,
                "delivery_longitude": 80.28}

    def order(self, actors, key=None):
        return self.client.post("/api/orders", json=self.order_body(actors), headers={
            **self.auth(actors["customers"][0]), "Idempotency-Key": key or str(uuid.uuid4())})

    def webhook(self, order_id, amount=250, event_id=None, ts=None, secret=None):
        body = json.dumps({"id": event_id or str(uuid.uuid4()), "type": "payment.succeeded",
                           "data": {"order_id": order_id, "amount": amount}}).encode()
        ts = ts or int(time.time())
        key = (secret or "whsec_aiopen_r2_test").encode()
        sig = hmac.new(key, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        return self.client.post("/api/payments/webhook", content=body,
                                headers={"X-Signature": f"t={ts},v1={sig}"})

    def status(self, actor, order_id, status):
        return self.client.post(f"/api/orders/{order_id}/status", json={"status": status},
                                headers=self.auth(actor))

    def ready(self, actors):
        order_id = self.order(actors).json()["id"]
        assert self.webhook(order_id).status_code == 200
        assert self.status(actors["restaurants"][0], order_id, "READY").status_code == 200
        return order_id

    def dispatch(self, order_id):
        with SessionLocal() as db:
            return dispatch_service.dispatch_order(db, order_id)

    def offers(self, rider):
        return self.client.get(f"/api/riders/{rider['id']}/offers",
                               headers=self.auth(rider)).json()["offers"]

    def accept(self, rider, offer_id):
        return self.client.post(f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
                                headers=self.auth(rider))


@pytest.fixture
def world(monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    r.flushdb()
    with TestClient(app) as client:
        w = World(client)
        record = lambda task, *args, **kw: w.queued.append((task, args, kw))
        monkeypatch.setattr(order_service, "enqueue", record)
        monkeypatch.setattr(dispatch_service, "enqueue", record)
        yield w
