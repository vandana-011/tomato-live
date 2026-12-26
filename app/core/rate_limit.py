"""Fixed-window counter in Redis: shared by every API instance."""
import logging
import time

from app.core.exceptions import AppError
from app.integrations.redis_client import r


def hit(name: str, who: str, limit: int) -> None:
    key = f"rate:{name}:{who}:{int(time.time() // 60)}"
    try:
        pipe = r.pipeline()
        pipe.incr(key)
        pipe.expire(key, 120)
        count = pipe.execute()[0]
    except Exception:  # if Redis is down, stay available
        logging.getLogger("tomato").warning("rate limiter unavailable")
        return
    if count > limit:
        raise AppError(429, "RATE_LIMITED", "Too many requests, retry in a minute")
