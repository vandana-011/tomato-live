def test_idempotency_and_json_shape(world):
    a = world.actors()
    first, second = world.order(a, "k1"), world.order(a, "k1")
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["total"] == 250 and first.json()["status"] == "PLACED"
    mine = world.client.get("/api/orders", headers=world.auth(a["customers"][0])).json()
    assert len(mine) == 1


def test_transitions_and_ownership(world):
    a = world.actors()
    oid = world.order(a).json()["id"]
    restaurant = a["restaurants"][0]
    assert world.status(restaurant, oid, "READY").status_code == 409
    assert world.status(restaurant, oid, "ACCEPTED").status_code == 409  # needs payment
    other = world.client.get(f"/api/orders/{oid}", headers=world.auth(a["customers"][1]))
    assert other.status_code == 403
    world.webhook(oid)
    assert world.status(restaurant, oid, "READY").json()["status"] == "READY"
    assert world.queued[-1][0] == "dispatch_order"
