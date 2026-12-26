"""All tables in one file so the relationships can be read top to bottom."""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (JSON, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String,
                        UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, utcnow


def new_id() -> str:
    return str(uuid.uuid4())


TS = DateTime(timezone=True)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TS, default=utcnow, onupdate=utcnow)


class User(Timestamps, Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))


class Rider(Timestamps, Base):
    """Same id as the user row, so /api/riders/{id} is the user's id."""
    __tablename__ = "riders"
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_rider_capacity"),
                      CheckConstraint("active_load >= 0 AND active_load <= capacity",
                                      name="ck_rider_load"))
    id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    capacity: Mapped[int] = mapped_column(default=1)
    active_load: Mapped[int] = mapped_column(default=0)
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    location_at: Mapped[datetime | None] = mapped_column(TS)  # device time of latest point
    last_seen: Mapped[datetime | None] = mapped_column(TS, index=True)  # server time
    is_online: Mapped[bool] = mapped_column(default=False)


class Restaurant(Timestamps, Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    latitude: Mapped[float]
    longitude: Mapped[float]
    prep_minutes: Mapped[int] = mapped_column(default=15)


class Order(Timestamps, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total >= 0", name="ck_order_total"),
        CheckConstraint("status IN ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED',"
                        "'CANCELLED')", name="ck_order_status"),
        Index("ix_orders_waiting", "created_at",
              postgresql_where=text("status = 'READY' AND rider_id IS NULL")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20), default="PLACED")
    delivery_address: Mapped[str] = mapped_column(String(500))
    delivery_latitude: Mapped[float]
    delivery_longitude: Mapped[float]
    rider_id: Mapped[str | None] = mapped_column(ForeignKey("riders.id"), index=True)
    status_changed_at: Mapped[datetime] = mapped_column(TS, default=utcnow)
    promised_at: Mapped[datetime | None] = mapped_column(TS)
    expected_trip_minutes: Mapped[float | None]
    items: Mapped[list["OrderItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class OrderItem(Timestamps, Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int]
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class OrderIdempotencyKey(Timestamps, Base):
    __tablename__ = "order_idempotency_keys"
    __table_args__ = (UniqueConstraint("customer_id", "key", name="uq_idem_customer_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str] = mapped_column(String(200))
    request_hash: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[str] = mapped_column(String(36))  # set in the same transaction


class RiderLocation(Timestamps, Base):
    """Append-only history. The latest point lives on the riders row."""
    __tablename__ = "rider_locations"
    __table_args__ = (Index("ix_location_rider_time", "rider_id", "recorded_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rider_id: Mapped[str] = mapped_column(ForeignKey("riders.id"))
    latitude: Mapped[float]
    longitude: Mapped[float]
    heading: Mapped[float | None]
    speed: Mapped[float | None]
    recorded_at: Mapped[datetime] = mapped_column(TS)


class DispatchOffer(Timestamps, Base):
    __tablename__ = "dispatch_offers"
    __table_args__ = (
        # the database itself refuses a second live or accepted offer for one order
        Index("uq_offer_one_pending", "order_id", unique=True,
              postgresql_where=text("status = 'PENDING'")),
        Index("uq_offer_one_accepted", "order_id", unique=True,
              postgresql_where=text("status = 'ACCEPTED'")),
        Index("ix_offer_rider_status", "rider_id", "status"),
        Index("ix_offer_expiry", "expires_at", postgresql_where=text("status = 'PENDING'")),
        Index("ix_offer_order", "order_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    rider_id: Mapped[str] = mapped_column(ForeignKey("riders.id"))
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    distance_km: Mapped[float]
    expires_at: Mapped[datetime] = mapped_column(TS)
    responded_at: Mapped[datetime | None] = mapped_column(TS)


class Payment(Timestamps, Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20))  # SUCCEEDED, FAILED, REFUND_PENDING


class PaymentWebhookEvent(Timestamps, Base):
    __tablename__ = "payment_webhook_events"
    event_id: Mapped[str] = mapped_column(String(200), primary_key=True)  # replay guard
    type: Mapped[str] = mapped_column(String(50))
    order_id: Mapped[str] = mapped_column(String(36), index=True)


class OrderStatusHistory(Timestamps, Base):
    __tablename__ = "order_status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str | None] = mapped_column(String(36))


class TrackingEvent(Timestamps, Base):
    __tablename__ = "tracking_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    payload: Mapped[dict] = mapped_column(JSON)
