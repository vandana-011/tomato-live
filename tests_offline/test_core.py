"""Runs with plain Python: python -m unittest discover tests_offline"""
import os
import sqlite3
import tempfile
import threading
import unittest

from app.core import rules
from app.core.claim_sql import claim

SECRET = "whsec_aiopen_r2_test"


class Signature(unittest.TestCase):
    body = b'{"id": "e1",  "amount":250}'

    def header(self, ts, body=None):
        return f"t={ts},v1={rules.sign_payload(SECRET, ts, body or self.body)}"

    def test_valid(self):
        self.assertIsNone(rules.verify_signature(SECRET, self.header(1000), self.body, 1010))

    def test_forged_and_reserialized(self):
        for body in (b'{"id":"e1","amount":250}', self.body + b" "):
            self.assertEqual(rules.verify_signature(SECRET, self.header(1000), body, 1000),
                             "INVALID_SIGNATURE")

    def test_stale_and_future(self):
        for now in (1000 + 301, 1000 - 301):
            self.assertEqual(rules.verify_signature(SECRET, self.header(1000), self.body, now),
                             "STALE_TIMESTAMP")

    def test_malformed(self):
        for bad in ("", "abc", "t=x,v1=1", "v1=aa", "t=1"):
            self.assertEqual(rules.verify_signature(SECRET, bad, self.body, 1),
                             "MALFORMED_SIGNATURE")


class StateAndRoutes(unittest.TestCase):
    def test_transitions(self):
        self.assertTrue(rules.can_transition("ACCEPTED", "READY"))
        self.assertFalse(rules.can_transition("PLACED", "READY"))
        self.assertFalse(rules.can_transition("PICKED_UP", "CANCELLED"))
        self.assertFalse(rules.role_may_set("RESTAURANT", "PLACED", "ACCEPTED"))
        self.assertFalse(rules.role_may_set("CUSTOMER", "READY", "CANCELLED"))

    def test_distance(self):
        self.assertAlmostEqual(rules.haversine_km((0, 0), (0, 1)), 111.19, delta=0.1)

    def test_route_picks_up_before_dropping(self):
        orders = [{"id": i, "pickup": (13.0, 80.0 + i / 100), "dropoff": (13.02, 80.0 + i / 100),
                   "picked_up": False} for i in (1, 2)]
        for n in (orders, orders * 1):
            route = rules.plan_route((13.0, 80.0), n)
            for i in (1, 2):
                kinds = [k for oid, k, _ in route if oid == i]
                self.assertEqual(kinds, ["pickup", "dropoff"])

    def test_delay(self):
        base = {"status": "READY", "minutes_in_status": 3, "prep_minutes": 15, "has_rider": False,
                "location_age_s": None, "has_pending_offer": False,
                "expected_trip_minutes": None, "is_late": False}
        self.assertEqual(rules.classify_delay(base), "RIDER_UNAVAILABLE")
        self.assertEqual(rules.classify_delay({**base, "has_pending_offer": True}),
                         "DISPATCH_DELAY")
        self.assertEqual(rules.classify_delay({**base, "status": "ACCEPTED",
                                               "minutes_in_status": 20}),
                         "RESTAURANT_PREPARATION_DELAY")
        self.assertEqual(rules.classify_delay({**base, "has_rider": True, "location_age_s": 90}),
                         "LOCATION_STALE")
        self.assertIsNone(rules.classify_delay({**base, "status": "DELIVERED"}))


class ClaimConcurrency(unittest.TestCase):
    """Runs the real claim statements from many threads. SQLite allows one writer at a time,
    so this checks the guards; app/tests/test_concurrency.py checks PostgreSQL locking."""

    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.close(fd)
        db = self.connect()
        db.executescript("""
          CREATE TABLE orders(id TEXT PRIMARY KEY, rider_id TEXT, status TEXT, updated_at REAL);
          CREATE TABLE riders(id TEXT PRIMARY KEY, capacity INT, active_load INT);
          CREATE TABLE dispatch_offers(id TEXT PRIMARY KEY, order_id TEXT, rider_id TEXT,
            status TEXT, expires_at REAL, responded_at REAL);""")
        db.close()

    def tearDown(self):
        os.remove(self.path)

    def connect(self):
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def race(self, attempts, now=100.0):
        results, gate = [], threading.Barrier(len(attempts))

        def go(order_id, rider_id, offer_id):
            db = self.connect()
            gate.wait()
            db.execute("BEGIN IMMEDIATE")
            err = claim(lambda s, p: db.execute(s, p).rowcount, order_id=order_id,
                        rider_id=rider_id, offer_id=offer_id, now=now)
            db.execute("ROLLBACK" if err else "COMMIT")
            results.append(err)
            db.close()

        threads = [threading.Thread(target=go, args=a) for a in attempts]
        [t.start() for t in threads]
        [t.join() for t in threads]
        return results

    def seed(self, orders, riders, offers):
        db = self.connect()
        db.executemany("INSERT INTO orders VALUES(?,NULL,'READY',0)", [(o,) for o in orders])
        db.executemany("INSERT INTO riders VALUES(?,?,0)", riders)
        db.executemany("INSERT INTO dispatch_offers VALUES(?,?,?,'PENDING',130,NULL)", offers)
        db.close()

    def one(self, sql):
        db = self.connect()
        value = db.execute(sql).fetchone()[0]
        db.close()
        return value

    def test_one_order_many_riders(self):
        ids = range(50)
        self.seed(["o"], [(f"r{i}", 2) for i in ids], [(f"f{i}", "o", f"r{i}") for i in ids])
        res = self.race([("o", f"r{i}", f"f{i}") for i in ids])
        self.assertEqual(res.count(None), 1)
        self.assertEqual(self.one("SELECT SUM(active_load) FROM riders"), 1)

    def test_capacity(self):
        ids = range(30)
        self.seed([f"o{i}" for i in ids], [("r", 2)], [(f"f{i}", f"o{i}", "r") for i in ids])
        res = self.race([(f"o{i}", "r", f"f{i}") for i in ids])
        self.assertEqual(res.count(None), 2)
        self.assertEqual(self.one("SELECT COUNT(*) FROM orders WHERE rider_id IS NOT NULL"), 2)

    def test_late_accept_changes_nothing(self):
        self.seed(["o"], [("r", 2)], [("f", "o", "r")])
        self.assertEqual(self.race([("o", "r", "f")], now=130.0), ["OFFER_NOT_ACTIVE"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM orders WHERE rider_id IS NOT NULL"), 0)
        self.assertEqual(self.one("SELECT active_load FROM riders"), 0)


if __name__ == "__main__":
    unittest.main()
