"""Redis holds three things: rider positions (GEO), pub/sub channels, rate-limit counters."""
import redis
import redis.asyncio as aredis

from app.config import settings

GEO_KEY = "riders:geo"
r = redis.Redis.from_url(settings.redis_url, decode_responses=True,
                         socket_connect_timeout=3, socket_timeout=5)


def async_client() -> aredis.Redis:
    return aredis.Redis.from_url(settings.redis_url, decode_responses=True)
