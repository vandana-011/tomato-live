"""Real PostgreSQL row locks, many threads."""
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.core.exceptions import AppError
from app.database import SessionLocal
from app.models import DispatchOffer, Order, Rider
from app.services import dispatch_service


def parallel(fn, items):
    with ThreadPoolExecutor(max_workers=15) as pool:
        return list(pool.map(fn, items))


def test_parallel_dispatch_makes_one_offer(world):
    a = world.actors(riders=10)
    oid = world.ready(a)
    made = parallel(world.dispatch, [oid] * 30)
    assert sum(x is not None for x in made) == 1


def test_parallel_accept_one_winner(world):
    a = world.actors(riders=1)
    rider = a["riders"][0]
    offer = world.dispatch(world.ready(a))

    def accept(_):
        with SessionLocal() as db:
            try:
                dispatch_service.accept_offer(db, rider["id"], offer)
                return 1
            except AppError:
                return 0

    assert sum(parallel(accept, range(30))) == 1
    with SessionLocal() as db:
        assert db.get(Rider, rider["id"]).active_load == 1


def test_load_100_riders_300_orders(world):
    a = world.actors(riders=100, capacity=2)
    orders = [world.ready(a) for _ in range(300)]
    parallel(world.dispatch, orders * 2)
    with SessionLocal() as db:
        offers = db.execute(select(DispatchOffer.id, DispatchOffer.rider_id)
                            .where(DispatchOffer.status == "PENDING")).all()

    def accept(row):
        with SessionLocal() as db:
            try:
                dispatch_service.accept_offer(db, row.rider_id, row.id)
            except AppError:
                pass

    parallel(accept, offers * 2)
    with SessionLocal() as db:
        assert not db.scalars(select(Rider).where(Rider.active_load > Rider.capacity)).all()
        loads = dict(db.execute(select(Order.rider_id, func.count())
                                .where(Order.rider_id.is_not(None))
                                .group_by(Order.rider_id)).all())
        assert loads and max(loads.values()) <= 2
        for rider in db.scalars(select(Rider)):
            assert rider.active_load == loads.get(rider.id, 0)
