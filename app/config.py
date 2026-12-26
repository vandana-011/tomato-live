"""All settings come from environment variables (or a local .env file)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://tomato:tomato@localhost:5432/tomato"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str  # required: the app refuses to start without it
    jwt_expire_minutes: int = 1440
    payment_webhook_secret: str  # required
    webhook_tolerance_seconds: int = 300
    enable_eval_endpoints: bool = False
    cors_origins: str = "*"
    db_pool_size: int = 10
    db_max_overflow: int = 10

    offer_timeout_seconds: int = 30
    rider_offline_seconds: int = 60
    search_radius_km: float = 10.0
    batch_max_pickup_km: float = 2.0
    batch_max_dropoff_km: float = 5.0
    avg_speed_kmph: float = 22.0
    road_factor: float = 1.3
    default_prep_minutes: int = 15

    rate_login_per_min: int = 20
    rate_order_per_min: int = 300
    rate_location_per_min: int = 60
    rate_support_per_min: int = 20

    ai_api_key: str = ""
    ai_model: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_timeout_seconds: float = 15.0

    @property
    def sqlalchemy_url(self) -> str:
        # managed hosts give postgres://...; SQLAlchemy needs the driver name
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
