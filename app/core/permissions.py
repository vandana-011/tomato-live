from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import AppError
from app.core.security import decode_token
from app.database import SessionLocal
from app.models import User

bearer = HTTPBearer(auto_error=False)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    if cred is None:
        raise AppError(401, "NOT_AUTHENTICATED", "Bearer token required")
    claims = decode_token(cred.credentials)
    with SessionLocal() as db:  # closed immediately: SSE must not hold a DB connection
        user = db.get(User, claims["sub"])
    if user is None:
        raise AppError(401, "INVALID_TOKEN", "User no longer exists")
    return user


def require(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise AppError(403, "FORBIDDEN", "Your role cannot do this")
        return user
    return check


def require_self(rider_id: str, user: User) -> None:
    if user.role != "ADMIN" and user.id != rider_id:
        raise AppError(403, "FORBIDDEN", "You can only act as yourself")


def can_view_order(user: User, order) -> bool:
    return (user.role == "ADMIN"
            or user.id in (order.customer_id, order.restaurant_id, order.rider_id))
