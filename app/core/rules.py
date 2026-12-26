"""Pure business rules: standard library only, no database, no web framework.
Keeping them here makes them easy to read, test and explain."""
import hashlib
import hmac
import math
from itertools import permutations

# ---------- order state machine ----------
TRANSITIONS = {
    "PLACED": {"ACCEPTED", "CANCELLED"},
    "ACCEPTED": {"READY", "CANCELLED"},
    "READY": {"PICKED_UP", "CANCELLED"},
    "PICKED_UP": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}
TERMINAL = {"DELIVERED", "CANCELLED"}


def can_transition(current: str, new: str) -> bool:
    return new in TRANSITIONS.get(current, set())


def role_may_set(role: str, current: str, new: str) -> bool:
    """Who may request a transition. ACCEPTED is never set by hand: only payment does it."""
    if new == "ACCEPTED":
        return False
    if new == "READY":
        return role in {"RESTAURANT", "ADMIN"}
    if new in {"PICKED_UP", "DELIVERED"}:
        return role in {"RIDER", "ADMIN"}
    if new == "CANCELLED":
        if current == "READY":
            return role == "ADMIN"
        return role in {"CUSTOMER", "RESTAURANT", "ADMIN"}
    return False


# ---------- payment signature ----------
def sign_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    message = str(timestamp).encode() + b"." + raw_body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_signature(secret: str, header: str, raw_body: bytes, now: float,
                     tolerance: int = 300) -> str | None:
    """Return None when valid, otherwise a short error code."""
    try:
        parts = dict(p.strip().split("=", 1) for p in header.split(","))
        ts_text, given = parts["t"], parts["v1"]
        if not (ts_text.isascii() and ts_text.isdigit()):
            raise ValueError
        timestamp = int(ts_text)
    except (ValueError, KeyError, AttributeError):
        return "MALFORMED_SIGNATURE"
    message = ts_text.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), given.encode()):
        return "INVALID_SIGNATURE"
    if abs(now - timestamp) > tolerance:
        return "STALE_TIMESTAMP"
    return None


# ---------- geography, routes, ETA ----------
def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line distance between two (lat, lng) points on the Earth."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def travel_minutes(km: float, speed_kmph: float, road_factor: float) -> float:
    return km * road_factor / speed_kmph * 60


def plan_route(start: tuple[float, float], orders: list[dict]) -> list[tuple]:
    """Order the stops of a batch. Each order: {id, pickup, dropoff, picked_up}.
    A pickup must come before its own dropoff. Returns [(order_id, kind, point)]."""
    stops = []
    for o in orders:
        if not o["picked_up"]:
            stops.append((o["id"], "pickup", o["pickup"]))
        stops.append((o["id"], "dropoff", o["dropoff"]))

    def valid(route):
        dropped = set()
        for oid, kind, _ in route:
            if kind == "dropoff":
                dropped.add(oid)
            elif oid in dropped:
                return False
        return True

    def length(route):
        points = [start] + [s[2] for s in route]
        return sum(haversine_km(p, q) for p, q in zip(points, points[1:]))

    if len(stops) <= 6:  # up to 3 orders: trying every route is cheap
        return list(min((r for r in permutations(stops) if valid(r)), key=length, default=()))

    route, here, left = [], start, stops[:]
    while left:  # larger batches: always go to the nearest allowed stop
        waiting = {oid for oid, kind, _ in left if kind == "pickup"}
        allowed = [s for s in left if s[1] == "pickup" or s[0] not in waiting]
        nxt = min(allowed, key=lambda s: haversine_km(here, s[2]))
        route.append(nxt)
        left.remove(nxt)
        here = nxt[2]
    return route


def route_km_until_dropoff(start, route, order_id) -> float:
    here, total = start, 0.0
    for oid, kind, point in route:
        total += haversine_km(here, point)
        here = point
        if oid == order_id and kind == "dropoff":
            break
    return total


def compatible(new: dict, active: list[dict], max_pickup_km: float, max_drop_km: float) -> bool:
    """Can a new order share a trip with the orders a rider already holds?"""
    return all(
        haversine_km(new["pickup"], o["pickup"]) <= max_pickup_km
        and haversine_km(new["dropoff"], o["dropoff"]) <= max_drop_km
        for o in active
    )


def surge_ratio(waiting_orders: int, available_riders: int) -> float:
    return waiting_orders / max(available_riders, 1)


# ---------- delay classification ----------
def classify_delay(f: dict) -> str | None:
    """f holds facts read from the database. None means 'no delay detected'."""
    status = f["status"]
    if status in TERMINAL:
        return None
    if status == "PLACED":
        return "PAYMENT_DELAY" if f["minutes_in_status"] > 5 else None
    if f["has_rider"] and (f["location_age_s"] is None or f["location_age_s"] > 60):
        return "LOCATION_STALE"
    if status == "ACCEPTED" and f["minutes_in_status"] > f["prep_minutes"]:
        return "RESTAURANT_PREPARATION_DELAY"
    if status == "READY" and not f["has_rider"] and f["minutes_in_status"] > 1:
        return "DISPATCH_DELAY" if f["has_pending_offer"] else "RIDER_UNAVAILABLE"
    if status == "PICKED_UP" and f["expected_trip_minutes"] and (
            f["minutes_in_status"] > 1.5 * f["expected_trip_minutes"]):
        return "TRAFFIC_DELAY"
    return "UNKNOWN" if f["is_late"] else None
