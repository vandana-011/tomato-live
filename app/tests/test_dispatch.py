from datetime import timedelta

from app.database import SessionLocal, utcnow
from app.models import DispatchOffer, Rider
from app.services import dispatch_service


def move(world, rider, lat, lng):
    res = world.client.post(f"/api/riders/{rider['id']}/location", headers=world.auth(rider),
                            json={"latitude": lat, "longitude": lng,
                                  "timestamp": utcnow().isoformat()})
    assert res.status_code == 200, res.text


def holder(world, riders):
    return next((r, o[0]) for r in riders if (o := world.offers(r)))


def expire(offer_id):
    with SessionLocal() as db:
        db.get(DispatchOffer, offer_id).expires_at = utcnow() - timedelta(seconds=1)
        db.commit()


def test_nearest_then_reassign_and_late_accept(world):
    a = world.actors(riders=2)
    near, far = a["riders"]
    move(world, near, 13.0828, 80.2708)
    move(world, far, 13.12, 80.31)
    oid = world.ready(a)
    first = world.dispatch(oid)
    assert world.offers(near)[0]["order_id"] == oid and not world.offers(far)
    expire(first)
    assert world.accept(near, first).status_code == 410
    with SessionLocal() as db:
        assert dispatch_service.expire_offer(db, first)
    world.dispatch(oid)
    assert world.offers(far)[0]["order_id"] == oid


def test_offline_excluded(world):
    a = world.actors(riders=1)
    with SessionLocal() as db:
        db.get(Rider, a["riders"][0]["id"]).last_seen = utcnow() - timedelta(seconds=61)
        db.commit()
    assert world.dispatch(world.ready(a)) is None


def test_capacity_and_duplicate_accept(world):
    a = world.actors(riders=1, capacity=2)
    rider = a["riders"][0]
    orders = [world.ready(a) for _ in range(3)]
    made = [world.dispatch(o) for o in orders]
    assert made[2] is None and len(world.offers(rider)) == 2
    assert world.accept(rider, made[0]).status_code == 200
    assert world.accept(rider, made[0]).status_code == 409
    assert world.accept(rider, made[1]).status_code == 200


def test_delivery_frees_capacity(world):
    a = world.actors(riders=1)
    rider = a["riders"][0]
    oid = world.ready(a)
    assert world.accept(rider, world.dispatch(oid)).status_code == 200
    assert world.status(rider, oid, "PICKED_UP").status_code == 200
    assert world.status(rider, oid, "DELIVERED").status_code == 200
    assert world.dispatch(world.ready(a)) is not None
