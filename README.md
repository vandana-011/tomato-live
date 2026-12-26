# Tomato Live

Backend for food order dispatch and live tracking: FastAPI, PostgreSQL, Redis (GEO, Pub/Sub,
queue), Celery, SSE.

## Status (read this first)
| What | State |
|---|---|
| Core rules: signature, state machine, routes, delay logic, claim SQL (`tests_offline/`) | **Run, 11 passed** (claim SQL on SQLite) |
| Full application and integration tests (`app/tests/`) | **Written, not yet run** |
| Docker, Alembic migration, simulator, seed scripts | **Written, not yet run** |
| GitHub repository, live deployment | **Not done** |

Live URL: `<not deployed yet>`

The build environment had no network, FastAPI, PostgreSQL or Redis. Expect some fixes on the
first real run.

## Features
JWT and roles; idempotent orders; strict state machine; 5-second location pings with 60-second
offline detection; queued dispatch with 30-second offers; row-locked acceptance; SSE tracking
with ETA; HMAC payment webhook with replay protection; AI support with tool calling and a
deterministic fallback; evaluation hooks; batching, surge ranking, rate limits, simulator.

No PostGIS: nearest-rider search uses Redis GEO.

## Structure
    app/core         rules.py (pure logic), claim_sql.py, security, permissions, errors
    app/services     business logic
    app/api          thin HTTP routes
    app/workers      Celery tasks and schedule
    app/models.py    all tables          app/schemas.py   request and response shapes

## Run locally (Docker)
    docker compose up --build
    open http://localhost:8000/docs
This starts PostgreSQL, Redis, the API (which migrates and seeds) and the worker.

## Run without Docker
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env          # set JWT_SECRET, DATABASE_URL, REDIS_URL
    alembic upgrade head
    ADMIN_PASSWORD='choose-one' python -m scripts.seed_data
    uvicorn app.main:app --reload
    celery -A app.workers.celery_app:celery worker -B --pool=threads --concurrency=8   # 2nd terminal
On Windows use Docker or WSL (the embedded scheduler `-B` is not supported natively).

## Tests
    python -m unittest discover tests_offline        # no services needed
    docker compose up -d db redis                    # publish ports 5432/6379 first, or use local installs
    createdb tomato_test
    TEST_DATABASE_URL=postgresql+psycopg://tomato:tomato@localhost:5432/tomato_test \
    TEST_REDIS_URL=redis://localhost:6379/15 pytest   # wipes both
The easiest route is to push to GitHub: `.github/workflows/test.yml` runs everything.

## Demo logins (seed script)
`customer@`, `restaurant@`, `rider@demo.example.com`, password `DemoPass123!`.
`admin@demo.example.com` uses `ADMIN_PASSWORD`. These are public test accounts.

## Configuration
See `.env.example` and `app/config.py`. Tunables include `OFFER_TIMEOUT_SECONDS`,
`SEARCH_RADIUS_KM`, `BATCH_MAX_PICKUP_KM`, `BATCH_MAX_DROPOFF_KM`, `AVG_SPEED_KMPH`.

## Endpoints (details in /docs and docs/API_EXAMPLES.md)
| Method and path | Who |
|---|---|
| POST /api/auth/register, /api/auth/login | anyone |
| POST /api/orders, GET /api/orders | customer |
| GET /api/orders/{id} | parties to the order, admin |
| POST /api/orders/{id}/status | restaurant, assigned rider, admin; customer may cancel |
| GET /api/orders/{id}/track | owning customer, admin |
| POST /api/riders/{id}/location | that rider |
| GET /api/riders/{id}/offers | that rider, admin |
| POST /api/riders/{id}/offers/{offerId}/accept, /reject | that rider |
| GET /api/restaurants, /api/restaurants/{id}/orders | logged in / owner |
| GET /api/admin/dispatch/stats, POST /api/admin/orders/{id}/redispatch | admin |
| POST /api/payments/webhook | signed request |
| POST /api/support/ask | customer |
| POST /api/eval/actors | only when ENABLE_EVAL_ENDPOINTS=true |
| GET /health | anyone |

## Business rules
* PLACED to ACCEPTED happens only through a verified payment.
* Cancel: customer or restaurant while PLACED or ACCEPTED; admin also while READY; never after pickup.
* `total` is computed from item prices; without prices you must send it.
* A repeated Idempotency-Key returns the original order (header `Idempotent-Replay: true`).
* A replayed webhook returns 200 with `duplicate: true` and changes nothing.

## AI support
Tools: `get_order_status`, `get_rider_location`, `calculate_order_eta`, `get_order_timeline`,
`get_delay_reason`. Set `AI_API_KEY` and `AI_MODEL` (plus `AI_BASE_URL` for non-OpenAI hosts).
The server picks the order and checks ownership; tools refuse any other id. An answer is
discarded if no tool was used or it states a minute figure that differs from the ETA. That check
is limited: it cannot prove every sentence is true.

Example: `{"question": "Why is my order late?", "order_id": "..."}`

## Simulator
    python scripts/simulate_delivery.py --url http://localhost:8000 --riders 100 --orders 200
Raise nothing on the server: defaults allow 300 orders per minute per customer.

## Deploy on Render
1. Push to GitHub and wait for the tests to pass.
2. Render dashboard: New, Blueprint, pick the repository (`render.yaml`).
3. Optionally set `AI_API_KEY` and `AI_MODEL`.
4. Check `/health` and `/docs`, then run the simulator with a small load.

Free-plan limits (checked December 2026, confirm in the dashboard): the web service sleeps
after 15 idle minutes, the free database expires after 30 days, free Key Value is not
persistent, and there is no free background worker, so `scripts/start_all.sh` runs API and worker
together. For the evaluation a paid web instance is strongly advised: a sleeping service stops
offer expiry and the first request is slow.

## AI usage log
* Claude (Anthropic) generated the code, tests and documentation from the challenge statement
  (December 2026). Only the offline tests were executed during generation.
* Add your own entries: what you ran, what failed, what you changed.
