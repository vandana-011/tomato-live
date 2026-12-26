from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import AppError
from app.core.security import check_password, create_token, hash_password
from app.models import Restaurant, Rider, User
from app.schemas import RegisterIn, TokenOut

_DUMMY_HASH = hash_password("timing-equaliser")


def register(db: Session, data: RegisterIn) -> TokenOut:
    user = User(email=data.email.lower(), name=data.name, role=data.role,
                password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "EMAIL_TAKEN", "Email is already registered")
    if data.role == "RIDER":
        db.add(Rider(id=user.id, capacity=data.capacity))
    elif data.role == "RESTAURANT":
        db.add(Restaurant(id=user.id, name=data.name, latitude=data.latitude,
                          longitude=data.longitude,
                          prep_minutes=settings.default_prep_minutes))
    db.commit()
    return TokenOut(access_token=create_token(user.id, user.role), id=user.id, role=user.role)


def login(db: Session, email: str, password: str) -> TokenOut:
    user = db.scalar(select(User).where(User.email == email.lower()))
    ok = check_password(password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        raise AppError(401, "INVALID_CREDENTIALS", "Wrong email or password")
    return TokenOut(access_token=create_token(user.id, user.role), id=user.id, role=user.role)
