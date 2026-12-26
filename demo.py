import hashlib, hmac, json, time, uuid
from datetime import datetime, timezone
import httpx

api = httpx.Client(base_url="https://tomato-live-zmex.onrender.com", timeout=90)

def show(step, res):
    print(f"\n== {step}: {res.status_code}\n{res.text[:400]}")
    res.raise_for_status()
    return res.json()

def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}

actors = show("create actors", api.post("/api/eval/actors", json={
    "riders": 2, "restaurants": 1, "customers": 1,
    "near": {"lat": 13.0827, "lng": 80.2707}, "rider_capacity": 2}))
customer, restaurant = actors["customers"][0], actors["restaurants"][0]

order = show("place order", api.post("/api/orders",
    headers={**auth(customer), "Idempotency-Key": str(uuid.uuid4())},
    json={"restaurant_id": restaurant["id"],
          "items": [{"name": "Dosa", "quantity": 2, "price": 125}],
          "delivery_address": "Anna Salai",
          "delivery_latitude": 13.09, "delivery_longitude": 80.28}))
oid = order["id"]

body = json.dumps({"id": str(uuid.uuid4()), "type": "payment.succeeded",
                   "data": {"order_id": oid, "amount": 250}}).encode()
ts = int(time.time())
sig = hmac.new(b"whsec_aiopen_r2_test", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
show("payment", api.post("/api/payments/webhook", content=body,
                         headers={"X-Signature": f"t={ts},v1={sig}"}))

def set_status(actor, status):
    show(status, api.post(f"/api/orders/{oid}/status", headers=auth(actor), json={"status": status}))

set_status(restaurant, "READY")

def find_offer():
    for _ in range(30):
        for rider in actors["riders"]:
            res = api.get(f"/api/riders/{rider['id']}/offers", headers=auth(rider))
            for offer in res.json()["offers"]:
                if offer["order_id"] == oid:
                    return rider, offer["offer_id"]
        time.sleep(1)
    raise SystemExit("No offer arrived. Is the worker running?")

rider, offer_id = find_offer()
show("accept", api.post(f"/api/riders/{rider['id']}/offers/{offer_id}/accept", headers=auth(rider)))
show("location", api.post(f"/api/riders/{rider['id']}/location", headers=auth(rider), json={
    "latitude": 13.085, "longitude": 80.273,
    "timestamp": datetime.now(timezone.utc).isoformat()}))

with api.stream("GET", f"/api/orders/{oid}/track", headers=auth(customer)) as res:
    for line in res.iter_lines():
        if line.startswith("data:"):
            print("\n== live tracking\n" + line)
            break

show("ask support", api.post("/api/support/ask", headers=auth(customer),
                             json={"question": "Where is my order?", "order_id": oid}))
set_status(rider, "PICKED_UP")
set_status(rider, "DELIVERED")
print("\nFull order flow finished.")