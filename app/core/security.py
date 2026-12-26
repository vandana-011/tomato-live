from datetime import timedelta

import bcrypt
import jwt

from app.config import settings
from app.core.exceptions import AppError
from app.database import utcnow


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password: str, hashed: str) -> bool:
    data = password.encode()
    return len(data) <= 72 and bcrypt.checkpw(data, hashed.encode())


def create_token(user_id: str, role: str) -> str:
    now = utcnow()
    return jwt.encode({"sub": user_id, "role": role, "iat": now,
                       "exp": now + timedelta(minutes=settings.jwt_expire_minutes)},
                      settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                          options={"require": ["sub", "exp"]})
    except jwt.ExpiredSignatureError:
        raise AppError(401, "TOKEN_EXPIRED", "Token has expired")
    except jwt.InvalidTokenError:
        raise AppError(401, "INVALID_TOKEN", "Token is invalid")
