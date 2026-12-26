"""SSE needs a real server: the in-process TestClient waits for a stream to end."""
import json
import socket
import threading
import time

import httpx
import uvicorn

from app.database import utcnow
from app.main import app


def test_stream_and_authorization(world):
    a = world.actors(riders=1)
    rider, customer = a["riders"][0], a["customers"][0]
    oid = world.ready(a)
    world.accept(rider, world.dispatch(oid))
    denied = world.client.get(f"/api/orders/{oid}/track", headers=world.auth(a["customers"][1]))
    assert denied.status_code == 403

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    events = []
    try:
        with httpx.stream("GET", f"http://127.0.0.1:{port}/api/orders/{oid}/track",
                          headers=world.auth(customer), timeout=10) as res:
            for line in res.iter_lines():
                if not line.startswith("data:"):
                    continue
                events.append(json.loads(line[5:]))
                if len(events) == 1:
                    world.client.post(f"/api/riders/{rider['id']}/location",
                                      headers=world.auth(rider), json={
                                          "latitude": 13.085, "longitude": 80.272,
                                          "timestamp": utcnow().isoformat()})
                elif len(events) == 2:
                    world.status(rider, oid, "PICKED_UP")
                    world.status(rider, oid, "DELIVERED")
                if events[-1]["status"] == "DELIVERED":
                    break
    finally:
        server.should_exit = True
        thread.join(5)
    assert events[1]["type"] == "location" and events[1]["rider"]["latitude"] == 13.085
    assert events[1]["eta_minutes"] > 0
    assert events[-1]["status"] == "DELIVERED"
