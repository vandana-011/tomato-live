def test_exact_shapes(world):
    a = world.actors(riders=3, capacity=2, customers=2)
    assert set(a) == {"riders", "restaurants", "customers"}
    assert set(a["riders"][0]) == {"id", "token", "capacity"} and a["riders"][0]["capacity"] == 2
    assert set(a["restaurants"][0]) == set(a["customers"][0]) == {"id", "token"}
    oid = world.ready(a)
    world.dispatch(oid)
    offers = [o for r in a["riders"] for o in world.offers(r)]
    assert len(offers) == 1 and offers[0]["order_id"] == oid and offers[0]["offer_id"]
