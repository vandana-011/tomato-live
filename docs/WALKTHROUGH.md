# Walkthrough preparation

## The idea in one paragraph
A restaurant says food is ready. The API saves that and drops a "find a rider" note in a queue.
A worker reads it, finds the closest rider who can carry one more order, and gives them 30 seconds.
The database makes sure two people can never win the same order.

## Words to know
* **Transaction**: several changes that all happen or none happen.
* **Row lock** (`FOR UPDATE`): "I am deciding about this row; others wait."
* **Idempotent**: doing it twice has the same effect as once.
* **Pub/Sub**: a radio channel; publishers send, current listeners hear.

## The three key questions
**1. How do you stop double assignment with many workers?**
"Each worker locks the order row first, so they take turns. The second one sees a pending offer and
stops. Acceptance updates the order only `WHERE rider_id IS NULL`, so it changes one row once.
A partial unique index also forbids a second pending offer, even if my code had a bug."
Show: `dispatch_order`, `claim_sql.py`, `uq_offer_one_pending`.

**2. A rider accepts after 30 seconds?**
"Acceptance requires `status = 'PENDING' AND expires_at > now`, with `now` read after getting the
lock. A late request changes 0 rows, the whole transaction rolls back, and they get 410. This works
even if the expiry task has not run yet, and cannot overwrite a newer rider."

**3. How do location writes scale?**
"100 riders every 5 seconds is about 20 writes per second. The latest position is one row per rider
plus one Redis GEO entry; history is append-only and purged daily. Nearest-rider search asks Redis,
not a scan of all riders. Beyond that I would batch history inserts, partition the table and add
API instances." Say honestly that load was not measured unless you have run the simulator.

## Module by module
| Module (files) | Why and how | Tables / endpoints | Example | Likely question and answer |
|---|---|---|---|---|
| Auth (`auth_service`, `security`, `permissions`) | bcrypt hashes passwords; a signed JWT carries user id and role | users, riders, restaurants; /api/auth/* | a customer calling rider offers gets 403 | *Why hash?* A leaked database does not reveal passwords |
| Orders (`order_service`, `rules`) | state machine plus idempotency key with a unique constraint | orders, order_items, keys, history; /api/orders* | app retries after a timeout and gets the same order | *Two identical requests at once?* The second insert waits, fails, then returns the first |
| Locations (`location_service`) | latest point, history, Redis GEO | riders, rider_locations; /location | silent 61 s: not offered work | *Old ping arrives late?* It is logged but does not move the rider |
| Dispatch (`dispatch_service`, `workers/`) | queued offers, locks, expiry, sweeper | dispatch_offers; /offers* | A ignores, B gets it after 30 s | *Queue message lost?* The sweeper finds the order |
| Tracking (`tracking_service`, `eta_service`, `api/tracking`) | publish after commit, SSE forwards | tracking_events; /track | map moves on each ping | *Why SSE?* One-way data, plain HTTP |
| Payments (`payment_service`, `api/payments`) | verify raw bytes, then one transaction | payments, webhook events; /webhook | provider retries: `duplicate: true` | *Why raw bytes?* Re-written JSON changes spacing, so the HMAC differs |
| Support (`support_service`, `ai_provider`) | model asks tools, server supplies facts | read only; /support/ask | provider down: templated answer from data | *Can it read another order?* No: ownership is checked and tools refuse other ids |
| Evaluation (`api/evaluation`) | creates real actors | users, riders, restaurants | 10 riders near a point | *Risk?* Public while enabled; disable afterwards |

## Delay reasons
Unpaid over 5 min: PAYMENT. Cooking past preparation time: RESTAURANT_PREPARATION. Ready, no rider:
RIDER_UNAVAILABLE, or DISPATCH if an offer is open. Rider silent over 60 s: LOCATION_STALE. Trip
over 1.5x expected: TRAFFIC (an inference, not measured traffic). Otherwise UNKNOWN if late.

## 20-minute script
| Minutes | Show | Say |
|---|---|---|
| 0-2 | README | the problem and the two hard parts: assignment safety and live updates |
| 2-4 | architecture diagram | API, worker, PostgreSQL is truth, Redis is speed |
| 4-6 | ER diagram, models.py | constraints are the last line of defence |
| 6-10 | API_EXAMPLES | actors, order, repeat same key, pay, ready, offers, accept |
| 10-13 | dispatch_service, claim_sql | question 1 |
| 13-14 | tests | question 2, run the late-accept test |
| 14-16 | curl -N track | ping and watch the event; ETA formula |
| 16-18 | webhook code | tamper with the body and show 401 |
| 18-19 | support | tools and fallback |
| 19-20 | weaknesses | pick three from ARCHITECTURE.md and how you would fix them |

## Practise before the walkthrough
1. Run `python -m unittest discover tests_offline -v` and explain each test.
2. Remove `AND rider_id IS NULL` from claim_sql.py, run again, see what fails, put it back.
3. Read `dispatch_order` aloud, one line at a time.
