import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text

from app.api import (auth, dispatch, evaluation, orders, payments, restaurants, riders, support,
                     tracking)
from app.config import settings
from app.core import exceptions
from app.database import engine
from app.integrations.redis_client import r

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")

_ERROR = {"content": {"application/json": {"example": {
    "error": {"code": "STRING", "message": "STRING", "details": None}}}}}

app = FastAPI(
    title="Tomato Live", version="1.0.0",
    description="Order dispatch and live tracking backend",
    responses={code: {"description": text_, **_ERROR} for code, text_ in {
        400: "Bad request", 401: "Not authenticated", 403: "Forbidden", 404: "Not found",
        409: "Conflict", 422: "Validation error", 429: "Rate limited"}.items()})

app.add_middleware(CORSMiddleware, allow_methods=["*"], allow_headers=["*"],
                   allow_origins=[o.strip() for o in settings.cors_origins.split(",")])
exceptions.register(app)

for module in (auth, orders, riders, restaurants, payments, tracking, support, dispatch,
               evaluation):
    app.include_router(module.router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")


@app.get("/health", tags=["health"])
def health():
    checks = {}
    for name, probe in (("database", _ping_db), ("redis", r.ping)):
        try:
            probe()
            checks[name] = "ok"
        except Exception:
            checks[name] = "down"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks},
                        status_code=200 if ok else 503)


def _ping_db():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))