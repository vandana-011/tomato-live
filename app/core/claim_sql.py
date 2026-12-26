"""The statements that make assignment safe. Each UPDATE carries its own guard in the
WHERE clause, so a stale or duplicate request changes 0 rows. The caller must ROLL BACK
the whole transaction when claim() returns an error."""

CLAIM_ORDER = """UPDATE orders SET rider_id = :rider_id, updated_at = :now
 WHERE id = :order_id AND rider_id IS NULL AND status = 'READY'"""

TAKE_SLOT = """UPDATE riders SET active_load = active_load + 1
 WHERE id = :rider_id AND active_load < capacity"""

ACCEPT_OFFER = """UPDATE dispatch_offers SET status = 'ACCEPTED', responded_at = :now
 WHERE id = :offer_id AND rider_id = :rider_id AND order_id = :order_id
   AND status = 'PENDING' AND expires_at > :now"""


def claim(run, *, order_id, rider_id, offer_id, now) -> str | None:
    """run(sql, params) must execute the statement and return the affected row count."""
    p = {"order_id": order_id, "rider_id": rider_id, "offer_id": offer_id, "now": now}
    # lock order everywhere in this project: order -> rider -> offer
    if run(CLAIM_ORDER, p) != 1:
        return "ORDER_NOT_AVAILABLE"
    if run(TAKE_SLOT, p) != 1:
        return "RIDER_AT_CAPACITY"
    if run(ACCEPT_OFFER, p) != 1:
        return "OFFER_NOT_ACTIVE"
    return None
