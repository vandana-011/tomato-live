import time


def test_webhook_rules(world):
    a = world.actors()
    oid = world.order(a).json()["id"]
    assert world.webhook(oid, secret="wrong").status_code == 401
    assert world.webhook(oid, ts=int(time.time()) - 1000).status_code == 401
    assert world.webhook(oid, amount=1).status_code == 400
    first = world.webhook(oid, event_id="e1")
    again = world.webhook(oid, event_id="e1")
    assert first.json()["status"] == "ACCEPTED" and not first.json()["duplicate"]
    assert again.status_code == 200 and again.json()["duplicate"]
    history = world.client.post("/api/support/ask", headers=world.auth(a["customers"][0]),
                                json={"question": "where is it?", "order_id": oid})
    assert "accepted" in history.json()["answer"]
