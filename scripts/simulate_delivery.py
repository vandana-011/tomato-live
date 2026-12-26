"""Drives the real HTTP API with many riders and orders, then reports.
python scripts/simulate_delivery.py --url http://localhost:8000 --riders 100 --orders 200"""
import argparse
import asyncio
import hashlib
import hmac
import json
import math
import os
import random
import statistics
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone

import httpx

CENTRE = (13.0827, 80.2707)
SECRET = os.getenv("PAYMENT_WEBHOOK_SECRET", "whsec_aiopen_r2_test")


def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}


def near(point, deg):
    return (point[0] + random.uniform(-deg, deg), point[1] + random.uniform(-deg, deg))


def step_towards(pos, target, km):
    dist = math.dist(pos, target) * 111
    if dist <= km:
        return target
    f = km / dist
    return (pos[0] + (target[0] - pos[0]) * f, pos[1] + (target[1] - pos[1]) * f)


class Sim:
    def __init__(self, client, args):
        self.http, self.args = client, args
        self.orders = {}                    # order_id -> info
        self.winners = defaultdict(set)     # order_id -> riders whose accept succeeded
        self.held = defaultdict(set)        # rider_id -> orders being carried
        self.counts = Counter()
        self.latency, self.etas = [], []
        self.done = asyncio.Event()

    async def call(self, method, path, **kw):
        try:
            res = await self.http.request(method, path, **kw)
        except httpx.HTTPError:
            self.counts["network_errors"] += 1
            return None
        if res.status_code >= 500 or res.status_code == 429:
            self.counts[f"http_{res.status_code}"] += 1
        return res

    async def place(self, customer, restaurant, gate):
        async with gate:
            drop = near(CENTRE, 0.012)
            res = await self.call("POST", "/api/orders", headers={
                **auth(customer), "Idempotency-Key": str(uuid.uuid4())}, json={
                "restaurant_id": restaurant["id"], "items": [{"name": "Meal", "quantity": 1,
                                                              "price": 250}],
                "delivery_address": "Simulated address", "delivery_latitude": drop[0],
                "delivery_longitude": drop[1]})
            if not res or res.status_code != 201:
                return
            oid = res.json()["id"]
            body = json.dumps({"id": f"evt_{uuid.uuid4()}", "type": "payment.succeeded",
                               "data": {"order_id": oid, "amount": 250}}).encode()
            ts = int(time.time())
            sig = hmac.new(SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
            await self.call("POST", "/api/payments/webhook", content=body, headers={
                "X-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"})
            self.orders[oid] = {"customer": customer, "restaurant": restaurant, "drop": drop,
                                "ready": time.monotonic(), "delivered": False}
            res = await self.call("POST", f"/api/orders/{oid}/status", headers=auth(restaurant),
                                  json={"status": "READY"})
            if not res or res.status_code != 200:
                del self.orders[oid]

    async def sample_eta(self, oid):
        try:
            async with self.http.stream("GET", f"/api/orders/{oid}/track",
                                        headers=auth(self.orders[oid]["customer"])) as res:
                async for line in res.aiter_lines():
                    if line.startswith("data:"):
                        eta = json.loads(line[5:]).get("eta_minutes")
                        if eta is not None:
                            self.etas.append(eta)
                        return
        except httpx.HTTPError:
            self.counts["network_errors"] += 1

    async def rider(self, rider):
        rid, base = rider["id"], f"/api/riders/{rider['id']}"
        pos, seen, picked, next_ping = near(CENTRE, 0.008), set(), set(), 0.0
        await asyncio.sleep(random.random() * 2)
        while not self.done.is_set():
            mine = sorted(o for o in self.held[rid] if o in self.orders)
            if time.monotonic() >= next_ping:
                next_ping = time.monotonic() + 5
                if mine:
                    waiting = [o for o in mine if o not in picked]
                    target = (self.orders[waiting[0]]["restaurant"]["at"] if waiting
                              else self.orders[mine[0]]["drop"])
                    pos = step_towards(pos, target, 0.8)
                await self.call("POST", f"{base}/location", headers=auth(rider), json={
                    "latitude": pos[0], "longitude": pos[1],
                    "timestamp": datetime.now(timezone.utc).isoformat()})
                await self.progress(rider, pos, picked)
            res = await self.call("GET", f"{base}/offers", headers=auth(rider))
            for offer in res.json()["offers"] if res and res.status_code == 200 else []:
                if offer["offer_id"] in seen:
                    continue
                seen.add(offer["offer_id"])
                choice = random.random()
                if choice < 0.10:
                    self.counts["ignored"] += 1  # left to expire
                    continue
                url = f"{base}/offers/{offer['offer_id']}"
                if choice < 0.20:
                    await self.call("POST", f"{url}/reject", headers=auth(rider))
                    self.counts["rejected"] += 1
                    continue
                ok = await self.call("POST", f"{url}/accept", headers=auth(rider))
                if ok and ok.status_code == 200:
                    oid = offer["order_id"]
                    self.winners[oid].add(rid)
                    self.held[rid].add(oid)
                    if len(self.held[rid]) > rider["capacity"]:
                        self.counts["capacity_violations"] += 1
                    if oid in self.orders:
                        self.latency.append(time.monotonic() - self.orders[oid]["ready"])
                        await self.sample_eta(oid)
                    again = await self.call("POST", f"{url}/accept", headers=auth(rider))
                    if again and again.status_code == 200:
                        self.counts["duplicate_accepts"] += 1
            await asyncio.sleep(1.5)

    async def progress(self, rider, pos, picked):
        for oid in sorted(self.held[rider["id"]]):
            info = self.orders.get(oid)
            if not info:
                continue
            if oid not in picked and math.dist(pos, info["restaurant"]["at"]) * 111 < 0.2:
                status = "PICKED_UP"
            elif oid in picked and math.dist(pos, info["drop"]) * 111 < 0.2:
                status = "DELIVERED"
            else:
                continue
            res = await self.call("POST", f"/api/orders/{oid}/status", headers=auth(rider),
                                  json={"status": status})
            if res and res.status_code == 200:
                if status == "PICKED_UP":
                    picked.add(oid)
                else:
                    info["delivered"] = True
                    self.held[rider["id"]].discard(oid)

    async def run(self):
        a = self.args
        res = await self.http.post("/api/eval/actors", json={
            "riders": a.riders, "restaurants": 10, "customers": 20,
            "near": {"lat": CENTRE[0], "lng": CENTRE[1]}, "rider_capacity": 2})
        res.raise_for_status()
        actors = res.json()
        listing = (await self.http.get("/api/restaurants",
                                       headers=auth(actors["customers"][0]))).json()
        places = {x["id"]: (x["latitude"], x["longitude"]) for x in listing}
        for rest in actors["restaurants"]:
            rest["at"] = places.get(rest["id"], CENTRE)
        riders = [asyncio.create_task(self.rider(x)) for x in actors["riders"]]
        start = time.monotonic()
        gate = asyncio.Semaphore(20)
        await asyncio.gather(*[self.place(random.choice(actors["customers"]),
                                          random.choice(actors["restaurants"]), gate)
                               for _ in range(a.orders)])
        while time.monotonic() - start < a.duration:
            if self.orders and all(o["delivered"] for o in self.orders.values()):
                break
            await asyncio.sleep(2)
        self.done.set()
        await asyncio.gather(*riders)
        await self.report()

    async def report(self):
        assigned = mismatched = 0
        for oid, info in self.orders.items():  # check against what the server stored
            res = await self.call("GET", f"/api/orders/{oid}", headers=auth(info["customer"]))
            if res and res.status_code == 200 and res.json()["rider_id"]:
                assigned += 1
                if self.winners[oid] and res.json()["rider_id"] not in self.winners[oid]:
                    mismatched += 1
        doubles = sum(len(w) > 1 for w in self.winners.values()) + mismatched
        mean = lambda xs: round(statistics.mean(xs), 2) if xs else None
        print(json.dumps({
            "total_orders": len(self.orders), "assigned_orders": assigned,
            "unassigned_orders": len(self.orders) - assigned,
            "delivered_orders": sum(o["delivered"] for o in self.orders.values()),
            "double_assignments": doubles,
            "capacity_violations": self.counts["capacity_violations"],
            "avg_dispatch_seconds": mean(self.latency), "avg_eta_minutes": mean(self.etas),
            "other": self.counts}, indent=2))


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--riders", type=int, default=100)
    p.add_argument("--orders", type=int, default=200)
    p.add_argument("--duration", type=int, default=240, help="seconds")
    args = p.parse_args()
    limits = httpx.Limits(max_connections=60)
    async with httpx.AsyncClient(base_url=args.url, timeout=30, limits=limits) as client:
        await Sim(client, args).run()


if __name__ == "__main__":
    asyncio.run(main())
