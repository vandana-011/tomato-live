"""Request and response shapes. Pydantic validates input and builds the OpenAPI docs."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

Lat = Field(ge=-90, le=90, allow_inf_nan=False)
Lng = Field(ge=-180, le=180, allow_inf_nan=False)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    name: str = Field(min_length=1, max_length=100)
    role: Literal["CUSTOMER", "RESTAURANT", "RIDER"]  # ADMIN comes only from the seed script
    capacity: int = Field(1, ge=1, le=5)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def restaurant_needs_location(self):
        if self.role == "RESTAURANT" and (self.latitude is None or self.longitude is None):
            raise ValueError("latitude and longitude are required for restaurants")
        if len(self.password.encode()) > 72:
            raise ValueError("password must be at most 72 bytes")
        return self


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    id: str
    role: str


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str = Field(min_length=1, max_length=200)
    quantity: int = Field(1, ge=1, le=100)
    price: float | None = Field(None, ge=0, le=100000, allow_inf_nan=False)


class OrderIn(BaseModel):
    restaurant_id: str
    items: list[ItemIn] = Field(min_length=1, max_length=50)
    total: float | None = Field(None, ge=0, le=1000000, allow_inf_nan=False)
    delivery_address: str = Field(min_length=3, max_length=500)
    delivery_latitude: float = Lat
    delivery_longitude: float = Lng


class ItemOut(BaseModel):
    name: str
    quantity: int
    price: float | None


class OrderOut(BaseModel):
    id: str
    status: str
    total: int | float
    customer_id: str
    restaurant_id: str
    items: list[ItemOut]
    delivery_address: str
    delivery_latitude: float
    delivery_longitude: float
    rider_id: str | None
    created_at: datetime
    updated_at: datetime


class StatusIn(BaseModel):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class LocationIn(BaseModel):
    latitude: float = Lat
    longitude: float = Lng
    timestamp: datetime
    heading: float | None = Field(None, ge=0, le=360)
    speed: float | None = Field(None, ge=0, le=200)


class OfferOut(BaseModel):
    offer_id: str
    order_id: str
    expires_at: datetime
    distance_km: float


class OffersOut(BaseModel):
    offers: list[OfferOut]


class WebhookData(BaseModel):
    order_id: str = Field(max_length=36)
    amount: float = Field(gt=0, allow_inf_nan=False)


class WebhookIn(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    type: Literal["payment.succeeded", "payment.failed"]
    data: WebhookData


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    order_id: str | None = None


class AskOut(BaseModel):
    answer: str
    order_id: str | None
    delay_reason: str | None
    source: Literal["llm", "fallback"]
    tools_used: list[str]


class Near(BaseModel):
    lat: float = Lat
    lng: float = Lng


class ActorsIn(BaseModel):
    riders: int = Field(0, ge=0, le=500)
    restaurants: int = Field(0, ge=0, le=100)
    customers: int = Field(0, ge=0, le=500)
    near: Near
    rider_capacity: int = Field(1, ge=1, le=5)
