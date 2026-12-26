"""python scripts/create_test_actors.py http://localhost:8000"""
import json
import sys

import httpx

base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
res = httpx.post(f"{base}/api/eval/actors", timeout=60, json={
    "riders": 10, "restaurants": 2, "customers": 5,
    "near": {"lat": 13.0827, "lng": 80.2707}, "rider_capacity": 2})
res.raise_for_status()
print(json.dumps(res.json(), indent=2))
