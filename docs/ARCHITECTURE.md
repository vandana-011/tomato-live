# Architecture

One code base (modular monolith), two kinds of process: API and worker.

```mermaid
flowchart LR
  C[Customer] -->|REST + SSE| API
  R[Rider] -->|pings, accept| API
  S[Restaurant] --> API
  P[Payment provider] -->|signed webhook| API
  API --> PG[(PostgreSQL)]
  API --> RD[(Redis: GEO, PubSub, queue, limits)]
  RD --> W[Celery worker + scheduler]
  W --> PG
  W --> RD
  API -->|tool results only| LLM
```
PostgreSQL is the source of truth. Redis data can be lost and rebuilt.

## Request flow
route (validate, authenticate) then service (lock, decide, commit) then publish or enqueue,
always after the commit.

## Dispatch
```mermaid
sequenceDiagram
  participant A as API
  participant Q as Redis queue
  participant W as Worker
  participant D as PostgreSQL
  participant R as Rider
  A->>D: status = READY, commit
  A->>Q: dispatch_order
  Q->>W: deliver
  W->>D: lock order, pick nearest eligible, lock rider, insert PENDING offer
  W->>Q: expire_offer in 30 s
  R->>A: GET offers, then accept
  A->>D: lock order, lock rider, three guarded UPDATEs, commit
  Q->>W: expire_offer (does nothing if already accepted)
```
A scheduled **sweeper** (every 3 s) expires overdue offers, retries waiting READY orders and marks
silent riders offline. A lost queue message therefore only delays work.

## Concurrency protection
1. `SELECT ... FOR UPDATE` on the order: one decision per order at a time.
2. Rider row lock: one capacity decision per rider at a time.
3. Fixed lock order (order, rider, offer), so these paths do not form lock cycles.
4. Guarded updates (`app/core/claim_sql.py`): `rider_id IS NULL`, `active_load < capacity`,
   `status = 'PENDING' AND expires_at > now`. Any 0-row result rolls back everything.
5. Partial unique indexes: one PENDING and one ACCEPTED offer per order.
6. CHECK `active_load <= capacity`.
7. A PENDING offer reserves a slot, so offers never exceed capacity.

No in-memory or Redis locks are needed.

## Order states
```mermaid
stateDiagram-v2
  [*] --> PLACED
  PLACED --> ACCEPTED: payment verified
  ACCEPTED --> READY
  READY --> PICKED_UP
  PICKED_UP --> DELIVERED
  PLACED --> CANCELLED
  ACCEPTED --> CANCELLED
  READY --> CANCELLED: admin only
```

## Data model
```mermaid
erDiagram
  users ||--o| riders : "is"
  users ||--o| restaurants : "is"
  users ||--o{ orders : places
  restaurants ||--o{ orders : receives
  riders ||--o{ orders : carries
  orders ||--|{ order_items : has
  orders ||--o{ dispatch_offers : "offered as"
  riders ||--o{ dispatch_offers : receives
  orders ||--o| payments : "paid by"
  orders ||--o{ order_status_history : logs
  orders ||--o{ tracking_events : emits
  riders ||--o{ rider_locations : reports
  users ||--o{ order_idempotency_keys : owns
```
| Table | Purpose |
|---|---|
| users | login and role |
| riders | capacity, current load, latest position, last_seen |
| restaurants | pickup point, preparation time |
| orders, order_items | the order; partial index on waiting orders |
| order_idempotency_keys | unique (customer, key) |
| rider_locations | history, indexed by (rider, time), purged after 24 h |
| dispatch_offers | every offer and its outcome |
| payments | one per order |
| payment_webhook_events | event id as primary key: replay guard |
| order_status_history, tracking_events | timeline and published events |

## Payment verification
raw bytes, parse `t` and `v1`, HMAC of `t.body`, constant-time compare, age at most 300 s,
parse JSON, lock order, check event id, check amount, insert event and payment, set ACCEPTED,
commit, publish.

## Tracking
SSE subscribes to `order:{id}`, sends one snapshot, then forwards published messages and a
heartbeat every 15 s. SSE was chosen over WebSockets because data flows one way. Clients send the
Bearer header (browser `EventSource` cannot, so use `fetch` streaming). Pub/Sub does not replay;
reconnecting sends a fresh snapshot.

## ETA
straight-line distance x 1.3 road factor / 22 km/h, following the rider's batch route, plus
remaining preparation time before a rider is assigned. No live traffic.

## Batching and surge
A rider with spare capacity gets a second order only before pickup, with restaurants within 2 km
and drop-offs within 5 km. Routes are the shortest valid stop order. Surge = waiting orders nearby
exceed eligible riders; then batchable riders rank as 1 km closer and oldest orders go first.

## Scaling
100 riders every 5 s is about 20 pings per second. Each ping is one row lock, one update, one
insert and one GEOADD, plus snapshot queries for each active order. Next steps: batch history
inserts, partition `rider_locations` by day, run more API and worker instances, add PgBouncer,
split GEO keys by city.

## Trade-offs and weaknesses
* Redis GEO rather than PostGIS: simple and fast, rebuilt by the next pings.
* Polling offers rather than push: matches the required API.
* A rider who declined is not asked again for that order unless an admin redispatches.
* The sweeper retries up to 500 waiting orders each pass: wasteful under heavy backlog.
* Item prices come from the client (there is no menu). A real system must price server-side.
* No token revocation or refresh tokens.
* Evaluation endpoint is public while enabled; the webhook secret is public by the challenge's design.
* The first migration uses `create_all`.
